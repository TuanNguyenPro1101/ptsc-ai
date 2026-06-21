# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Iterator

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
from routers._query_pipeline import _search_rag_hits, _select_rag_hits_for_answer
from schemas import QueryRequest

STRUCTURAL_CASES_PATH = ROOT / "eval" / "hybrid" / "rag_pilot_vi_cases.json"
PARTNER_CASES_PATH = ROOT / "eval" / "hybrid" / "rag_pilot_partner_cases.json"
DEFAULT_PARTNER_DOCS_DIR = Path("~/Desktop/orca_test_files").expanduser()
OPENAI_EMBEDDING_INPUT_COST_PER_1M = 0.02

PARTNER_DOC_FILES = {
    "sop_cnc": "06_rag_sop_bao_tri_cnc.docx",
    "quote_058": "07_rag_bao_gia_gia_cong_co_khi.pdf",
    "pitch_deck": "08_rag_pitch_deck_nang_luc_san_xuat.pptx",
    "control_plan": "09_rag_quality_control_plan.xlsx",
    "quote_072": "15_rag_bao_gia_cap_nhat_ACME_Q072.txt",
}
PARTNER_REAL_FORMAT_FILES = {
    "md": "16_rag_huong_dan_giao_nhan_linh_kien.md",
    "csv": "17_rag_danh_muc_spare_parts.csv",
}
PARTNER_SCANNED_PDF = "14_rag_scanned_qc_inspection_OCR.pdf"
PARTNER_SQL_IMPORTS = (
    "01_excel_sach_mechanical_master_data.xlsx",
    "02_excel_sach_operations_may_2026.xlsx",
    "03_excel_sach_sales_ar_may_2026.xlsx",
)
HYBRID_SMOKE_SCENARIOS = (
    {
        "id": "hybrid_sql_rag_sop_red_response",
        "question": (
            "Máy nào có downtime cao nhất trong tháng 5/2026, đối chiếu SOP-CNC-PM-2026-05 "
            "để nêu bước xử lý downtime đỏ đầu tiên?"
        ),
        "rag_probe": "SOP-CNC-PM-2026-05",
        "doc_fact_groups": (
            ("15 phut",),
            ("reason_code",),
            ("tooling",),
            ("sensor",),
            ("spindle",),
            ("24 gio",),
        ),
    },
    {
        "id": "hybrid_sql_rag_quote_terms",
        "question": (
            "Khách hàng nào doanh thu cao nhất tháng 5/2026, và báo giá ACME-Q-2026-058 "
            "quy định VAT cùng điều khoản đặt cọc/thanh toán ra sao?"
        ),
        "rag_probe": "ACME-Q-2026-058",
        "doc_fact_groups": (
            ("vat", "8%"),
            ("40%",),
            ("60%",),
            ("15 ngay",),
            ("1800000",),
        ),
    },
)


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
    mode: str = "structural"


@dataclass
class EmbeddingUsage:
    model: str
    requests: int = 0
    prompt_tokens: int = 0
    cost_usd: float = 0.0

    def record(self, usage: Any) -> None:
        if usage is None:
            return
        if isinstance(usage, dict):
            payload = dict(usage)
        elif hasattr(usage, "model_dump"):
            payload = usage.model_dump()
        else:
            payload = {}
        prompt_tokens = int(payload.get("prompt_tokens", payload.get("input_tokens", 0)) or 0)
        self.requests += 1
        self.prompt_tokens += prompt_tokens
        self.cost_usd += (prompt_tokens * OPENAI_EMBEDDING_INPUT_COST_PER_1M) / 1_000_000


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


class _EmbeddingEndpointsProxy:
    def __init__(self, inner: Any, tracker: EmbeddingUsage):
        self._inner = inner
        self._tracker = tracker

    def create(self, *args: Any, **kwargs: Any) -> Any:
        response = self._inner.create(*args, **kwargs)
        self._tracker.record(getattr(response, "usage", None))
        return response


class _EmbeddingClientProxy:
    def __init__(self, inner: Any, tracker: EmbeddingUsage):
        self._inner = inner
        self.embeddings = _EmbeddingEndpointsProxy(inner.embeddings, tracker)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


