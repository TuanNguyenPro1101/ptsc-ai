import asyncio
import argparse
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
from backend.planner import build_deterministic_sql, build_query_plan
from backend.sql_engine import _apply_compiler_temporal_filter

OUT_FILE = Path("docs/demo-9q-local-verify.json")
CHECKPOINT_FILE = Path("docs/demo-checkpoints.json")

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


def _normalize_checkpoint_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [_normalize_checkpoint_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _normalize_checkpoint_value(val) for key, val in value.items()}
    return value


def _build_first_row_key_values(cols: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {}
    first_row = rows[0]
    keys = cols[: min(len(cols), 4)]
    return {
        key: _normalize_checkpoint_value(first_row.get(key))
        for key in keys
    }


def _build_checkpoint_entry(item: dict[str, Any]) -> dict[str, Any]:
    row_count = int(item.get("rows", 0) or 0)
    tolerance = 0 if row_count <= 1 else max(1, int(round(row_count * 0.1)))
    return {
        "id": item["id"],
        "question": item["question"],
        "expected_columns": item.get("cols", []),
        "row_count": row_count,
        "row_count_range": [max(0, row_count - tolerance), row_count + tolerance],
        "first_row_key_values": item.get("first_row_key_values", {}),
    }


def _load_checkpoints() -> dict[int, dict[str, Any]]:
    if not CHECKPOINT_FILE.exists():
        return {}
    payload = json.loads(CHECKPOINT_FILE.read_text(encoding="utf-8"))
    questions = payload.get("questions", []) if isinstance(payload, dict) else []
    return {int(item["id"]): item for item in questions if "id" in item}


def _validate_checkpoint(item: dict[str, Any], checkpoint: dict[str, Any]) -> tuple[bool, str]:
    expected_columns = checkpoint.get("expected_columns", []) or []
    if list(item.get("cols", [])) != list(expected_columns):
        return False, f"checkpoint columns mismatch: expected {expected_columns}, got {item.get('cols', [])}"

    min_rows, max_rows = checkpoint.get("row_count_range", [0, 0])
    row_count = int(item.get("rows", 0) or 0)
    if row_count < int(min_rows) or row_count > int(max_rows):
        return False, f"checkpoint row_count out of range: expected {min_rows}-{max_rows}, got {row_count}"

    expected_first_row = checkpoint.get("first_row_key_values", {}) or {}
    actual_first_row = item.get("first_row_key_values", {}) or {}
    if expected_first_row != actual_first_row:
        return False, f"checkpoint first_row mismatch: expected {expected_first_row}, got {actual_first_row}"

    return True, ""


def _write_checkpoints(results: list[dict[str, Any]]) -> None:
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "questions": [_build_checkpoint_entry(item) for item in results],
    }
    CHECKPOINT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


async def run() -> dict:
    conn = sqlite3.connect("ptsc_demo.db")
    conn.row_factory = sqlite3.Row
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
                    cursor = conn.execute(sql)
                    rows = [dict(r) for r in cursor.fetchall()]
                    cols = list(rows[0].keys()) if rows else [desc[0] for desc in (cursor.description or [])]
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
                    "first_row_key_values": _build_first_row_key_values(cols, rows),
                    "gate_fail": gate_reason,
                    "error": err,
                }
            )

    conn.close()
    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "all_ok": all(r["ok"] for r in results),
        "passed": sum(1 for r in results if r["ok"]),
        "total": len(results),
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify the 9-question local demo flow and compare against frozen checkpoints.")
    parser.add_argument("--update-checkpoints", action="store_true", help="Regenerate docs/demo-checkpoints.json from the current demo DB.")
    args = parser.parse_args()

    report = asyncio.run(run())

    checkpoints = _load_checkpoints()
    if checkpoints and not args.update_checkpoints:
        for item in report["results"]:
            checkpoint = checkpoints.get(int(item["id"]))
            if not checkpoint or not item["ok"]:
                continue
            checkpoint_ok, checkpoint_reason = _validate_checkpoint(item, checkpoint)
            if not checkpoint_ok:
                item["ok"] = False
                item["gate_fail"] = checkpoint_reason

        report["all_ok"] = all(r["ok"] for r in report["results"])
        report["passed"] = sum(1 for r in report["results"] if r["ok"])

    if args.update_checkpoints or not checkpoints:
        _write_checkpoints(report["results"])

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in report["results"]:
        status = "PASS" if item["ok"] else "FAIL"
        gate = f" gate_fail={item['gate_fail']!r}" if item["gate_fail"] else ""
        err = f" error={item['error'][:120]!r}" if item["error"] else ""
        print(
            f"Q{item['id']:02d}: {status} screen={item['screen']} rows={item['rows']} "
            f"intent={item['intent']} mode={item['mode']} rationale={item['rationale']}{gate}{err}"
        )

    print()
    print(json.dumps({"all_ok": report["all_ok"], "passed": report["passed"], "total": report["total"]}, ensure_ascii=False))
