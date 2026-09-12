#!/usr/bin/env python3
"""Ask the PMO demo questions once so the demo itself runs off warm caches.

The answers are deterministic SQL; what this warms is the per-question analysis
(trends/causes/actions), which otherwise costs one LLM call and ~4s the first
time each question is asked. Also prints what every question came back with, so
a shape that lost its analysis or its chart is visible before the meeting.

    python scripts/warm_pmo_demo_cache.py            # local backend on :8010

Pilot headers come from frontend/.env (the local dev workspace).
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = [
    "Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ? Xếp từ nhiều đến ít.",
    "Nhiệm vụ trọng tâm và nhiệm vụ thường xuyên mỗi loại có bao nhiêu?",
    "Mỗi nhóm công việc có bao nhiêu nhiệm vụ?",
    "Có bao nhiêu nhiệm vụ đang quá hạn?",
    "Những nhiệm vụ nào quá hạn nhưng chưa giải trình lý do?",
    "Đơn vị nào có tỷ lệ quá hạn cao nhất?",
    "Tỷ lệ nhiệm vụ đã cập nhật kết quả trong kỳ là bao nhiêu?",
    "Những nhiệm vụ nào sắp đến hạn trong 30 ngày tới?",
    "Nhiệm vụ nào bị quá hạn lâu nhất, tính từ mốc hạn nào?",
    "Chi tiết công việc ban Thương mại",
    "Tổng hợp tình hình Ban Quản trị Nguồn nhân lực",
    "Nhiệm vụ nào có đề xuất, kiến nghị?",
]


def _pilot_headers() -> dict[str, str]:
    env = {}
    for line in (ROOT / "frontend" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return {
        "Content-Type": "application/json",
        "X-App-User": env.get("VITE_APP_USER", ""),
        "X-App-Org-Id": env.get("VITE_APP_ORG_ID", ""),
        "X-App-Role": env.get("VITE_APP_ROLE", ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8010/api")
    args = parser.parse_args()

    headers = _pilot_headers()
    thin = 0
    for index, question in enumerate(QUESTIONS, 1):
        payload = json.dumps({"question": question, "session_id": f"warm-{index}"}).encode()
        request = urllib.request.Request(f"{args.api}/query", data=payload, headers=headers)
        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                data = json.load(response)
        except Exception as error:  # noqa: BLE001 — a warm-up must not hide which question broke
            print(f"{index:2}. LỖI {question[:48]} — {error}")
            thin += 1
            continue
        insight = data.get("insight") or {}
        charts = data.get("charts") or []
        elapsed = int((time.time() - started) * 1000)
        print(
            f"{index:2}. xu hướng {len(insight.get('trends') or []):2} · "
            f"hành động {len(insight.get('actions') or []):2} · biểu đồ {len(charts):2} · "
            f"{elapsed:5}ms | {question[:46]}"
        )
        if not insight.get("trends") and not charts:
            thin += 1
    print(f"\n{len(QUESTIONS) - thin}/{len(QUESTIONS)} câu có phân tích hoặc biểu đồ.")
    return 1 if thin else 0


if __name__ == "__main__":
    raise SystemExit(main())