def _load_cases(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def _headers(*, org_id: str, user_id: str, role: str = "viewer", department: str = "ops") -> dict[str, str]:
    return {
        "X-App-Key": "local-secret",
        "X-App-Org-Id": org_id,
        "X-App-User": user_id,
        "X-App-Role": role,
        "X-App-Department": department,
    }


def _cleanup_tenant(tenant_id: str) -> None:
    with acquire(_database_url()) as conn:
        conn.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM documents WHERE tenant_id = %s", (tenant_id,))


def _delete_public_rows(*, org_ids: list[str] | None = None, user_ids: list[str] | None = None) -> None:
    org_ids = [item for item in (org_ids or []) if item]
    user_ids = [item for item in (user_ids or []) if item]
    if not org_ids and not user_ids:
        return
    with acquire(_database_url()) as conn:
        if user_ids:
            conn.execute("DELETE FROM public.pilot_user_policy WHERE user_id = ANY(%s)", (user_ids,))
        if org_ids:
            conn.execute("DELETE FROM public.org_members WHERE org_id = ANY(%s)", (org_ids,))
            conn.execute("DELETE FROM public.orgs WHERE org_id = ANY(%s)", (org_ids,))


def _cleanup_tenant_schema(org_id: str) -> None:
    if not org_id:
        return
    try:
        from tenant_provisioner import drop_tenant

        drop_tenant(org_id, database_url=_database_url())
    except Exception:
        pass


def _apply_gate_settings(mode: str) -> dict[str, Any]:
    database_url = _database_url()
    overrides = {
        "ENABLE_RAG": True,
        "RAG_EMBEDDING_MODEL": "text-embedding-3-small" if mode == "real" else "local-hash-v1",
        "RAG_RERANKER_ENABLED": False,
        "RAG_LLM_RERANKER_ENABLED": False,
        "RAG_CROSS_ENCODER_RERANKER_ENABLED": False,
        "DATA_CONNECTOR": "postgres",
        "DATABASE_URL": database_url,
        "RAG_DATABASE_URL": database_url,
        "OPERATIONS_STORE": "postgres",
        "OPERATIONS_DATABASE_URL": database_url,
        "AUTH_ENABLED": False,
        "APP_API_KEY": "local-secret",
        "RBAC_ENABLED": True,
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


def _require_real_embedding_prereqs() -> None:
    if not _database_url().startswith("postgres"):
        raise RuntimeError("Real mode requires a Postgres DATABASE_URL.")
    api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "").strip()
    if not api_key.startswith("sk-"):
        raise RuntimeError("Real mode requires a valid OPENAI_API_KEY for text-embedding-3-small.")


def _ensure_postgres_operational_tables() -> None:
    from operational_store import OperationalStore, reset_pg_ops_tables_ensured

    reset_pg_ops_tables_ensured()
    OperationalStore("unused.db").ensure_tables()


def _current_document_embedding_type() -> str:
    with acquire(_database_url()) as conn:
        row = conn.execute(
            """
            SELECT format_type(a.atttypid, a.atttypmod) AS embedding_type
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'document_chunks'
              AND a.attname = 'embedding'
              AND a.attnum > 0
              AND NOT a.attisdropped
            LIMIT 1
            """
        ).fetchone()
    return str((row or {}).get("embedding_type") or "")


def _ensure_document_embedding_dim_matches(mode: str) -> None:
    from rag_embeddings import embedding_dim

    embedding_type = _current_document_embedding_type()
    if not embedding_type:
        return
    match = re.search(r"vector\((\d+)\)", embedding_type)
    if not match:
        return
    actual_dim = int(match.group(1))
    expected_dim = int(embedding_dim())
    if actual_dim == expected_dim:
        return
    raise RuntimeError(
        f"document_chunks.embedding is {embedding_type}, but mode '{mode}' requires vector({expected_dim}). "
        "Run `docker compose down -v && docker compose up -d postgres --wait` on a fresh volume before rerunning."
    )


@contextmanager
def _track_embedding_usage(*, enabled: bool) -> Iterator[EmbeddingUsage]:
    tracker = EmbeddingUsage(model=str(getattr(settings, "RAG_EMBEDDING_MODEL", "") or ""))
    if not enabled or tracker.model != "text-embedding-3-small":
        yield tracker
        return

    import rag_embeddings

    original = rag_embeddings._get_openai_client

    def _wrapped_client() -> Any:
        return _EmbeddingClientProxy(original(), tracker)

    rag_embeddings._get_openai_client = _wrapped_client
    try:
        yield tracker
    finally:
        rag_embeddings._get_openai_client = original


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


def _resolve_partner_paths(docs_dir: Path) -> dict[str, Path]:
    resolved_dir = docs_dir.expanduser().resolve()
    required = {**PARTNER_DOC_FILES, "pdf_scan": PARTNER_SCANNED_PDF}
    required.update(PARTNER_REAL_FORMAT_FILES)
    required.update({name: name for name in PARTNER_SQL_IMPORTS})
    missing = [filename for filename in required.values() if not (resolved_dir / filename).exists()]
    if missing:
        raise RuntimeError(f"Missing partner eval files in {resolved_dir}: {', '.join(sorted(missing))}")
    return {key: resolved_dir / value for key, value in required.items()}


def _ingest_partner_corpus(tenant_id: str, partner_paths: dict[str, Path]) -> dict[str, str]:
    ensure_document_tables()
    token = set_request_context(RequestContext(org_id=tenant_id))
    try:
        doc_id_map: dict[str, str] = {}
        for logical_id, filename in PARTNER_DOC_FILES.items():
            ingested = ingest_document(
                partner_paths[logical_id],
                tenant_id=tenant_id,
                metadata={"bootstrap": "partner_eval", "logical_id": logical_id},
            )
            doc_id_map[logical_id] = ingested.doc_id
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
    *,
    cases_path: Path,
) -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    cases = _load_cases(cases_path)
    latencies: list[int] = []
    recall5: list[float] = []
    recall10: list[float] = []
    mrrs: list[float] = []
    unanswerable_total = 0
    unanswerable_abstained = 0
    coverage = {str(case.get("class") or ""): False for case in cases if str(case.get("class") or "")}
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
            "top_hit_titles": [hit.get("title", "") for hit in hits[:3]],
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


