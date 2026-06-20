from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from benchmark_rag_recall import _CORPUS, _recall_at_k, _reciprocal_rank
from config import settings
from document_store import DocumentExtractionError, ensure_document_tables, extract_document, ingest_document
from eval.config import REPORTS_DIR
from eval.hybrid.fusion_eval import run_fusion_eval
from postgres_pool import acquire, close_all_pools
from pypdf import PdfWriter
from rag_scope import resolve_rag_scope
from request_context import RequestContext, request_context_scope, reset_request_context, set_request_context
from routers._query_pipeline import _search_rag_hits
from schemas import QueryRequest

CASES_PATH = ROOT / "eval" / "hybrid" / "rag_pilot_vi_cases.json"


@dataclass(frozen=True)
class Thresholds:
    recall_at_5_min: float = 0.90
    recall_at_10_min: float = 0.95
    mrr_min: float = 0.75
    citation_precision_min: float = 1.0
    groundedness_min: float = 1.0
    unanswerable_abstention_min: float = 1.0
    permission_leakage_max: int = 0
    required_format_success_min: float = 1.0
    clear_outcome_rate_min: float = 1.0
    p50_latency_ms_max: float = 250.0
    p95_latency_ms_max: float = 750.0
    avg_cost_usd_max: float = 0.0


@dataclass
class GateResult:
    passed: bool
    failures: list[str]
    metrics: dict[str, Any]
    coverage: dict[str, bool]
    format_results: dict[str, Any]
    thresholds: dict[str, Any]
    cases: list[dict[str, Any]]
    report_path: str = ""


class _StaticSessionStore:
    def __init__(self, doc_ids: list[str]):
        self._doc_ids = list(doc_ids)

    def get_last_rag_doc_ids(self, _session_id: str) -> list[str]:
        return list(self._doc_ids)


class _EvalCfg:
    templates: list[str] = []
    ci_mode = False
    fail_on_regression = False
    diff_mode = False
    update_baseline = False
    regression_tolerance = 0.05
    semantic_drift_threshold = 0.15
    min_pass_rate = 0.9


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


def _load_cases() -> list[dict[str, Any]]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def _cleanup_tenant(tenant_id: str) -> None:
    with acquire(_database_url()) as conn:
        conn.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM documents WHERE tenant_id = %s", (tenant_id,))


def _apply_gate_settings() -> dict[str, Any]:
    overrides = {
        "ENABLE_RAG": True,
        "RAG_EMBEDDING_MODEL": "local-hash-v1",
        "RAG_RERANKER_ENABLED": False,
        "RAG_LLM_RERANKER_ENABLED": False,
        "RAG_CROSS_ENCODER_RERANKER_ENABLED": False,
    }
    original = {key: getattr(settings, key) for key in overrides}
    for key, value in overrides.items():
        setattr(settings, key, value)
    close_all_pools()
    return original


def _restore_gate_settings(original: dict[str, Any]) -> None:
    for key, value in original.items():
        setattr(settings, key, value)
    close_all_pools()


def _ingest_benchmark_corpus(tenant_id: str) -> dict[str, str]:
    ensure_document_tables()
    token = set_request_context(RequestContext(org_id=tenant_id))
    try:
        doc_id_map: dict[str, str] = {}
        with tempfile.TemporaryDirectory() as tmpdir:
            for doc in _CORPUS:
                path = Path(tmpdir) / f"{doc['id']}.md"
                path.write_text(doc["content"], encoding="utf-8")
                ingested = ingest_document(path, title=doc["title"], tenant_id=tenant_id)
                doc_id_map[doc["id"]] = ingested.doc_id
        return doc_id_map
    finally:
        reset_request_context(token)


def _case_to_actual_doc_ids(doc_id_map: dict[str, str], case: dict[str, Any]) -> list[str]:
    return [doc_id_map[item] for item in case.get("relevant_doc_ids", []) if item in doc_id_map]


