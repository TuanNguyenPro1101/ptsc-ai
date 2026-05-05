#!/usr/bin/env python
"""Minimal production smoke suite for PTSC Chat API."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass

import httpx


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str


def run_query(client: httpx.Client, base_url: str, question: str, session_id: str) -> dict:
    response = client.post(
        f"{base_url}/api/query",
        json={"question": question, "session_id": session_id},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()


def run_stream(client: httpx.Client, base_url: str, question: str, session_id: str) -> list[str]:
    events: list[str] = []
    with client.stream(
        "POST",
        f"{base_url}/api/query/stream",
        json={"question": question, "session_id": session_id},
        timeout=60,
    ) as response:
        response.raise_for_status()
        for raw_line in response.iter_lines():
            if not raw_line:
                continue
            line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
            if not line.startswith("data: "):
                continue
            payload = json.loads(line[len("data: ") :])
            event_name = str(payload.get("event", "")).strip()
            if event_name:
                events.append(event_name)
            if event_name == "done":
                break
    return events


def expected_stream_order(events: list[str]) -> bool:
    required = ["table", "insight", "charts", "done"]
    index = 0
    for event in events:
        if index < len(required) and event == required[index]:
            index += 1
    return index == len(required)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run PTSC production smoke checks")
    parser.add_argument("--base-url", default="http://127.0.0.1:8010", help="Backend base URL")
    parser.add_argument("--session-id", default="prod_smoke_session", help="Session ID used in requests")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    session_id = args.session_id

    query_cases = [
        "Top 5 khách hàng theo doanh thu",
        "Top 5 dự án theo lợi nhuận",
        "Doanh thu theo tháng của năm nay",
        "Hợp đồng nào đang billing chậm",
        "Top 5 nhà thầu theo giá trị PO",
        "Tài sản nào có downtime cao nhất",
        "Gói công việc nào có SPI thấp nhất",
    ]

    checks: list[CheckResult] = []

    with httpx.Client() as client:
        for idx, question in enumerate(query_cases, start=1):
            name = f"query_case_{idx}"
            try:
                payload = run_query(client, base_url, question, session_id)
                has_rows = bool(payload.get("rows"))
                has_sql = bool(str(payload.get("sql", "")).strip())
                checks.append(
                    CheckResult(
                        name=name,
                        passed=has_rows and has_sql,
                        detail="ok" if (has_rows and has_sql) else "missing rows/sql in response",
                    )
                )
            except Exception as exc:  # pragma: no cover
                checks.append(CheckResult(name=name, passed=False, detail=str(exc)))

        try:
            events = run_stream(
                client,
                base_url,
                "Top 5 khách hàng theo doanh thu",
                f"{session_id}_stream",
            )
            checks.append(
                CheckResult(
                    name="stream_event_order",
                    passed=expected_stream_order(events),
                    detail=f"events={events}",
                )
            )
        except Exception as exc:  # pragma: no cover
            checks.append(CheckResult(name="stream_event_order", passed=False, detail=str(exc)))

        try:
            run_query(client, base_url, "Top 5 dự án theo doanh thu", f"{session_id}_followup")
            followup_payload = run_query(
                client,
                base_url,
                "so sánh các dự án này theo lợi nhuận",
                f"{session_id}_followup",
            )
            debug = followup_payload.get("debug_metadata") or {}
            answer_scope = debug.get("answer_scope") or {}
            checks.append(
                CheckResult(
                    name="followup_scope_retention",
                    passed=int(answer_scope.get("source_values_count", 0) or 0) > 0,
                    detail=f"source_values_count={answer_scope.get('source_values_count', 0)}",
                )
            )
        except Exception as exc:  # pragma: no cover
            checks.append(CheckResult(name="followup_scope_retention", passed=False, detail=str(exc)))

    failed = [item for item in checks if not item.passed]

    print("Production smoke results:")
    for item in checks:
        status = "PASS" if item.passed else "FAIL"
        print(f"- {status} {item.name}: {item.detail}")

    print("\nManual checks required:")
    print("- Restart Redis, repeat a follow-up query in same session, and verify scope is retained.")
    print("- Run malformed-data scenario (null/missing columns) and confirm API responds safely.")
    print("- Verify frontend rendering on mobile width (<=390px) for table/chart/log tabs.")
    print("- Ensure HTTPS is terminated at reverse proxy/load balancer in production.")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
