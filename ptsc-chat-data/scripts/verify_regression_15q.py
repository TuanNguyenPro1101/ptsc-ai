"""Regression 15-question quality gate for planner/sql/postprocess reliability.

Usage:
    python scripts/verify_regression_15q.py
    python scripts/verify_regression_15q.py --base-url http://127.0.0.1:8010 --out docs/demo-results/regression-15q.json
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

DEFAULT_BASE_URL = "http://127.0.0.1:8010"
DEFAULT_OUT = "docs/demo-results/regression-15q.json"

QUESTIONS = [
    "Top 5 dự án có lợi nhuận cao nhất quý 1 năm 2024, kèm biên lợi nhuận và so sánh với kế hoạch",
    "Các dự án này đang phục vụ khách hàng nào? Khách hàng nào đang chiếm tỷ trọng doanh thu lớn nhất?",
    "Trong số các khách hàng vừa nêu, ai đang có công nợ billing chậm hoặc chưa thanh toán trên 30%?",
    "Dự án nào có chi phí tăng đột biến trên 20% so với tháng trước trong 6 tháng qua?",
    "Dự án nào đang trễ tiến độ trên 15% nhưng vẫn được billing bình thường?",
    "Tại sao doanh thu tháng 3 thấp hơn tháng 2 trong khi số lượng hợp đồng active không giảm?",
    "So sánh hiệu quả tài chính của Offshore, Onshore và Marine theo biên lợi nhuận và tốc độ thu hồi công nợ trong 2024",
    "Tạo báo cáo tóm tắt tình hình tài chính tháng này gồm doanh thu, chi phí, lợi nhuận, top 3 dự án nổi bật và 3 rủi ro",
    "Nếu hôm nay là họp giao ban cuối tháng, ban giám đốc thường hỏi tài chính gì nhất và câu trả lời hiện tại là gì?",
    "Hợp đồng nào có tiến độ billing chậm nhất hiện tại?",
    "Khách hàng nào có tỷ lệ công nợ quá hạn cao nhất?",
    "Top hợp đồng có billing gap lớn nhất quý gần nhất",
    "Xu hướng doanh thu theo tháng 6 tháng gần nhất",
    "Dự án nào có risk score cao nhất và nguyên nhân chính?",
    "So sánh billed value và contract value theo từng đơn vị kinh doanh",
]

FOLLOWUP_PATTERNS = [
    re.compile(pattern, flags=re.IGNORECASE)
    for pattern in (
        r"\bcác .*này\b",
        r"\bnhững .*này\b",
        r"\bvừa nêu\b",
        r"\btrong số .*vừa nêu\b",
        r"\bở trên\b",
        r"\bnhóm này\b",
        r"\bcác khách hàng này\b",
        r"\bcác dự án này\b",
        r"\bcác hợp đồng này\b",
    )
]


def _collect_insight_text(payload: dict[str, Any]) -> str:
    insight = payload.get("insight") or {}
    chunks: list[str] = []
    for key in ("summary",):
        value = insight.get(key)
        if isinstance(value, str) and value.strip():
            chunks.append(value.strip())
    for key in ("trends", "anomalies", "causes"):
        for item in insight.get(key) or []:
            if isinstance(item, str) and item.strip():
                chunks.append(item.strip())
    for action in insight.get("actions") or []:
        if isinstance(action, dict):
            title = action.get("title")
            if isinstance(title, str) and title.strip():
                chunks.append(title.strip())
    return " ".join(chunks)


def _is_followup_question(question: str) -> bool:
    normalized = question.strip().lower()
    return any(pattern.search(normalized) for pattern in FOLLOWUP_PATTERNS)


def _metric_unit_kind(key: Any) -> str | None:
    metric = str(key).lower()
    if any(token in metric for token in ("pct", "percent", "ratio", "rate", "progress", "score")):
        return "ratio"
    if any(token in metric for token in ("value", "revenue", "cost", "profit", "billing", "amount")):
        return "currency"
    return None


def _quality_gate(item: dict[str, Any]) -> tuple[bool, list[str]]:
    issues: list[str] = []
    payload = item.get("response") or {}
    insight_text = _collect_insight_text(payload)
    lower_text = insight_text.lower()

    if lower_text in {"đang phân tích dữ liệu...", "dang phan tich du lieu..."}:
        issues.append("placeholder_insight")

    # More intelligent malformed percent detection:
    # - Allow Vietnamese number format like "68,81%" (digit,digit%)
    # - Allow sentence-ending "%. " (percent followed by period)
    # - Only flag obviously malformed patterns like "% digit" (space-separated)
    
    # Flag if: "% " followed by digits (indicates concatenation artifact like "50% 0")
    # But NOT "NUM,NUM%" (Vietnamese format) or "NUM%. " (sentence boundary)
    if re.search(r"%\s+\d+(?![a-zA-Z])", insight_text):
        # Double-check it's not a valid pattern like "50% of"
        if not re.search(r"\d%\s+(?:of|từ|là|này|đó)", insight_text, re.IGNORECASE):
            issues.append("malformed_percent_text")

    charts = payload.get("charts") or []
    for chart in charts:
        if not isinstance(chart, dict):
            continue
        if chart.get("type") in {"bar", "line", "area"}:
            y_keys = chart.get("y_keys") or []
            unit_kinds = {_metric_unit_kind(key) for key in y_keys}
            has_ratio = "ratio" in unit_kinds
            has_currency = "currency" in unit_kinds
            if has_ratio and has_currency:
                issues.append("mixed_unit_single_axis")
                break

    if item.get("status_code") != 200:
        issues.append("http_error")

    if not (payload.get("rows") or []):
        issues.append("empty_rows")

    return (len(issues) == 0), issues


def run(base_url: str, out_path: Path, min_pass: int, max_critical_failures: int) -> int:
    results: list[dict[str, Any]] = []
    session_id = ""

    for idx, question in enumerate(QUESTIONS, start=1):
        started = time.time()
        if idx == 1 or not _is_followup_question(question):
            session_id = f"regression-15q-{idx}-{int(time.time() * 1000)}"
        record: dict[str, Any] = {"id": idx, "question": question}
        try:
            payload: dict[str, Any] = {}
            status_code = 0
            for attempt in range(4):
                req = urllib_request.Request(
                    f"{base_url}/api/query",
                    data=json.dumps({"question": question, "session_id": session_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib_request.urlopen(req, timeout=90) as response:
                        raw_body = response.read().decode("utf-8", errors="replace")
                        status_code = response.getcode()
                        content_type = response.headers.get("Content-Type", "")
                        payload = json.loads(raw_body) if "application/json" in content_type else {}
                        break
                except urllib_error.HTTPError as exc:
                    status_code = int(exc.code)
                    raw_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
                    payload = json.loads(raw_body) if raw_body else {}
                    if status_code == 429 and attempt < 3:
                        time.sleep(5 * (attempt + 1))
                        continue
                    raise
            record["status_code"] = status_code
            record["response"] = payload
            record["latency_ms"] = int((time.time() - started) * 1000)
            ok, issues = _quality_gate(record)
            record["ok"] = ok
            record["issues"] = issues
        except urllib_error.HTTPError as exc:
            raw_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            payload: dict[str, Any] = {}
            try:
                payload = json.loads(raw_body) if raw_body else {}
            except Exception:
                payload = {}
            record["status_code"] = int(exc.code)
            record["response"] = payload
            record["latency_ms"] = int((time.time() - started) * 1000)
            record["ok"] = False
            record["issues"] = ["http_error"]
        except Exception as exc:  # pragma: no cover - defensive network branch
            record["status_code"] = 0
            record["response"] = {}
            record["latency_ms"] = int((time.time() - started) * 1000)
            record["ok"] = False
            record["issues"] = [f"exception:{exc}"]
        results.append(record)

    passed = sum(1 for item in results if item.get("ok"))
    critical_failures = [
        item for item in results
        if any(issue in {"placeholder_insight", "http_error"} for issue in item.get("issues", []))
    ]
    gate_passed = passed >= min_pass and len(critical_failures) <= max_critical_failures

    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base_url": base_url,
        "passed": passed,
        "total": len(results),
        "all_ok": all(item.get("ok") for item in results),
        "quality_gate": {
            "min_pass": min_pass,
            "max_critical_failures": max_critical_failures,
            "critical_failures": len(critical_failures),
            "gate_passed": gate_passed,
        },
        "results": [
            {
                "id": item["id"],
                "question": item["question"],
                "status_code": item.get("status_code"),
                "ok": item.get("ok"),
                "latency_ms": item.get("latency_ms"),
                "issues": item.get("issues", []),
            }
            for item in results
        ],
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for item in report["results"]:
        status = "PASS" if item["ok"] else "FAIL"
        issues = f" issues={item['issues']}" if item["issues"] else ""
        print(f"Q{item['id']:02d}: {status} code={item['status_code']} latency={item['latency_ms']}ms{issues}")

    print()
    print(
        json.dumps(
            {
                "all_ok": report["all_ok"],
                "passed": report["passed"],
                "total": report["total"],
                "gate_passed": gate_passed,
                "critical_failures": len(critical_failures),
            },
            ensure_ascii=False,
        )
    )
    return 0 if gate_passed else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 15-question regression gate against /api/query")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--min-pass", type=int, default=12)
    parser.add_argument("--max-critical-failures", type=int, default=0)
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    raise SystemExit(run(args.base_url, Path(args.out), args.min_pass, args.max_critical_failures))
