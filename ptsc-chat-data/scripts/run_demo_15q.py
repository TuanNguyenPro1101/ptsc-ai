import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = os.getenv("DEMO_API_URL", "http://127.0.0.1:8010/api/query")
SESSION_ID = os.getenv("DEMO_SESSION_ID", f"demo-9q-{time.strftime('%Y%m%d-%H%M%S')}")
OUT_FILE = Path("docs/demo-9q-results.json")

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

_TIME_COL = re.compile(r"period|date|month", re.IGNORECASE)
_PCT_IN_TEXT = re.compile(r"\d+%")


def _quality_gate(q_num: int, rows: list, cols: list, planner: dict, narrative: str, sql: str) -> tuple[bool, str]:
    if q_num == 2:
        if "revenue_share_pct" not in cols:
            return False, f"missing revenue_share_pct in cols {cols}"
        if not _PCT_IN_TEXT.search(narrative):
            return False, "narrative lacks percentage pattern"
    elif q_num == 4:
        periods = sorted({str(r.get("period")) for r in rows if r.get("period")})
        if len(periods) < 3:
            return False, f"only {len(periods)} distinct periods"
        if "latest_month" not in sql.lower():
            return False, "sql does not use rolling latest_month window"
    elif q_num == 5:
        if "progress_gap" not in cols or "billing_progress" not in cols:
            return False, f"missing progress_gap/billing_progress in {cols}"
        for row in rows:
            if float(row.get("progress_gap") or 0.0) < 0.15:
                return False, "found row with progress_gap < 0.15"
            if float(row.get("billing_progress") or 0.0) < 0.70:
                return False, "found row with billing_progress < 0.70"
    elif q_num == 6:
        needed = {"revenue_feb", "revenue_mar", "revenue_drop", "active_contracts_feb", "active_contracts_mar"}
        if not needed.issubset(set(cols)):
            return False, f"missing q6 columns {sorted(needed - set(cols))}"
        first = rows[0] if rows else {}
        if float(first.get("revenue_mar") or 0.0) >= float(first.get("revenue_feb") or 0.0):
            return False, "expected revenue_mar < revenue_feb"
        if float(first.get("active_contracts_mar") or 0.0) < float(first.get("active_contracts_feb") or 0.0):
            return False, "expected active_contracts_mar >= active_contracts_feb"
    elif q_num == 7:
        intent = planner.get("intent", "")
        if intent != "business_unit":
            return False, f"intent={intent!r} (expected 'business_unit')"
        if len(rows) != 3:
            return False, f"rows={len(rows)} (expected 3)"
    elif q_num == 8:
        if not any(_TIME_COL.search(c) for c in cols):
            return False, f"no period/date/month column in {cols}"
        sections = [str(r.get("section", "")).strip().lower() for r in rows]
        if sections.count("summary") != 1:
            return False, "expected exactly 1 summary section"
        if sections.count("top_project") != 3:
            return False, "expected exactly 3 top_project rows"
        if sections.count("risk") != 3:
            return False, "expected exactly 3 risk rows"
    elif q_num == 9:
        if len(rows) != 5:
            return False, f"rows={len(rows)} (expected 5)"
        needed = {"priority", "board_question", "current_answer"}
        if not needed.issubset(set(cols)):
            return False, f"missing columns {sorted(needed - set(cols))}"
    return True, ""


GATED_QUESTIONS = {2, 4, 5, 6, 7, 8, 9}


def _extract_narrative(insight) -> str:
    if isinstance(insight, dict):
        for key in ("narrative", "text", "summary", "content"):
            val = insight.get(key)
            if isinstance(val, str) and val:
                return val
        return json.dumps(insight, ensure_ascii=False)
    return str(insight or "")


def run() -> dict:
    results = []
    idx = 0
    for screen_idx, screen_questions in enumerate(SCREENS, 1):
        screen_session_id = f"{SESSION_ID}-screen-{screen_idx}"
        for question in screen_questions:
            idx += 1
            payload = json.dumps({"question": question, "session_id": screen_session_id}, ensure_ascii=False).encode("utf-8")
            request = urllib.request.Request(
                BASE_URL,
                data=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            started = time.time()
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    body = json.loads(response.read().decode("utf-8"))
                sql = str(body.get("sql", "") or "")
                rows = body.get("rows", []) or []
                planner = body.get("planner", {}) or {}
                insight = body.get("insight", {}) or {}
                actions = insight.get("actions", []) if isinstance(insight, dict) else []
                narrative = _extract_narrative(insight)
                cols = list(rows[0].keys()) if rows else []

                base_ok = bool(sql.strip()) and isinstance(rows, list) and "insight" in body
                gate_ok, gate_reason = True, ""
                if idx in GATED_QUESTIONS:
                    gate_ok, gate_reason = _quality_gate(idx, rows, cols, planner, narrative, sql)
                ok = base_ok and gate_ok

                results.append(
                    {
                        "id": idx,
                        "screen": screen_idx,
                        "session_id": screen_session_id,
                        "question": question,
                        "ok": ok,
                        "http_status": 200,
                        "latency_ms": int((time.time() - started) * 1000),
                        "rows": len(rows),
                        "cols": cols,
                        "intent": planner.get("intent", ""),
                        "mode": body.get("query_mode", ""),
                        "strategy": planner.get("strategy", ""),
                        "actions": len(actions) if isinstance(actions, list) else 0,
                        "gate_fail": gate_reason,
                        "error": "",
                    }
                )
            except urllib.error.HTTPError as exc:
                err = exc.read().decode("utf-8", errors="ignore")
                results.append(
                    {
                        "id": idx,
                        "screen": screen_idx,
                        "session_id": screen_session_id,
                        "question": question,
                        "ok": False,
                        "http_status": exc.code,
                        "latency_ms": int((time.time() - started) * 1000),
                        "rows": 0,
                        "cols": [],
                        "intent": "",
                        "mode": "",
                        "strategy": "",
                        "actions": 0,
                        "gate_fail": "",
                        "error": err[:800],
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "id": idx,
                        "screen": screen_idx,
                        "session_id": screen_session_id,
                        "question": question,
                        "ok": False,
                        "http_status": 0,
                        "latency_ms": int((time.time() - started) * 1000),
                        "rows": 0,
                        "cols": [],
                        "intent": "",
                        "mode": "",
                        "strategy": "",
                        "actions": 0,
                        "gate_fail": "",
                        "error": str(exc),
                    }
                )

    return {
        "session_id": SESSION_ID,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "all_ok": all(item["ok"] for item in results),
        "passed": sum(1 for item in results if item["ok"]),
        "total": len(results),
        "results": results,
    }


if __name__ == "__main__":
    report = run()
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in report["results"]:
        status = "PASS" if item["ok"] else "FAIL"
        gate = f"  gate_fail={item['gate_fail']!r}" if item["gate_fail"] else ""
        err = f"  error={item['error'][:120]!r}" if item["error"] else ""
        print(f"Q{item['id']:02d}: {status}  rows={item['rows']}  intent={item['intent']}  mode={item['mode']}{gate}{err}")

    print()
    print(json.dumps({"all_ok": report["all_ok"], "passed": report["passed"], "total": report["total"]}, ensure_ascii=False))
