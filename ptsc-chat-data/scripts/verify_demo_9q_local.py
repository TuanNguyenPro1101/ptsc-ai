"""Demo V4 9-question verification (E2 parametrized).

Usage:
    python scripts/verify_demo_9q_local.py                           # SQLite (default)
    python scripts/verify_demo_9q_local.py --connector sqlite        # explicit
    python scripts/verify_demo_9q_local.py --connector postgres \\
        --database-url postgresql://ptsc:ptsc@localhost:5432/ptsc_ai

The Postgres path requires `seed_postgres_fna.py` to have run first. Output
file is suffixed with the connector so CI can upload both as separate
artifacts.
"""

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from backend.conversation_store import build_conversation_state_store
from backend.data_connector import build_data_connector
from backend.planner import build_deterministic_sql, build_query_plan
from backend.sql_engine import _apply_compiler_temporal_filter
from postgres_pool import close_all_pools

SCREENS = [
    [
        "Top 5 dự án có lợi nhuận cao nhất quý 1 năm 2024, kèm biên lợi nhuận và so sánh với kế hoạch",
        "Các dự án này đang phục vụ khách hàng nào? Khách hàng nào đang chiếm tỷ trọng doanh thu lớn nhất?",
        "Trong số các khách hàng vừa nêu, ai đang có công nợ billing chậm hoặc chưa thanh toán trên 30%?",
    ],
    [
        "Dự án nào có chi phí tăng đột biến trên 20% so với tháng trước trong 6 tháng qua?",
        "Dự án nào đang trễ tiến độ trên 15% nhưng vẫn được billing bình thường — tức là đang billing không tương xứng với thực tế thi công?",
        "Tại sao doanh thu tháng 3 thấp hơn tháng 2 trong khi số lượng hợp đồng active không giảm?",
        "So sánh hiệu quả tài chính của 3 đơn vị Offshore, Onshore và Marine theo biên lợi nhuận và tốc độ thu hồi công nợ trong 2024",
    ],
    [
        "Tạo báo cáo tóm tắt tình hình tài chính tháng này để tôi gửi lên ban giám đốc — bao gồm doanh thu, chi phí, lợi nhuận, top 3 dự án nổi bật và 3 rủi ro cần chú ý",
        "Nếu hôm nay là ngày họp giao ban cuối tháng, câu hỏi nào ban giám đốc thường hỏi ban tài chính nhất — và câu trả lời hiện tại là gì?",
    ],
]


def _quality_gate(q_num: int, rows: list, cols: list[str], planner: dict, sql: str) -> tuple[bool, str]:
    if q_num == 1:
        needed = {"profit", "margin", "progress_gap"}
        if not needed.issubset(set(cols)):
            return False, f"missing q1 columns {sorted(needed - set(cols))}"
    elif q_num == 2:
        if "revenue_share_pct" not in cols:
            return False, f"missing revenue_share_pct in cols {cols}"
    elif q_num == 3:
        needed = {"customer_name", "billing_gap", "unpaid_pct"}
        if not needed.issubset(set(cols)):
            return False, f"missing q3 columns {sorted(needed - set(cols))}"
    elif q_num == 4:
        needed = {"project_name", "period", "cost", "cost_prev_month", "cost_change_pct"}
        if not needed.issubset(set(cols)):
            return False, f"missing q4 columns {sorted(needed - set(cols))}"
        if "latest_month" not in sql.lower():
            return False, "sql does not use rolling latest_month window"
    elif q_num == 5:
        needed = {"project_name", "progress_gap", "billing_progress", "billing_gap"}
        if not needed.issubset(set(cols)):
            return False, f"missing q5 columns {sorted(needed - set(cols))}"
        for row in rows:
            if float(row.get("progress_gap") or 0.0) < 0.15:
                return False, "found row with progress_gap < 0.15"
            if float(row.get("billing_progress") or 0.0) < 0.70:
                return False, "found row with billing_progress < 0.70"
    elif q_num == 6:
        needed = {"revenue_feb", "revenue_mar", "revenue_drop", "active_contracts_feb", "active_contracts_mar"}
        if not needed.issubset(set(cols)):
            return False, f"missing q6 columns {sorted(needed - set(cols))}"
    elif q_num == 7:
        if planner.get("intent") != "business_unit":
            return False, f"intent={planner.get('intent')!r} (expected business_unit)"
        if len(rows) != 3:
            return False, f"rows={len(rows)} (expected 3)"
    elif q_num == 8:
        needed = {"section", "item_name", "metric_value"}
        if not needed.issubset(set(cols)):
            return False, f"missing q8 columns {sorted(needed - set(cols))}"
        sections = [str(r.get("section", "")).strip().lower() for r in rows]
        if sections.count("summary") != 1 or sections.count("top_project") != 3 or sections.count("risk") != 3:
            return False, f"section distribution invalid: {sections}"
    elif q_num == 9:
        needed = {"priority", "board_question", "current_answer"}
        if not needed.issubset(set(cols)):
            return False, f"missing q9 columns {sorted(needed - set(cols))}"
        if len(rows) != 5:
            return False, f"rows={len(rows)} (expected 5)"
    return True, ""