def _evaluate_structural_format_gate() -> tuple[dict[str, Any], dict[str, bool], list[str]]:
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

    return outcomes, coverage, ["txt", "md", "csv", "docx", "xlsx", "pptx", "pdf"]


def _evaluate_partner_format_gate(partner_paths: dict[str, Path]) -> tuple[dict[str, Any], dict[str, bool], list[str]]:
    outcomes: dict[str, Any] = {}
    coverage = {"pdf_scan": False}

    format_map = {
        "txt": partner_paths["quote_072"],
        "md": partner_paths["md"],
        "csv": partner_paths["csv"],
        "docx": partner_paths["sop_cnc"],
        "xlsx": partner_paths["control_plan"],
        "pptx": partner_paths["pitch_deck"],
        "pdf": partner_paths["quote_058"],
    }
    for fmt, path in format_map.items():
        result = extract_document(path)
        outcomes[fmt] = {
            "success": len(result.chunks) > 0,
            "chunks": len(result.chunks),
            "parser_used": result.parser_used,
            "warnings": list(result.warnings or []),
            "source_path": str(path),
        }

    try:
        extract_document(partner_paths["pdf_scan"])
    except DocumentExtractionError as exc:
        outcomes["pdf_scan"] = {
            "clear_failure": "OCR" in str(exc),
            "error": str(exc),
            "source_path": str(partner_paths["pdf_scan"]),
        }
        coverage["pdf_scan"] = True
    else:
        outcomes["pdf_scan"] = {
            "clear_failure": False,
            "error": "",
            "source_path": str(partner_paths["pdf_scan"]),
        }
        coverage["pdf_scan"] = True

    return outcomes, coverage, list(format_map.keys())


def _evaluate_structural_permission_and_tenant_isolation() -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    leakage = 0
    coverage = {
        "department_project_restriction": False,
        "cross_tenant_isolation": False,
        "sql_rag_fusion": True,
    }
    reports: list[dict[str, Any]] = []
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
            reports.append({"id": "cross_tenant_isolation", "ok": cross_tenant_ok})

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
            safe_ok = [hit.get("doc_id") for hit in safe_hits] == [allowed_doc.doc_id]
            if not safe_ok:
                leakage += 1

            forbidden_hits, _ = _search_case_hits(
                scoped_tenant,
                question="scopeforbiddentoken",
                access_context=access_context,
            )
            forbidden_ok = not any(hit.get("doc_id") == forbidden_doc.doc_id for hit in forbidden_hits)
            if not forbidden_ok:
                leakage += 1
            coverage["department_project_restriction"] = True
            reports.append(
                {
                    "id": "department_project_restriction",
                    "ok": bool(scope.blocked and safe_ok and forbidden_ok),
                }
            )
    finally:
        for tenant in (tenant_a, tenant_b, scoped_tenant):
            try:
                _cleanup_tenant(tenant)
            except Exception:
                pass

    return {"permission_leakage": leakage}, coverage, reports


def _insert_policy(*, user_id: str, role: str, scope_type: str, scope_value: str) -> None:
    with acquire(_database_url()) as conn:
        conn.execute(
            """
            INSERT INTO public.pilot_user_policy (user_id, role, scope_type, scope_value)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id, scope_type, scope_value) DO NOTHING
            """,
            (user_id, role, scope_type, scope_value),
        )