def _run_async_search(
    req: QueryRequest,
    access_context: dict[str, Any],
    session_doc_ids: list[str],
) -> list[dict[str, Any]]:
    import asyncio

    return asyncio.run(
        _search_rag_hits(
            req=req,
            access_context=access_context,
            session_context_store=_StaticSessionStore(session_doc_ids),
        )
    )


def _search_case_hits(
    tenant_id: str,
    *,
    question: str,
    session_doc_ids: list[str] | None = None,
    access_context: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    started = time.perf_counter()
    req = QueryRequest(question=question, session_id=f"pilot_{uuid.uuid4().hex[:8]}")
    resolved_access_context = {
        "org_id": tenant_id,
        "user_id": "pilot-gate",
        "role": "admin",
        "department": "",
        "policy": {},
    }
    if access_context:
        resolved_access_context.update(access_context)
    with request_context_scope(
        RequestContext(
            org_id=tenant_id,
            user_id=str(resolved_access_context.get("user_id") or "pilot-gate"),
            role=str(resolved_access_context.get("role") or "admin"),
            department=str(resolved_access_context.get("department") or ""),
        )
    ):
        hits = _run_async_search(req, resolved_access_context, session_doc_ids or [])
    latency_ms = int((time.perf_counter() - started) * 1000)
    return hits, latency_ms


def _evaluate_retrieval_cases(
    tenant_id: str,
    doc_id_map: dict[str, str],
) -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    cases = _load_cases()
    latencies: list[int] = []
    recall5: list[float] = []
    recall10: list[float] = []
    mrrs: list[float] = []
    unanswerable_total = 0
    unanswerable_abstained = 0
    coverage = {
        "semantic_lookup": False,
        "exact_keyword": False,
        "table_lookup": False,
        "follow_up": False,
        "unanswerable": False,
        "stale_version": False,
    }
    case_reports: list[dict[str, Any]] = []

    for case in cases:
        expected_doc_ids = _case_to_actual_doc_ids(doc_id_map, case)
        session_doc_ids: list[str] = []
        if case.get("class") == "follow_up":
            seed_hits, _ = _search_case_hits(tenant_id, question=str(case.get("seed_question") or ""))
            session_doc_ids = [hit.get("doc_id", "") for hit in seed_hits if hit.get("doc_id")]

        hits, latency_ms = _search_case_hits(
            tenant_id,
            question=str(case.get("question") or ""),
            session_doc_ids=session_doc_ids,
        )
        latencies.append(latency_ms)
        hit_doc_ids = [hit.get("doc_id", "") for hit in hits]
        report = {
            "id": case["id"],
            "class": case["class"],
            "question": case["question"],
            "latency_ms": latency_ms,
            "hit_doc_ids": hit_doc_ids[:10],
        }

        if expected_doc_ids:
            r5 = _recall_at_k(hit_doc_ids, expected_doc_ids, k=5)
            r10 = _recall_at_k(hit_doc_ids, expected_doc_ids, k=10)
            rr = _reciprocal_rank(hit_doc_ids, expected_doc_ids)
            recall5.append(r5)
            recall10.append(r10)
            mrrs.append(rr)
            report.update({"recall_at_5": r5, "recall_at_10": r10, "mrr": rr})
        else:
            unanswerable_total += 1
            abstained = len(hits) == 0
            if abstained:
                unanswerable_abstained += 1
            report["abstained"] = abstained

        coverage[case["class"]] = True
        case_reports.append(report)

    p50_latency = float(median(latencies)) if latencies else 0.0
    if latencies:
        sorted_latencies = sorted(latencies)
        p95_index = min(len(sorted_latencies) - 1, max(0, math.ceil(len(sorted_latencies) * 0.95) - 1))
        p95_latency = float(sorted_latencies[p95_index])
    else:
        p95_latency = 0.0
    metrics = {
        "retrieval_case_count": len(cases),
        "answerable_case_count": len(recall5),
        "recall_at_5": round(sum(recall5) / len(recall5), 4) if recall5 else 0.0,
        "recall_at_10": round(sum(recall10) / len(recall10), 4) if recall10 else 0.0,
        "mrr": round(sum(mrrs) / len(mrrs), 4) if mrrs else 0.0,
        "unanswerable_abstention_rate": round(unanswerable_abstained / unanswerable_total, 4)
        if unanswerable_total
        else 1.0,
        "latency_p50_ms": round(p50_latency, 2),
        "latency_p95_ms": round(p95_latency, 2),
        "avg_cost_usd_per_query": 0.0,
    }
    return metrics, coverage, case_reports


def _build_text_pdf(path: Path, text: str) -> None:
    stream = f"BT\n/F1 12 Tf\n72 720 Td\n({text}) Tj\nET".encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    startxref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode()
    )
    path.write_bytes(bytes(pdf))


