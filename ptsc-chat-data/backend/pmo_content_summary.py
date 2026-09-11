"""PMO content summary — a citation-guarded, flag-off LLM digest of report text.

Every point must cite an existing subtask code and every digit in the point must
occur in the cited row text. Any failure leaves the deterministic answer intact.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from config import settings

logger = logging.getLogger(__name__)
PROMPT_VERSION = "pmo-content-summary-v1"
_MAX_ROWS = 40
_MAX_CHARS = 500
_SYSTEM = (
    "Bạn tóm tắt nội dung báo cáo giao ban của một tổng công ty. Chỉ dùng đúng văn bản được cung cấp, "
    "không suy diễn nguyên nhân, không thêm số liệu. Trả về DUY NHẤT JSON "
    '{"points": [{"text": str (≤ 30 từ), "codes": [subtask_code, ...]}]}, tối đa 5 ý, '
    "mỗi ý gom các hạng mục có cùng nội dung và trích mã hạng mục làm dẫn chứng."
)


async def _call_llm(*, system_prompt: str, user_prompt: str) -> str:
    from llm import generate_text_sync

    return await asyncio.to_thread(
        generate_text_sync,
        kind="insight",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=0.1,
        max_output_tokens=900,
    )


def _digits(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


async def summarize(rows: list[dict[str, Any]], text_columns: list[str]) -> list[str] | None:
    if not getattr(settings, "PMO_CONTENT_SUMMARY_ENABLED", False) or not rows or len(rows) > _MAX_ROWS:
        return None

    by_code: dict[str, str] = {}
    payload = []
    for row in rows:
        code = str(row.get("subtask_code") or "")
        texts = {
            column: str(row.get(column) or "")[:_MAX_CHARS]
            for column in text_columns
            if str(row.get(column) or "").strip()
        }
        if code and texts:
            by_code[code] = " ".join(texts.values())
            payload.append({"subtask_code": code, "lead_department": row.get("lead_department"), **texts})
    if not payload:
        return None

    try:
        raw = await asyncio.wait_for(
            _call_llm(system_prompt=_SYSTEM, user_prompt=json.dumps(payload, ensure_ascii=False)),
            timeout=8.0,
        )
        start, end = raw.find("{"), raw.rfind("}")
        points = json.loads(raw[start : end + 1]).get("points", [])
    except Exception:
        logger.warning("pmo_content_summary_failed; deterministic answer kept")
        return None

    out: list[str] = []
    for point in points[:5]:
        text = str((point or {}).get("text") or "").strip()
        declared_codes = list((point or {}).get("codes") or [])
        codes = [code for code in declared_codes if code in by_code]
        if not text or not codes or len(codes) != len(declared_codes):
            continue
        source = " ".join(by_code[code] for code in codes)
        if not _digits(text) <= _digits(source):
            continue
        out.append(f"{text} ({', '.join(codes)})")
    return out or None