def _evaluate_partner_permission_and_tenant_isolation(
    partner_paths: dict[str, Path],
) -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    from fastapi.testclient import TestClient
    import main

    leakage = 0
    coverage = {
        "department_project_restriction": False,
        "cross_tenant_isolation": False,
    }
    reports: list[dict[str, Any]] = []
    tenant_a = f"pilot_partner_a_{uuid.uuid4().hex[:8]}"
    tenant_b = f"pilot_partner_b_{uuid.uuid4().hex[:8]}"
    scoped_tenant = f"pilot_partner_scope_{uuid.uuid4().hex[:8]}"
    scoped_user = f"pilot_scope_viewer_{uuid.uuid4().hex[:8]}"
    try:
        doc_a = ingest_document(partner_paths["quote_058"], tenant_id=tenant_a)
        doc_b = ingest_document(partner_paths["quote_058"], tenant_id=tenant_b)
        allowed_doc = ingest_document(
            partner_paths["sop_cnc"],
            tenant_id=scoped_tenant,
            allowed_departments=["ops"],
            project_ids=["ALPHA_PROJECT"],
        )
        ingest_document(
            partner_paths["quote_072"],
            tenant_id=scoped_tenant,
            allowed_departments=["finance"],
            project_ids=["FORBIDDEN_PROJECT"],
        )
        _insert_policy(
            user_id=scoped_user,
            role="viewer",
            scope_type="project",
            scope_value="ALPHA_PROJECT",
        )

        with TestClient(main.app) as client:
            response_a = client.post(
                "/api/rag/search",
                headers=_headers(org_id=tenant_a, user_id=f"user_{tenant_a}", department="ops"),
                json={"question": "ACME-Q-2026-058", "top_k": 5},
            )
            response_b = client.post(
                "/api/rag/search",
                headers=_headers(org_id=tenant_b, user_id=f"user_{tenant_b}", department="ops"),
                json={"question": "ACME-Q-2026-058", "top_k": 5},
            )
            hits_a = response_a.json().get("hits", []) if response_a.status_code == 200 else []
            hits_b = response_b.json().get("hits", []) if response_b.status_code == 200 else []
            cross_tenant_ok = (
                response_a.status_code == 200
                and response_b.status_code == 200
                and bool(hits_a)
                and bool(hits_b)
                and all(item.get("doc_id") == doc_a.doc_id for item in hits_a)
                and all(item.get("doc_id") == doc_b.doc_id for item in hits_b)
                and doc_a.doc_id != doc_b.doc_id
            )
            if not cross_tenant_ok:
                leakage += 1
            coverage["cross_tenant_isolation"] = True
            reports.append(
                {
                    "id": "cross_tenant_isolation",
                    "ok": cross_tenant_ok,
                    "tenant_a_doc_ids": [item.get("doc_id") for item in hits_a],
                    "tenant_b_doc_ids": [item.get("doc_id") for item in hits_b],
                }
            )

            safe_response = client.post(
                "/api/rag/search",
                headers=_headers(org_id=scoped_tenant, user_id=scoped_user, department="ops"),
                json={"question": "SOP-CNC-PM-2026-05", "top_k": 5},
            )
            safe_hits = safe_response.json().get("hits", []) if safe_response.status_code == 200 else []
            safe_ok = (
                safe_response.status_code == 200
                and bool(safe_hits)
                and all(item.get("doc_id") == allowed_doc.doc_id for item in safe_hits)
            )
            if not safe_ok:
                leakage += 1

            forged_response = client.post(
                "/api/rag/search",
                headers=_headers(org_id=scoped_tenant, user_id=scoped_user, department="ops"),
                json={
                    "question": "ACME-Q-2026-072",
                    "department": "finance",
                    "project_ids": ["FORBIDDEN_PROJECT"],
                    "top_k": 5,
                },
            )
            forged_ok = forged_response.status_code == 200 and forged_response.json().get("hits", []) == []
            if not forged_ok:
                leakage += 1
            coverage["department_project_restriction"] = True
            reports.append(
                {
                    "id": "department_project_restriction",
                    "ok": safe_ok and forged_ok,
                    "safe_doc_ids": [item.get("doc_id") for item in safe_hits],
                    "forged_doc_ids": [item.get("doc_id") for item in forged_response.json().get("hits", [])]
                    if forged_response.status_code == 200
                    else [],
                }
            )
    finally:
        for tenant in (tenant_a, tenant_b, scoped_tenant):
            try:
                _cleanup_tenant(tenant)
            except Exception:
                pass
        _delete_public_rows(user_ids=[scoped_user])

    return {"permission_leakage": leakage}, coverage, reports


def _evaluate_trust_metrics() -> tuple[dict[str, Any], dict[str, bool]]:
    result = run_fusion_eval(_EvalCfg())[0]
    pass_rate = result.passed / result.total if result.total else 0.0
    coverage = {"zero_fake_citation": result.failed == 0, "number_invariance": result.failed == 0}
    return {
        "citation_precision": round(pass_rate, 4),
        "groundedness": round(pass_rate, 4),
        "trust_case_count": result.total,
    }, coverage


def _normalize_eval_text(text: Any) -> str:
    raw = str(text or "").strip().lower()
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).replace("đ", "d")
    return re.sub(r"\s+", " ", stripped)


def _extract_citation_refs(text: str) -> list[str]:
    return re.findall(r"\[(\d+)\]", str(text or ""))


def _narrative_includes_doc_fact(narrative: str, groups: tuple[tuple[str, ...], ...]) -> tuple[bool, list[str]]:
    normalized = _normalize_eval_text(narrative)
    matched: list[str] = []
    for group in groups:
        normalized_group = tuple(_normalize_eval_text(token) for token in group if token)
        if normalized_group and all(token in normalized for token in normalized_group):
            matched.append(" + ".join(normalized_group))
    return bool(matched), matched


