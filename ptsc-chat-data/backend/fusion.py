"""Hybrid SQL+RAG fusion (C5).

When a question's intent straddles analytics (SQL) and document lookup (RAG),
run both pipelines concurrently and merge into a single coherent narrative.

C5.1 — detect_hybrid_intent: confidence-threshold routing
C5.2 — run_hybrid_pipelines: asyncio.gather over SQL + RAG
C5.3 — fuse_responses: LLM narrative that cites both data and documents
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from llm import generate_text_sync
from pii import mask as _pii_mask


# ---------------------------------------------------------------------------
# C5.1 — Intent ambiguity detector
# ---------------------------------------------------------------------------

# When both sql_confidence and rag_confidence are high enough, the question
# likely needs both pipelines. Thresholds tuned against eval fixture.
_SQL_THRESHOLD = 0.45
_RAG_THRESHOLD = 0.30
_CONFIDENCE_GAP = 0.15  # if |sql - rag| < gap, treat as ambiguous regardless


def detect_hybrid_intent(
    sql_confidence: float,
    rag_confidence: float,
    primary_intent: str = "",
) -> bool:
    """Return True when the question warrants both SQL and RAG pipelines.

    Triggers hybrid mode when:
    - Both confidences are above their thresholds, OR
    - The gap between them is small (question could go either way), OR
    - The primary intent is explicitly "hybrid".
    """
    if str(primary_intent).strip().lower() == "hybrid":
        return True
    both_above = sql_confidence >= _SQL_THRESHOLD and rag_confidence >= _RAG_THRESHOLD
    # Small-gap check: only fires when at least one pipeline is plausible
    gap_small = (
        abs(sql_confidence - rag_confidence) < _CONFIDENCE_GAP
        and max(sql_confidence, rag_confidence) >= _RAG_THRESHOLD
    )
    return both_above or gap_small


# ---------------------------------------------------------------------------
# C5.2 — Parallel pipeline executor
# ---------------------------------------------------------------------------

@dataclass
class FusionResult:
    sql_answer: dict[str, Any] | None = None
    rag_answer: dict[str, Any] | None = None
    narrative: str = ""
    sql_error: str = ""
    rag_error: str = ""
    # True when at least one pipeline returned a result
    has_result: bool = False
    # True when the LLM fusion narrative was generated
    is_fused: bool = False


async def run_hybrid_pipelines(
    question: str,
    *,
    sql_runner,  # async callable (question) -> dict
    rag_runner,  # async callable (question) -> dict
    sql_timeout: float = 30.0,
    rag_timeout: float = 15.0,
) -> FusionResult:
    """Run SQL and RAG pipelines concurrently; return combined result.

    Each runner is an async callable that accepts the question string and
    returns a result dict. Timeouts are enforced independently — if one
    pipeline times out, the other's result is still returned with a
    degraded flag.

    Args:
        question: The user's question (Vietnamese or English).
        sql_runner: Async function `(question: str) -> dict`.
        rag_runner: Async function `(question: str) -> dict`.
        sql_timeout: Seconds before SQL pipeline is considered failed.
        rag_timeout: Seconds before RAG pipeline is considered failed.
    """
    result = FusionResult()

    async def _run_sql():
        try:
            return await asyncio.wait_for(sql_runner(question), timeout=sql_timeout)
        except asyncio.TimeoutError:
            return {"error": "sql_timeout"}
        except Exception as exc:
            return {"error": str(exc)}

    async def _run_rag():
        try:
            return await asyncio.wait_for(rag_runner(question), timeout=rag_timeout)
        except asyncio.TimeoutError:
            return {"error": "rag_timeout"}
        except Exception as exc:
            return {"error": str(exc)}

    sql_raw, rag_raw = await asyncio.gather(_run_sql(), _run_rag())

    if sql_raw.get("error"):
        result.sql_error = str(sql_raw["error"])
    else:
        result.sql_answer = sql_raw
        result.has_result = True

    if rag_raw.get("error"):
        result.rag_error = str(rag_raw["error"])
    else:
        result.rag_answer = rag_raw
        result.has_result = True

    return result


# ---------------------------------------------------------------------------
# C5.3 — Response fusion (LLM narrative)
# ---------------------------------------------------------------------------

_FUSION_PROMPT_TEMPLATE = """\
Bạn là trợ lý phân tích doanh nghiệp cho ORCA. Hãy trả lời câu hỏi dưới đây bằng cách \
kết hợp kết quả SQL (dữ liệu định lượng của workspace) và các đoạn tài liệu nội bộ.

Câu hỏi: {question}

Kết quả SQL:
{sql_summary}