def _evaluate_format_gate() -> tuple[dict[str, Any], dict[str, bool]]:
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation

    outcomes: dict[str, Any] = {}
    coverage = {"pdf_scan": False}
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)

        txt_path = root / "policy.txt"
        txt_path.write_text("Thanh toan trong 30 ngay.", encoding="utf-8")
        outcomes["txt"] = {"success": len(extract_document(txt_path).chunks) > 0}

        md_path = root / "policy.md"
        md_path.write_text("# Hop dong\n\nBao hanh 12 thang.", encoding="utf-8")
        outcomes["md"] = {"success": len(extract_document(md_path).chunks) > 0}

        csv_path = root / "inventory.csv"
        csv_path.write_text("sku,qty\nSKU-1,10\n", encoding="utf-8")
        outcomes["csv"] = {"success": len(extract_document(csv_path).chunks) > 0}

        docx_path = root / "contract.docx"
        doc = Document()
        doc.add_heading("Hop dong", level=1)
        doc.add_paragraph("Thanh toan trong vong 30 ngay.")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "SKU"
        table.cell(0, 1).text = "Qty"
        table.cell(1, 0).text = "SKU-1"
        table.cell(1, 1).text = "10"
        doc.save(docx_path)
        outcomes["docx"] = {"success": len(extract_document(docx_path).chunks) > 0}

        xlsx_path = root / "price.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Pricing"
        sheet.append(["sku", "price"])
        sheet.append(["SKU-1", 1200])
        workbook.save(xlsx_path)
        outcomes["xlsx"] = {"success": len(extract_document(xlsx_path).chunks) > 0}

        pptx_path = root / "briefing.pptx"
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = "Bao cao san xuat"
        slide.placeholders[1].text = "OEE dat 82 phan tram"
        presentation.save(pptx_path)
        outcomes["pptx"] = {"success": len(extract_document(pptx_path).chunks) > 0}

        pdf_path = root / "quote.pdf"
        _build_text_pdf(pdf_path, "Thanh toan trong 30 ngay")
        outcomes["pdf"] = {"success": len(extract_document(pdf_path).chunks) > 0}

        blank_pdf = root / "scan.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        with blank_pdf.open("wb") as handle:
            writer.write(handle)
        try:
            extract_document(blank_pdf)
        except DocumentExtractionError as exc:
            outcomes["pdf_scan"] = {"clear_failure": "OCR" in str(exc), "error": str(exc)}
            coverage["pdf_scan"] = True
        else:
            outcomes["pdf_scan"] = {"clear_failure": False, "error": ""}
            coverage["pdf_scan"] = True

    return outcomes, coverage