async def _execute(connector_type: str, conn_or_pg: Any, sql: str) -> tuple[list[dict], list[str]]:
    """Execute SQL on the chosen backend, returning rows + column names."""
    if connector_type == "sqlite":
        cursor = conn_or_pg.execute(sql)
        rows = [dict(r) for r in cursor.fetchall()]
        cols = list(rows[0].keys()) if rows else [desc[0] for desc in (cursor.description or [])]
        return rows, cols
    # Postgres path: reuse the application's DataConnector (auto-adapts SQLite
    # dialect strftime/IFNULL into Postgres-compatible expressions).
    rows, cols = await conn_or_pg.execute(sql)
    return rows, list(cols)


async def run(args: argparse.Namespace) -> dict:
    if args.connector == "postgres":
        from backend.config import settings
        if args.database_url:
            settings.DATABASE_URL = args.database_url
        settings.DATA_CONNECTOR = "postgres"
        if not settings.DATABASE_URL:
            raise SystemExit("--connector postgres requires --database-url or DATABASE_URL env")
        conn_or_pg = build_data_connector(settings.DATABASE_URL, connector_type="postgres")
    else:
        # NOTE: backend modules import `from config import settings` (bare),
        # which is a DIFFERENT instance from `backend.config.settings`. The
        # dialect layer (sql_dialect.py) reads the bare one, so force the
        # dialect to sqlite there — otherwise a global DATA_CONNECTOR=postgres
        # (.env) makes it emit Postgres syntax (::date / to_char) on SQLite.
        import config as _runtime_config
        _runtime_config.settings.DATA_CONNECTOR = "sqlite"
        conn_or_pg = sqlite3.connect(args.db_path or "ptsc_demo.db")
        conn_or_pg.row_factory = sqlite3.Row

    store = build_conversation_state_store(store_type="in_memory", session_ttl_seconds=3600)
    results: list[dict] = []

    qid = 0
    for screen_idx, screen_questions in enumerate(SCREENS, 1):
        session_id = f"local-verify-{int(time.time())}-screen-{screen_idx}"
        store.clear_session(session_id)
        for question in screen_questions:
            qid += 1
            started = time.time()
            context = store.get_followup_context(session_id, question) or {}
            planner = await build_query_plan(question, None, context)
            sql = build_deterministic_sql(planner, context) or ""
            if sql:
                sql = _apply_compiler_temporal_filter(question, planner, sql)
            rows: list[dict] = []
            cols: list[str] = []
            err = ""
            try:
                if sql:
                    rows, cols = await _execute(args.connector, conn_or_pg, sql)
            except Exception as exc:
                err = str(exc)

            store.record_turn(
                session_id=session_id,
                question=question,
                sql=sql,
                columns=cols,
                rows=rows,
                planner=planner.model_dump(),
            )

            ok = bool(sql.strip()) and not err
            gate_reason = ""
            if ok:
                ok, gate_reason = _quality_gate(qid, rows, cols, planner.model_dump(), sql)

            results.append(
                {
                    "id": qid,
                    "screen": screen_idx,
                    "session_id": session_id,
                    "question": question,
                    "ok": ok,
                    "latency_ms": int((time.time() - started) * 1000),
                    "rows": len(rows),
                    "cols": cols,
                    "intent": planner.intent,
                    "mode": planner.query_mode,
                    "strategy": planner.strategy,
                    "rationale": planner.rationale,
                    "gate_fail": gate_reason,
                    "error": err,
                }
            )

    if args.connector == "sqlite":
        conn_or_pg.close()
    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "connector": args.connector,
        "all_ok": all(r["ok"] for r in results),
        "passed": sum(1 for r in results if r["ok"]),
        "total": len(results),
        "results": results,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify Demo V4 9-question script against SQLite or Postgres.")
    parser.add_argument("--connector", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--db-path", default="ptsc_demo.db", help="SQLite DB path (ignored for --connector=postgres).")
    parser.add_argument("--database-url", default="", help="Postgres URL (overrides DATABASE_URL env). Required for --connector=postgres.")
    parser.add_argument(
        "--out",
        default=None,
        help="JSON report path. Defaults to docs/demo-9q-local-verify-<connector>.json (sqlite path also writes the legacy unsuffixed file).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    report = asyncio.run(run(args))

    out_path = Path(args.out) if args.out else Path(f"docs/demo-9q-local-verify-{args.connector}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.connector == "sqlite" and not args.out:
        # Preserve legacy filename so existing CI / docs references keep working.
        legacy = Path("docs/demo-9q-local-verify.json")
        legacy.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in report["results"]:
        status = "PASS" if item["ok"] else "FAIL"
        gate = f" gate_fail={item['gate_fail']!r}" if item["gate_fail"] else ""
        err = f" error={item['error'][:120]!r}" if item["error"] else ""
        print(
            f"Q{item['id']:02d}: {status} screen={item['screen']} rows={item['rows']} "
            f"intent={item['intent']} mode={item['mode']} rationale={item['rationale']}{gate}{err}"
        )

    print()
    print(json.dumps(
        {"connector": args.connector, "all_ok": report["all_ok"], "passed": report["passed"], "total": report["total"]},
        ensure_ascii=False,
    ))
    close_all_pools()
    raise SystemExit(0 if report["all_ok"] else 1)