Đoạn tài liệu liên quan:
{rag_passages}

Yêu cầu:
- Mở đầu bằng kết luận trực tiếp dựa trên dữ liệu SQL: đối tượng nào nổi bật, số liệu chính là gì.
- Sau đó dùng tài liệu để bổ sung bối cảnh, điều khoản, SOP, MOQ, lead time hoặc rủi ro vận hành; luôn gắn citation [1], [2] nếu có.
- Nếu cả hai nguồn đều có bằng chứng, câu trả lời phải có cả số liệu SQL và bằng chứng tài liệu. Không chỉ tóm tắt tài liệu.
- Nếu SQL không đủ dữ liệu hoặc tài liệu không liên quan, nói rõ phần thiếu và chỉ kết luận trong phạm vi nguồn còn lại.
- Không bịa số liệu, không suy diễn điều khoản ngoài các nguồn đã cung cấp.
- Được dùng bảng markdown ngắn khi so sánh nhiều đối tượng. Không chép raw data dài.
- Ưu tiên cấu trúc: Kết luận → Bằng chứng SQL → Bằng chứng tài liệu → Rủi ro/hành động.
"""


def fuse_responses(
    question: str,
    result: FusionResult,
    *,
    max_tokens: int = 900,
) -> FusionResult:
    """Generate a narrative answer from SQL + RAG results.

    Calls the LLM (OpenAI backend already in use) to produce a bilingual
    narrative that cites both data and documents.

    If either pipeline has no result, falls through to the available one.
    If OPENAI_API_KEY is not set or the call fails, returns result unchanged.
    """
    if not result.has_result:
        return result

    # Degrade gracefully: if only one pipeline succeeded, skip LLM fusion.
    if result.sql_answer is None or result.rag_answer is None:
        result.narrative = _format_single_pipeline(result)
        return result

    sql_summary = _summarise_sql(result.sql_answer)
    rag_passages = _summarise_rag(result.rag_answer)

    prompt = _FUSION_PROMPT_TEMPLATE.format(
        question=_pii_mask(question),  # NĐ13 / P3: mask PII before sending to OpenAI
        sql_summary=sql_summary,
        rag_passages=rag_passages,
    )

    try:
        from config import settings

        if not str(getattr(settings, "OPENAI_API_KEY", "") or "").strip().startswith("sk-"):
            return result

        narrative = generate_text_sync(
            kind="fusion",
            system_prompt="",
            user_prompt=prompt,
            temperature=0.2,
            force_model=settings.SAVING_MODEL,
            max_output_tokens=max_tokens,
        ).strip()
        if narrative:
            result.narrative = narrative
            result.is_fused = True
    except Exception:
        pass  # return result without narrative; callers handle degraded mode

    return result


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _summarise_sql(sql_answer: dict[str, Any]) -> str:
    """Compact text representation of SQL result rows."""
    rows = sql_answer.get("rows") or sql_answer.get("data") or []
    if not rows:
        return "(không có kết quả)"
    lines = []
    for i, row in enumerate(rows[:5], 1):
        if isinstance(row, dict):
            lines.append(f"{i}. " + ", ".join(f"{k}: {v}" for k, v in row.items()))
        else:
            lines.append(f"{i}. {row}")
    return "\n".join(lines)


def _summarise_rag(rag_answer: dict[str, Any]) -> str:
    """Compact text from RAG passages."""
    passages = rag_answer.get("passages") or rag_answer.get("chunks") or []
    if not passages:
        answer = str(rag_answer.get("answer") or "").strip()
        return answer or "(không có tài liệu liên quan)"
    lines = []
    for p in passages[:3]:
        if isinstance(p, dict):
            src = str(p.get("source") or p.get("doc_id") or "")
            text = str(p.get("text") or p.get("content") or "").strip()[:180]
            lines.append(f"[{src}] {text}" if src else text)
        else:
            lines.append(str(p)[:300])
    return "\n\n".join(lines)


def _format_single_pipeline(result: FusionResult) -> str:
    """Narrative when only one pipeline returned a result."""
    if result.sql_answer and not result.rag_answer:
        sql_text = _summarise_sql(result.sql_answer)
        if result.rag_error:
            return f"{sql_text}\n\n(Không tìm thấy tài liệu liên quan đủ mạnh.)"
        return sql_text
    if result.rag_answer and not result.sql_answer:
        rag_text = _summarise_rag(result.rag_answer)
        if result.sql_error:
            return f"{rag_text}\n\n(Dữ liệu bảng tính chưa đủ để phân tích định lượng cho câu hỏi này.)"
        return rag_text
    return ""