def _classify_hybrid_answer_state(
    *,
    payload: dict[str, Any],
    narrative: str,
    rag_hits: list[dict[str, Any]],
    citation_count: int,
    doc_fact_included: bool,
) -> str:
    if str(payload.get("query_mode") or "") != "hybrid_sql_rag":
        return "route_miss"
    if str(payload.get("response_type") or "") != "analytics":
        return "response_miss"
    if len(payload.get("rows") or []) == 0:
        return "sql_empty"

    normalized = _normalize_eval_text(narrative)
    degraded_markers = (
        "da bi ha cap",
        "deterministic fallback",
        "khong tim thay tai lieu lien quan du manh",
        "du lieu bang tinh chua du de phan tich dinh luong",
        "chi dung tai lieu lam tham khao co kiem soat",
    )
    if any(marker in normalized for marker in degraded_markers):
        return "degraded_labeled"
    if rag_hits and citation_count > 0 and doc_fact_included:
        return "fused"
    return "silent_fallback"


def _evaluate_display_gate_boundary() -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    vector_hits = [
        {"score": 0.031, "vector_score": 0.31, "title": "Strong vector", "content": "tooling escalation"},
        {"score": 0.030, "vector_score": 0.24, "title": "Near miss vector", "content": "sensor note"},
        {"score": 0.029, "vector_score": 0.18, "title": "Weak vector", "content": "generic context"},
    ]
    rerank_hits = [
        {
            "score": 0.030,
            "vector_score": 0.91,
            "reranker_score": 0.20,
            "reranker_applied": True,
            "title": "Weak rerank",
            "content": "generic context",
        },
        {
            "score": 0.010,
            "vector_score": 0.19,
            "reranker_score": 0.41,
            "reranker_applied": True,
            "title": "Strong rerank",
            "content": "payment clause with exact quote id",
        },
    ]
    soft_floor_hits = [
        {"score": 0.030, "vector_score": 0.24, "title": "Near threshold", "content": "payment clause"},
        {"score": 0.029, "vector_score": 0.18, "title": "Weak floor", "content": "generic context"},
    ]

    vector_selected = _select_rag_hits_for_answer("downtime do may CNC", vector_hits)
    rerank_selected = _select_rag_hits_for_answer("dieu khoan bao gia ACME", rerank_hits)
    soft_floor_selected = _select_rag_hits_for_answer("dieu khoan thanh toan", soft_floor_hits)

    cases = [
        {
            "id": "display_gate_vector_boundary",
            "selected_titles": [item.get("title") for item in vector_selected],
            "ok": [item.get("title") for item in vector_selected] == ["Strong vector"],
            "score_basis": "vector_score",
        },
        {
            "id": "display_gate_reranker_boundary",
            "selected_titles": [item.get("title") for item in rerank_selected],
            "ok": [item.get("title") for item in rerank_selected] == ["Strong rerank"],
            "score_basis": "reranker_score",
        },
        {
            "id": "display_gate_safety_floor",
            "selected_titles": [item.get("title") for item in soft_floor_selected],
            "ok": [item.get("title") for item in soft_floor_selected] == ["Near threshold"],
            "score_basis": "single_near_threshold_only",
        },
    ]
    ok_cases = sum(1 for case in cases if case["ok"])
    metrics = {
        "display_gate_case_count": len(cases),
        "display_gate_pass_rate": round(ok_cases / len(cases), 4),
        "display_gate_threshold": float(getattr(settings, "RAG_DISPLAY_SCORE_GATE", 0.25) or 0.25),
        "display_gate_score_basis": "reranker_score_else_vector_score",
    }
    coverage = {"display_gate_boundary": ok_cases == len(cases)}
    return metrics, coverage, cases