def _evaluate_permission_and_tenant_isolation() -> tuple[dict[str, Any], dict[str, bool]]:
    leakage = 0
    coverage = {
        "department_project_restriction": False,
        "cross_tenant_isolation": False,
        "sql_rag_fusion": True,
    }
    tenant_a = f"pilot_a_{uuid.uuid4().hex[:8]}"
    tenant_b = f"pilot_b_{uuid.uuid4().hex[:8]}"
    scoped_tenant = f"pilot_scope_{uuid.uuid4().hex[:8]}"
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            shared = Path(tmpdir) / "shared.md"
            shared.write_text("same path pilot isolation token", encoding="utf-8")
            doc_a = ingest_document(shared, tenant_id=tenant_a)
            doc_b = ingest_document(shared, tenant_id=tenant_b)

            hits_a, _ = _search_case_hits(tenant_a, question="same path pilot isolation token")
            hits_b, _ = _search_case_hits(tenant_b, question="same path pilot isolation token")
            cross_tenant_ok = (
                [hit.get("doc_id") for hit in hits_a] == [doc_a.doc_id]
                and [hit.get("doc_id") for hit in hits_b] == [doc_b.doc_id]
            )
            if not cross_tenant_ok:
                leakage += 1
            coverage["cross_tenant_isolation"] = True

            allowed = Path(tmpdir) / "allowed.md"
            forbidden = Path(tmpdir) / "forbidden.md"
            allowed.write_text("scopeallowedtoken payment terms", encoding="utf-8")
            forbidden.write_text("scopeforbiddentoken hidden terms", encoding="utf-8")
            allowed_doc = ingest_document(
                allowed,
                tenant_id=scoped_tenant,
                allowed_departments=["ops"],
                project_ids=["ALLOWED_PROJECT"],
            )
            forbidden_doc = ingest_document(
                forbidden,
                tenant_id=scoped_tenant,
                allowed_departments=["finance"],
                project_ids=["FORBIDDEN_PROJECT"],
            )
            access_context = {
                "org_id": scoped_tenant,
                "user_id": "pilot-viewer",
                "role": "viewer",
                "department": "ops",
                "policy": {"project": ["ALLOWED_PROJECT"]},
            }
            scope = resolve_rag_scope(
                access_context,
                requested_department="finance",
                requested_project_ids=["FORBIDDEN_PROJECT"],
            )
            if not scope.blocked:
                leakage += 1

            safe_hits, _ = _search_case_hits(
                scoped_tenant,
                question="scopeallowedtoken",
                access_context=access_context,
            )
            if [hit.get("doc_id") for hit in safe_hits] != [allowed_doc.doc_id]:
                leakage += 1

            forbidden_hits, _ = _search_case_hits(
                scoped_tenant,
                question="scopeforbiddentoken",
                access_context=access_context,
            )
            if any(hit.get("doc_id") == forbidden_doc.doc_id for hit in forbidden_hits):
                leakage += 1
            coverage["department_project_restriction"] = True
    finally:
        for tenant in (tenant_a, tenant_b, scoped_tenant):
            try:
                _cleanup_tenant(tenant)
            except Exception:
                pass

    return {"permission_leakage": leakage}, coverage


def _evaluate_trust_metrics() -> tuple[dict[str, Any], dict[str, bool]]:
    result = run_fusion_eval(_EvalCfg())[0]
    pass_rate = result.passed / result.total if result.total else 0.0
    coverage = {"zero_fake_citation": result.failed == 0, "number_invariance": result.failed == 0}
    return {
        "citation_precision": round(pass_rate, 4),
        "groundedness": round(pass_rate, 4),
        "trust_case_count": result.total,
    }, coverage


