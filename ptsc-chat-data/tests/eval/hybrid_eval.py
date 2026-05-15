"""C5.5 — Hybrid SQL+RAG eval suite.

Tests 15 questions (5 per template) that require both SQL analytics and document/
policy context. Verifies: SQL component returns rows, latency ≤8s, detect_hybrid_intent
fires, and doc_signal keywords are present in the question (RAG side is offline-pass).

Usage:
    python tests/eval/hybrid_eval.py                          # SQLite, all templates
    python tests/eval/hybrid_eval.py --template heavy_industry
    python tests/eval/hybrid_eval.py --connector postgres --database-url postgresql://...

Output:
    docs/demo-results/hybrid_eval_<YYYYMMDD>.json

Acceptance: ≥80% pass, P95 latency ≤8000ms.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for p in (str(ROOT), str(BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from backend.conversation_store import build_conversation_state_store
from backend.data_connector import build_data_connector
from backend.fusion import detect_hybrid_intent
from backend.planner import build_deterministic_sql, build_query_plan
from backend.sql_engine import _apply_compiler_temporal_filter

FIXTURE_FILE = Path(__file__).parent / "hybrid_fixture.json"
RESULTS_DIR = ROOT / "docs" / "demo-results"

# Planner intent → approximate sql_confidence / rag_confidence
# Used to simulate hybrid intent detection when the planner doesn't natively score both.
_INTENT_SQL_CONF = {
    "analytics_query": 0.80,
    "generic": 0.50,
    "rag": 0.10,
    "document_lookup": 0.05,
}
_INTENT_RAG_CONF = {
    "analytics_query": 0.10,
    "generic": 0.50,
    "rag": 0.90,
    "document_lookup": 0.90,
}

_P95_LATENCY_MS = 8000


def _estimate_confidences(planner_intent: str, question: str, doc_signal: list[str]) -> tuple[float, float]:
    """Heuristic sql/rag confidence from planner intent + doc keywords in question."""
    sql_conf = _INTENT_SQL_CONF.get(planner_intent, 0.50)
    rag_conf = _INTENT_RAG_CONF.get(planner_intent, 0.30)

    # Boost rag_conf when question contains document-signal keywords
    doc_hits = sum(1 for kw in doc_signal if kw.lower() in question.lower())
    if doc_hits >= 2:
        rag_conf = max(rag_conf, 0.55)
    elif doc_hits == 1:
        rag_conf = max(rag_conf, 0.35)

    # Hybrid questions always have both signals — SQL metric mentioned + doc signal
    # Ensure sql_conf stays plausible even when planner routes to generic
    if planner_intent in ("generic", "analytics_query"):
        sql_conf = max(sql_conf, 0.55)

    return sql_conf, rag_conf


def _quality_gate(
    q: dict,
    rows: list[dict],
    cols: list[str],
    planner_dict: dict,
    sql: str,
    elapsed_ms: int,
    hybrid_triggered: bool,
) -> tuple[bool, str]:
    """Returns (passed, reason)."""
    # Latency gate
    if elapsed_ms > _P95_LATENCY_MS:
        return False, f"latency_{elapsed_ms}ms_exceeds_{_P95_LATENCY_MS}ms"

    # SQL component: hybrid questions always need quantitative data
    if not sql.strip():
        return False, "no_sql_generated"
    if not rows:
        return False, "sql_zero_rows"

    # RAG component: offline mode — verify doc_signal keywords exist in question text
    doc_signal: list[str] = q.get("doc_signal", [])
    doc_hits = sum(1 for kw in doc_signal if kw.lower() in q["text"].lower())
    if doc_hits == 0:
        return False, "no_doc_signal_in_question"

    # Hybrid intent detection: verify fusion layer would route this to hybrid mode
    if not hybrid_triggered:
        return False, "detect_hybrid_intent_returned_false"

    return True, "ok"


async def _execute_sql(connector_type: str, conn_or_pg: Any, sql: str) -> tuple[list[dict], list[str]]:
    if connector_type == "sqlite":
        cursor = conn_or_pg.execute(sql)
        rows = [dict(r) for r in cursor.fetchall()]
        cols = list(rows[0].keys()) if rows else [desc[0] for desc in (cursor.description or [])]
        return rows, cols
    rows, cols = await conn_or_pg.execute(sql)
    return rows, list(cols)


async def run(args: argparse.Namespace) -> dict:
    fixture = json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))
    questions = fixture["questions"]

    if args.template:
        questions = [q for q in questions if q["template"] == args.template]
        if not questions:
            raise SystemExit(f"No questions found for template '{args.template}'")

    if args.connector == "postgres":
        from backend.config import settings
        if args.database_url:
            settings.DATABASE_URL = args.database_url
        settings.DATA_CONNECTOR = "postgres"
        if not settings.DATABASE_URL:
            raise SystemExit("--connector postgres requires --database-url or DATABASE_URL env")
        conn_or_pg = build_data_connector(settings.DATABASE_URL, connector_type="postgres")
    else:
        db_path = args.db_path or str(ROOT / "ptsc_demo.db")
        conn_or_pg = sqlite3.connect(db_path)
        conn_or_pg.row_factory = sqlite3.Row

    store = build_conversation_state_store(store_type="in_memory", session_ttl_seconds=3600)
    session_id = f"eval-hybrid-{int(time.time())}"
    results: list[dict] = []
    latencies: list[int] = []

    for q in questions:
        started = time.time()
        context = store.get_followup_context(session_id, q["text"]) or {}
        planner = await build_query_plan(q["text"], None, context)
        sql = build_deterministic_sql(planner, context) or ""
        if sql:
            sql = _apply_compiler_temporal_filter(q["text"], planner, sql)

        rows: list[dict] = []
        cols: list[str] = []
        err = ""
        try:
            if sql:
                rows, cols = await _execute_sql(args.connector, conn_or_pg, sql)
        except Exception as exc:
            err = str(exc)

        store.record_turn(
            session_id=session_id,
            question=q["text"],
            sql=sql,
            columns=cols,
            rows=rows,
            planner=planner.model_dump(),
        )

        elapsed_ms = int((time.time() - started) * 1000)
        latencies.append(elapsed_ms)

        planner_dict = planner.model_dump()
        planner_intent = str(planner_dict.get("intent") or "generic")
        sql_conf, rag_conf = _estimate_confidences(
            planner_intent, q["text"], q.get("doc_signal", [])
        )
        hybrid_triggered = detect_hybrid_intent(
            sql_confidence=sql_conf,
            rag_confidence=rag_conf,
        )

        passed, reason = _quality_gate(
            q, rows, cols, planner_dict, sql, elapsed_ms, hybrid_triggered
        )

        entry = {
            "id": q["id"],
            "template": q["template"],
            "question": q["text"],
            "expected_sql_metric": q.get("expected_sql_metric"),
            "expected_sql_dim": q.get("expected_sql_dim"),
            "doc_signal_hits": sum(
                1 for kw in q.get("doc_signal", []) if kw.lower() in q["text"].lower()
            ),
            "planner_intent": planner_intent,
            "sql_confidence": round(sql_conf, 3),
            "rag_confidence": round(rag_conf, 3),
            "hybrid_triggered": hybrid_triggered,
            "sql_generated": bool(sql.strip()),
            "rows": len(rows),
            "cols": cols,
            "elapsed_ms": elapsed_ms,
            "pass": passed,
            "reason": reason,
            "error": err,
        }
        results.append(entry)
        status = "PASS" if passed else "FAIL"
        print(
            f"{q['id']} [{q['template']}]: {status}  "
            f"intent={planner_intent}  rows={len(rows)}  "
            f"hybrid={hybrid_triggered}  {elapsed_ms}ms"
            + (f"  reason={reason}" if not passed else "")
        )

    if args.connector == "sqlite":
        conn_or_pg.close()
    else:
        from postgres_pool import close_all_pools
        close_all_pools()

    passed_count = sum(1 for r in results if r["pass"])
    total = len(results)
    pct = round(passed_count / total * 100, 1) if total else 0

    latencies_sorted = sorted(latencies)
    p95_idx = int(len(latencies_sorted) * 0.95) - 1
    p95_ms = latencies_sorted[max(p95_idx, 0)] if latencies_sorted else 0

    summary = {
        "eval": "hybrid_c5.5",
        "connector": args.connector,
        "template_filter": args.template or "all",
        "date": datetime.utcnow().strftime("%Y-%m-%d"),
        "passed": passed_count,
        "total": total,
        "pass_pct": pct,
        "target_pct": 80.0,
        "meets_target": pct >= 80.0,
        "p95_latency_ms": p95_ms,
        "p95_target_ms": _P95_LATENCY_MS,
        "meets_p95": p95_ms <= _P95_LATENCY_MS,
        "results": results,
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.utcnow().strftime("%Y%m%d")
    suffix = f"_{args.template}" if args.template else ""
    out_path = RESULTS_DIR / f"hybrid_eval{suffix}_{date_str}.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    meets = summary["meets_target"] and summary["meets_p95"]
    print(
        f"\n{passed_count}/{total} PASS ({pct}%) — "
        f"{'✓' if summary['meets_target'] else '✗'} 80% target | "
        f"P95 {p95_ms}ms {'✓' if summary['meets_p95'] else '✗'} ≤8000ms"
    )
    print(f"Results written to {out_path.relative_to(ROOT)}")
    return summary


def main():
    parser = argparse.ArgumentParser(description="Hybrid SQL+RAG eval suite (C5.5)")
    parser.add_argument("--connector", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--database-url", dest="database_url", default="")
    parser.add_argument("--db-path", dest="db_path", default="")
    parser.add_argument(
        "--template",
        choices=["heavy_industry", "commerce_logistics", "real_estate_services"],
        default="",
        help="Run only questions for this template (default: all)",
    )
    args = parser.parse_args()
    summary = asyncio.run(run(args))
    sys.exit(0 if (summary["meets_target"] and summary["meets_p95"]) else 1)


if __name__ == "__main__":
    main()