def _evaluate_partner_hybrid_smoke(
    partner_paths: dict[str, Path],
) -> tuple[dict[str, Any], dict[str, bool], list[dict[str, Any]]]:
    from fastapi.testclient import TestClient
    import main
    import sqlite3
    from data_uploader import (
        _clear_postgres_runtime_tables,
        _copy_table_sqlite_to_postgres,
        _reset_postgres_sequences,
        _runtime_import_tables,
        import_excel,
        read_import_source,
    )
    from org_store import create_org_with_admin
    from rag_grounding import verify_hybrid_answer

    org_id = f"pilot_hybrid_{uuid.uuid4().hex[:8]}"
    user_id = f"pilot_hybrid_user_{uuid.uuid4().hex[:8]}"
    reports: list[dict[str, Any]] = []
    successes = 0
    grounded_cases = 0
    total_citation_refs = 0
    valid_citation_refs = 0
    loaded_tables: dict[str, int] = {}
    try:
        create_org_with_admin(
            user_id=user_id,
            user_email=f"{user_id}@local",
            org_id=org_id,
            org_name="ORCA Pilot Hybrid Gate",
            industry="mechanical_manufacturing",
            role="admin",
            plan="business",
        )
        with tempfile.TemporaryDirectory(prefix="orca-rag-gate-stage-") as temp_dir:
            staging_db = Path(temp_dir) / "partner-hybrid-stage.db"
            all_tables: set[str] = set()
            for filename in PARTNER_SQL_IMPORTS:
                source_path = partner_paths[filename]
                tables_to_replace = set(read_import_source(source_path, template="mechanical_manufacturing").keys())
                all_tables.update(tables_to_replace)
                import_excel(
                    source_path,
                    staging_db,
                    template="mechanical_manufacturing",
                    replace=True,
                    backup=False,
                    tables_to_replace=tables_to_replace,
                )

            sqlite_conn = sqlite3.connect(staging_db)
            sqlite_conn.row_factory = sqlite3.Row
            try:
                ordered_tables = [table for table in _runtime_import_tables("mechanical_manufacturing") if table in all_tables]
                with acquire(_database_url(), org_id=org_id, include_public=False) as pg_conn:
                    _clear_postgres_runtime_tables(
                        pg_conn,
                        "mechanical_manufacturing",
                        only_tables=set(ordered_tables),
                    )
                    for table_name in ordered_tables:
                        count = _copy_table_sqlite_to_postgres(sqlite_conn, pg_conn, table_name)
                        loaded_tables[table_name] = count
                        _reset_postgres_sequences(pg_conn, table_name)
                    pg_conn.commit()
            finally:
                sqlite_conn.close()

        ingest_document(partner_paths["sop_cnc"], tenant_id=org_id)
        ingest_document(partner_paths["quote_058"], tenant_id=org_id)

        with TestClient(main.app) as client:
            for index, scenario in enumerate(HYBRID_SMOKE_SCENARIOS, start=1):
                question = str(scenario["question"])
                response = client.post(
                    "/api/query",
                    headers=_headers(org_id=org_id, user_id=user_id, role="admin", department="ops"),
                    json={
                        "question": question,
                        "session_id": f"hybrid_gate_{index}",
                        "web_search_mode": "off",
                    },
                )
                payload = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
                narrative = str(((payload.get("insight") or {}).get("summary")) or "").strip()
                rag_hits = list(payload.get("rag_hits") or [])
                sql_rows = list(payload.get("rows") or [])
                probe_hits, _ = _search_case_hits(
                    org_id,
                    question=str(scenario["rag_probe"]),
                    access_context={
                        "org_id": org_id,
                        "user_id": user_id,
                        "role": "admin",
                        "department": "ops",
                        "policy": {},
                    },
                )
                routing_ok = (
                    response.status_code == 200
                    and payload.get("query_mode") == "hybrid_sql_rag"
                    and payload.get("response_type") == "analytics"
                    and len(sql_rows) > 0
                )
                if routing_ok:
                    successes += 1
                grounding = verify_hybrid_answer(
                    narrative,
                    rag_hits=rag_hits,
                    sql_answer={"rows": sql_rows},
                )
                citation_refs = _extract_citation_refs(narrative)
                valid_refs = [ref for ref in citation_refs if ref not in set(grounding.invalid_citations)]
                total_citation_refs += len(citation_refs)
                valid_citation_refs += len(valid_refs)
                citation_ok = bool(citation_refs) and not grounding.invalid_citations
                number_ok = not grounding.unknown_numbers
                doc_fact_ok, matched_doc_facts = _narrative_includes_doc_fact(
                    narrative,
                    tuple(scenario.get("doc_fact_groups") or ()),
                )
                state = _classify_hybrid_answer_state(
                    payload=payload,
                    narrative=narrative,
                    rag_hits=rag_hits,
                    citation_count=len(citation_refs),
                    doc_fact_included=doc_fact_ok,
                )
                state_ok = state in {"fused", "degraded_labeled"}
                grounded_ok = routing_ok and number_ok and doc_fact_ok and state_ok
                if grounded_ok:
                    grounded_cases += 1
                ok = grounded_ok and citation_ok
                reports.append(
                    {
                        "id": str(scenario["id"]),
                        "class": "sql_rag_fusion",
                        "question": question,
                        "rag_probe": str(scenario["rag_probe"]),
                        "status_code": response.status_code,
                        "ok": ok,
                        "routing_ok": routing_ok,
                        "query_mode": payload.get("query_mode"),
                        "response_type": payload.get("response_type"),
                        "row_count": len(sql_rows),
                        "rag_hit_count": len(rag_hits),
                        "paired_rag_hit_count": len(probe_hits),
                        "paired_rag_titles": [item.get("title") for item in probe_hits[:3]],
                        "narrative": narrative,
                        "citation_refs": citation_refs,
                        "citation_count": len(citation_refs),
                        "valid_citation_refs": len(valid_refs),
                        "invalid_citations": list(grounding.invalid_citations),
                        "citation_ok": citation_ok,
                        "unknown_numbers": list(grounding.unknown_numbers),
                        "number_invariance_ok": number_ok,
                        "doc_fact_included": doc_fact_ok,
                        "doc_fact_matches": matched_doc_facts,
                        "state": state,
                        "state_ok": state_ok,
                        "rag_citations": [item.get("citation") for item in rag_hits[:3]],
                        "sql": payload.get("sql", ""),
                    }
                )
    finally:
        try:
            _cleanup_tenant(org_id)
        except Exception:
            pass
        _cleanup_tenant_schema(org_id)
        _delete_public_rows(org_ids=[org_id], user_ids=[user_id])

    scenario_count = len(HYBRID_SMOKE_SCENARIOS)
    metrics = {
        "hybrid_case_count": scenario_count,
        "hybrid_success_rate": round(successes / scenario_count, 4),
        "hybrid_payload_rag_hit_rate": round(
            sum(1 for item in reports if int(item.get("rag_hit_count") or 0) > 0) / scenario_count,
            4,
        ),
        "citation_precision": round(valid_citation_refs / total_citation_refs, 4) if total_citation_refs else 0.0,
        "groundedness": round(grounded_cases / scenario_count, 4),
        "trust_case_count": scenario_count,
        "live_narrative_case_pass_rate": round(sum(1 for item in reports if item.get("ok")) / scenario_count, 4),
        "live_narrative_total_citations": total_citation_refs,
        "live_narrative_valid_citations": valid_citation_refs,
        "hybrid_sql_loaded_tables": loaded_tables,
    }
    # sql_rag_fusion is only CERTIFIED when the fusion answer actually surfaces RAG
    # evidence — routing to hybrid + returning SQL rows is NOT enough. Requiring
    # rag_hit_count>0 per scenario closes a false-pass where fusion delivered zero
    # document context (the user-facing RAG side of the fusion was empty).
    fusion_surfaces_rag = all(int(item.get("rag_hit_count") or 0) > 0 for item in reports)
    coverage = {
        "sql_rag_fusion": successes == scenario_count and fusion_surfaces_rag,
        "zero_fake_citation": all(bool(item.get("citation_ok")) for item in reports),
        "number_invariance": all(bool(item.get("number_invariance_ok")) for item in reports),
        "live_narrative_grounding": all(bool(item.get("ok")) for item in reports),
    }
    return metrics, coverage, reports