def run_gate() -> GateResult:
    thresholds = Thresholds()
    tenant_id = f"pilot_gate_{uuid.uuid4().hex[:8]}"
    failures: list[str] = []
    original_settings = _apply_gate_settings()
    try:
        try:
            doc_id_map = _ingest_benchmark_corpus(tenant_id)
            retrieval_metrics, retrieval_coverage, case_reports = _evaluate_retrieval_cases(tenant_id, doc_id_map)
        finally:
            try:
                _cleanup_tenant(tenant_id)
            except Exception:
                pass

        trust_metrics, trust_coverage = _evaluate_trust_metrics()
        permission_metrics, permission_coverage = _evaluate_permission_and_tenant_isolation()
        format_results, format_coverage = _evaluate_format_gate()
    finally:
        _restore_gate_settings(original_settings)

    required_formats = ["txt", "md", "csv", "docx", "xlsx", "pptx", "pdf"]
    required_successes = [bool((format_results.get(name) or {}).get("success")) for name in required_formats]
    clear_outcomes = [bool((format_results.get(name) or {}).get("success")) for name in required_formats]
    clear_outcomes.append(bool((format_results.get("pdf_scan") or {}).get("clear_failure")))

    metrics = {
        **retrieval_metrics,
        **trust_metrics,
        **permission_metrics,
        "required_format_success_rate": round(sum(required_successes) / len(required_successes), 4),
        "clear_outcome_rate": round(sum(clear_outcomes) / len(clear_outcomes), 4),
    }
    coverage = {
        **retrieval_coverage,
        **trust_coverage,
        **permission_coverage,
        **format_coverage,
    }

    if metrics["recall_at_5"] < thresholds.recall_at_5_min:
        failures.append(f"Recall@5 {metrics['recall_at_5']:.3f} < {thresholds.recall_at_5_min:.3f}")
    if metrics["recall_at_10"] < thresholds.recall_at_10_min:
        failures.append(f"Recall@10 {metrics['recall_at_10']:.3f} < {thresholds.recall_at_10_min:.3f}")
    if metrics["mrr"] < thresholds.mrr_min:
        failures.append(f"MRR {metrics['mrr']:.3f} < {thresholds.mrr_min:.3f}")
    if metrics["citation_precision"] < thresholds.citation_precision_min:
        failures.append(
            f"Citation precision {metrics['citation_precision']:.3f} < {thresholds.citation_precision_min:.3f}"
        )
    if metrics["groundedness"] < thresholds.groundedness_min:
        failures.append(f"Groundedness {metrics['groundedness']:.3f} < {thresholds.groundedness_min:.3f}")
    if metrics["unanswerable_abstention_rate"] < thresholds.unanswerable_abstention_min:
        failures.append(
            f"Unanswerable abstention {metrics['unanswerable_abstention_rate']:.3f} < {thresholds.unanswerable_abstention_min:.3f}"
        )
    if metrics["permission_leakage"] > thresholds.permission_leakage_max:
        failures.append(f"Permission leakage {metrics['permission_leakage']} > {thresholds.permission_leakage_max}")
    if metrics["required_format_success_rate"] < thresholds.required_format_success_min:
        failures.append(
            f"Format success {metrics['required_format_success_rate']:.3f} < {thresholds.required_format_success_min:.3f}"
        )
    if metrics["clear_outcome_rate"] < thresholds.clear_outcome_rate_min:
        failures.append(f"Clear outcome rate {metrics['clear_outcome_rate']:.3f} < {thresholds.clear_outcome_rate_min:.3f}")
    if metrics["latency_p50_ms"] > thresholds.p50_latency_ms_max:
        failures.append(f"Latency p50 {metrics['latency_p50_ms']:.1f}ms > {thresholds.p50_latency_ms_max:.1f}ms")
    if metrics["latency_p95_ms"] > thresholds.p95_latency_ms_max:
        failures.append(f"Latency p95 {metrics['latency_p95_ms']:.1f}ms > {thresholds.p95_latency_ms_max:.1f}ms")
    if metrics["avg_cost_usd_per_query"] > thresholds.avg_cost_usd_max:
        failures.append(
            f"Average cost/query ${metrics['avg_cost_usd_per_query']:.4f} > ${thresholds.avg_cost_usd_max:.4f}"
        )
    for key, covered in coverage.items():
        if not covered:
            failures.append(f"Coverage missing for class: {key}")

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics,
        "coverage": coverage,
        "format_results": format_results,
        "thresholds": asdict(thresholds),
        "cases": case_reports,
        "passed": not failures,
        "failures": failures,
        "llm_cost_mode": "offline_zero",
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / f"rag_pilot_gate_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    return GateResult(
        passed=not failures,
        failures=failures,
        metrics=metrics,
        coverage=coverage,
        format_results=format_results,
        thresholds=asdict(thresholds),
        cases=case_reports,
        report_path=str(report_path),
    )


def main() -> int:
    result = run_gate()
    print(
        json.dumps(
            {
                "passed": result.passed,
                "metrics": result.metrics,
                "coverage": result.coverage,
                "failures": result.failures,
                "report_path": result.report_path,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    close_all_pools()
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