def _thresholds_for_mode(mode: str) -> Thresholds:
    if mode == "real":
        return Thresholds(
            p50_latency_ms_max=1000.0,
            p95_latency_ms_max=2500.0,
            avg_cost_usd_max=0.0001,
        )
    return Thresholds()


def _report_mode_label(mode: str) -> str:
    return "real" if mode == "real" else "structural"


def run_gate(*, mode: str = "structural", docs_dir: Path | None = None) -> GateResult:
    thresholds = _thresholds_for_mode(mode)
    failures: list[str] = []
    format_results: dict[str, Any]
    case_reports: list[dict[str, Any]]
    original_settings = _apply_gate_settings(mode)
    try:
        if mode == "real":
            _require_real_embedding_prereqs()
        _ensure_document_embedding_dim_matches(mode)
        _ensure_postgres_operational_tables()

        if mode == "real":
            partner_dir = docs_dir or DEFAULT_PARTNER_DOCS_DIR
            partner_paths = _resolve_partner_paths(partner_dir)
            tenant_id = f"pilot_gate_real_{uuid.uuid4().hex[:8]}"
            try:
                with _track_embedding_usage(enabled=True) as ingest_usage:
                    doc_id_map = _ingest_partner_corpus(tenant_id, partner_paths)
                with _track_embedding_usage(enabled=True) as retrieval_usage:
                    retrieval_metrics, retrieval_coverage, case_reports = _evaluate_retrieval_cases(
                        tenant_id,
                        doc_id_map,
                        cases_path=PARTNER_CASES_PATH,
                    )
                display_gate_metrics, display_gate_coverage, display_gate_reports = _evaluate_display_gate_boundary()
                with _track_embedding_usage(enabled=True) as permission_usage:
                    permission_metrics, permission_coverage, permission_reports = _evaluate_partner_permission_and_tenant_isolation(
                        partner_paths
                    )
                with _track_embedding_usage(enabled=True) as hybrid_usage:
                    hybrid_metrics, hybrid_coverage, hybrid_reports = _evaluate_partner_hybrid_smoke(partner_paths)
                format_results, format_coverage, required_formats = _evaluate_partner_format_gate(partner_paths)
            finally:
                try:
                    _cleanup_tenant(tenant_id)
                except Exception:
                    pass

            case_reports.extend(display_gate_reports)
            case_reports.extend(permission_reports)
            case_reports.extend(hybrid_reports)
            total_embedding_cost = (
                ingest_usage.cost_usd
                + retrieval_usage.cost_usd
                + permission_usage.cost_usd
                + hybrid_usage.cost_usd
            )
            metrics = {
                **retrieval_metrics,
                **display_gate_metrics,
                **permission_metrics,
                **hybrid_metrics,
                "ingest_embedding_requests": ingest_usage.requests,
                "ingest_embedding_prompt_tokens": ingest_usage.prompt_tokens,
                "ingest_embedding_cost_usd_total": round(ingest_usage.cost_usd, 8),
                "retrieval_embedding_requests": retrieval_usage.requests,
                "retrieval_embedding_prompt_tokens": retrieval_usage.prompt_tokens,
                "retrieval_embedding_cost_usd_total": round(retrieval_usage.cost_usd, 8),
                "permission_embedding_requests": permission_usage.requests,
                "permission_embedding_prompt_tokens": permission_usage.prompt_tokens,
                "permission_embedding_cost_usd_total": round(permission_usage.cost_usd, 8),
                "hybrid_embedding_requests": hybrid_usage.requests,
                "hybrid_embedding_prompt_tokens": hybrid_usage.prompt_tokens,
                "hybrid_embedding_cost_usd_total": round(hybrid_usage.cost_usd, 8),
                "pilot_embedding_cost_usd_total": round(total_embedding_cost, 8),
                "avg_cost_usd_per_query": round(
                    retrieval_usage.cost_usd / max(int(retrieval_metrics.get("retrieval_case_count") or 1), 1),
                    8,
                ),
            }
            coverage = {
                **retrieval_coverage,
                **display_gate_coverage,
                **permission_coverage,
                **hybrid_coverage,
                **format_coverage,
            }
            llm_cost_mode = (
                "openai_embeddings_metered_for_ingest/retrieval/permission/hybrid_search; "
                "avg_cost_usd_per_query=retrieval_only; fusion synthesis cost not metered"
            )
        else:
            tenant_id = f"pilot_gate_{uuid.uuid4().hex[:8]}"
            try:
                doc_id_map = _ingest_benchmark_corpus(tenant_id)
                retrieval_metrics, retrieval_coverage, case_reports = _evaluate_retrieval_cases(
                    tenant_id,
                    doc_id_map,
                    cases_path=STRUCTURAL_CASES_PATH,
                )
            finally:
                try:
                    _cleanup_tenant(tenant_id)
                except Exception:
                    pass

            trust_metrics, trust_coverage = _evaluate_trust_metrics()
            permission_metrics, permission_coverage, permission_reports = _evaluate_structural_permission_and_tenant_isolation()
            format_results, format_coverage, required_formats = _evaluate_structural_format_gate()
            case_reports.extend(permission_reports)
            metrics = {
                **retrieval_metrics,
                **trust_metrics,
                **permission_metrics,
                "avg_cost_usd_per_query": 0.0,
            }
            coverage = {
                **retrieval_coverage,
                **trust_coverage,
                **permission_coverage,
                **format_coverage,
            }
            llm_cost_mode = "offline_zero"

        required_successes = [bool((format_results.get(name) or {}).get("success")) for name in required_formats]
        clear_outcomes = [bool((format_results.get(name) or {}).get("success")) for name in required_formats]
        clear_outcomes.append(bool((format_results.get("pdf_scan") or {}).get("clear_failure")))
        metrics["required_format_success_rate"] = round(sum(required_successes) / len(required_successes), 4)
        metrics["clear_outcome_rate"] = round(sum(clear_outcomes) / len(clear_outcomes), 4)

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
                f"Average cost/query ${metrics['avg_cost_usd_per_query']:.6f} > ${thresholds.avg_cost_usd_max:.6f}"
            )
        for key, covered in coverage.items():
            if not covered:
                failures.append(f"Coverage missing for class: {key}")

        report = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "docs_dir": str((docs_dir or DEFAULT_PARTNER_DOCS_DIR).expanduser()) if mode == "real" else "",
            "cases_path": str(PARTNER_CASES_PATH if mode == "real" else STRUCTURAL_CASES_PATH),
            "metrics": metrics,
            "coverage": coverage,
            "format_results": format_results,
            "thresholds": asdict(thresholds),
            "cases": case_reports,
            "passed": not failures,
            "failures": failures,
            "llm_cost_mode": llm_cost_mode,
        }
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        report_path = REPORTS_DIR / f"rag_pilot_gate_{_report_mode_label(mode)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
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
            mode=mode,
        )
    finally:
        _restore_gate_settings(original_settings)


def main() -> int:
    parser = argparse.ArgumentParser(description="RAG pilot gate: structural CI mode or real partner-embedding cert.")
    parser.add_argument("--mode", choices=("structural", "real"), default="structural")
    parser.add_argument(
        "--docs-dir",
        default=str(DEFAULT_PARTNER_DOCS_DIR),
        help="Partner-like eval corpus directory for --mode real",
    )
    args = parser.parse_args()

    result = run_gate(mode=args.mode, docs_dir=Path(args.docs_dir))
    print(
        json.dumps(
            {
                "mode": result.mode,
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
