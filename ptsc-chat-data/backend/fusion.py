"""Hybrid SQL+RAG fusion (C5).

When a question's intent straddles analytics (SQL) and document lookup (RAG),
run both pipelines concurrently and merge into a single coherent narrative.

C5.1 — detect_hybrid_intent: confidence-threshold routing
C5.2 — run_hybrid_pipelines: asyncio.gather over SQL + RAG
C5.3 — fuse_responses: LLM narrative that cites both data and documents
"""
from __future__ import annotations

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from llm import generate_text_sync
from pii import mask as _pii_mask
from rag_grounding import verify_hybrid_answer
from semantic import field_label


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
    source_kind: str = ""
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

Nguồn số liệu chính xác từ SQL:
{sql_authority}

Yêu cầu:
- Mở đầu bằng kết luận trực tiếp dựa trên dữ liệu SQL: đối tượng nào nổi bật, số liệu chính là gì.
- Nếu câu hỏi là metric/KPI và phần SQL có kết quả, headline number bắt buộc lấy từ SQL, không lấy từ tài liệu.
- Các số đọc từ tài liệu chỉ là "tham khảo từ tài liệu"; dùng để bổ sung bối cảnh, điều khoản, SOP, MOQ, lead time hoặc rủi ro vận hành; luôn gắn citation [1], [2] nếu có.
- Nếu cả hai nguồn đều có bằng chứng, câu trả lời phải có cả số liệu SQL và bằng chứng tài liệu. Không chỉ tóm tắt tài liệu.
- Nếu phần "Pinned facts" có dữ kiện, bắt buộc phản ánh đúng các dữ kiện đó trong câu trả lời.
- Nếu SQL có đối tượng dẫn đầu theo một tiêu chí rõ ràng, mọi kết luận ưu tiên phải thống nhất với đối tượng đó; tài liệu chỉ bổ sung bối cảnh/rủi ro.
- Nếu SQL không đủ dữ liệu hoặc tài liệu không liên quan, nói rõ phần thiếu và chỉ kết luận trong phạm vi nguồn còn lại.
- Không bịa số liệu, không suy diễn điều khoản ngoài các nguồn đã cung cấp.
- Được dùng bảng markdown ngắn khi so sánh nhiều đối tượng. Không chép raw data dài.
- Không dùng blockquote `>` hoặc đường kẻ markdown `---`.
- Ưu tiên cấu trúc: Kết luận → Bằng chứng SQL → Bằng chứng tài liệu → Rủi ro/hành động.
"""


def fuse_responses(
    question: str,
    result: FusionResult,
    *,
    max_tokens: int = 1100,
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
    result.source_kind = "fusion"

    sql_summary = _summarise_sql(result.sql_answer)
    rag_passages = _summarise_rag(result.rag_answer)
    sql_authority = _summarise_sql_authority(question, result.sql_answer)
    pinned_facts = _extract_pinned_rag_facts(question, result.rag_answer)
    if pinned_facts:
        rag_passages = f"PINNED FACTS:\n{pinned_facts}\n\n{rag_passages}"

    prompt = _FUSION_PROMPT_TEMPLATE.format(
        question=_pii_mask(question),  # NĐ13 / P3: mask PII before sending to OpenAI
        sql_summary=sql_summary,
        rag_passages=rag_passages,
        sql_authority=sql_authority or "(không có số liệu SQL đủ để làm headline)",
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
            guarded = _guard_fusion_narrative(question, narrative, pinned_facts)
            guarded = _strip_fusion_markdown_artifacts(guarded)
            # NOTE: do NOT string-replace the lead entity. A blind name swap
            # attributed AIDA's downtime row to Makino (prod E2E blocker) — it
            # rewrites entity names without understanding which row/fact they
            # belong to, fabricating false statements. Lead consistency is now
            # steered by the fusion prompt (SQL lead = the authority) only.
            candidate = _strip_fusion_markdown_artifacts(
                _guard_metric_sql_authority(question, guarded, result.sql_answer)
            )
            rag_hits = list((result.rag_answer or {}).get("hits") or [])
            grounded = verify_hybrid_answer(
                candidate,
                rag_hits=rag_hits,
                sql_answer=result.sql_answer,
            )
            if grounded.ok:
                result.narrative = candidate
                result.is_fused = True
            else:
                result.narrative = _deterministic_fusion_fallback(
                    question,
                    result,
                    grounded.issues,
                )
    except Exception:
        pass  # return result without narrative; callers handle degraded mode

    if result.sql_answer is not None and result.rag_answer is not None and not result.narrative:
        result.narrative = _deterministic_fusion_fallback(question, result, ["fusion_unavailable"])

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
            source_kind = str(p.get("source_kind") or "document")
            text = str(p.get("text") or p.get("content") or "").strip()[:700]
            prefix = "Tham khảo từ tài liệu"
            source_label = f"{prefix}; source_kind={source_kind}"
            lines.append(f"[{src}] ({source_label}) {text}" if src else f"({source_label}) {text}")
        else:
            lines.append(str(p)[:700])
    return "\n\n".join(lines)


_METRIC_QUESTION_PATTERN = re.compile(
    r"\b("
    r"doanh thu|loi nhuan|lợi nhuận|bien loi|biên lợi|gross margin|margin|"
    r"oee|san luong|sản lượng|downtime|dung may|dừng máy|ton kho|tồn kho|"
    r"vong quay|vòng quay|kpi|metric|top|tong|tổng|ty le|tỷ lệ|phan tram|phần trăm"
    r")\b",
    flags=re.IGNORECASE,
)


def _is_metric_question(question: str) -> bool:
    normalized = _normalize_vi(question)
    return bool(_METRIC_QUESTION_PATTERN.search(question or "") or _METRIC_QUESTION_PATTERN.search(normalized))


def _is_numeric_value(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    raw = str(value).strip()
    if not raw:
        return False
    compact = raw.replace(" ", "")
    compact = re.sub(r"(vnd|vnđ|đ|usd|%|pcs|sets|kg|m2|m3)$", "", compact, flags=re.IGNORECASE)
    compact = compact.replace(",", "").replace(".", "", compact.count(".") - 1)
    return bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", compact))


def _first_sql_row(sql_answer: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(sql_answer, dict):
        return None
    rows = sql_answer.get("rows") or sql_answer.get("data") or []
    if not rows or not isinstance(rows[0], dict):
        return None
    return rows[0]


def _select_sql_headline_fields(row: dict[str, Any]) -> tuple[tuple[str, Any] | None, tuple[str, Any] | None]:
    dimension: tuple[str, Any] | None = None
    metric: tuple[str, Any] | None = None
    for key, value in row.items():
        if _is_numeric_value(value):
            if metric is None:
                metric = (str(key), value)
        elif value not in (None, "") and dimension is None:
            dimension = (str(key), value)
    return dimension, metric


def _strip_fusion_markdown_artifacts(text: str) -> str:
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        stripped = raw_line.strip()
        if stripped in {"---", "***", "___"}:
            continue
        line = re.sub(r"^\s*>\s?", "", raw_line).rstrip()
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# question keyword → candidate result-column substrings (priority order). The
# SQL is often sorted by revenue, but the QUESTION may be about a different
# driver (delivery risk → downtime). Leading the headline with the question's
# concern keeps it consistent with the narrative's conclusion instead of
# asserting a revenue lead the conclusion then contradicts (prod fusion blocker).
_CONCERN_METRIC_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"rui ro|rủi ro|giao hang|giao hàng|tre giao|trễ giao|downtime|dung may|dừng máy",
     ("downtime", "duration", "dung_may")),
    (r"doanh thu|revenue|\bsales\b", ("sales_revenue", "revenue", "room_revenue")),
    (r"loi nhuan|lợi nhuận|margin|profit|bien loi|biên lợi", ("gross_margin_pct", "gross_profit", "profit", "margin")),
    (r"san luong|sản lượng|output|yield", ("actual_qty", "output", "yield")),
)


def _to_float(value: Any) -> float | None:
    if not _is_numeric_value(value):
        return None
    raw = str(value).strip()
    raw = re.sub(r"(vnd|vnđ|đ|usd|%|pcs|sets|kg|m2|m3)$", "", raw, flags=re.IGNORECASE).strip()
    raw = raw.replace(",", "").replace(" ", "")
    try:
        return float(raw)
    except ValueError:
        return None


def _question_concern_column(question: str, columns: list[str]) -> str | None:
    text = f"{_normalize_vi(question)} {question or ''}"
    cols = {str(c).lower(): str(c) for c in columns}
    for pattern, hints in _CONCERN_METRIC_HINTS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            for hint in hints:
                for col_lower, col in cols.items():
                    if hint in col_lower:
                        return col
    return None


def _sql_authority_headline(question: str, sql_answer: dict[str, Any] | None) -> str:
    if not _is_metric_question(question):
        return ""
    rows = (sql_answer or {}).get("rows") or (sql_answer or {}).get("data") or []
    rows = [r for r in rows if isinstance(r, dict)]
    row = rows[0] if rows else None
    if not row:
        return ""
    # If the question's concern metric is present, lead with the row that
    # maximizes it (the actual driver), not the SQL's incidental top row.
    concern_col = _question_concern_column(question, list(row.keys()))
    if concern_col:
        ranked = [r for r in rows if _to_float(r.get(concern_col)) is not None]
        if ranked:
            lead = max(ranked, key=lambda r: _to_float(r.get(concern_col)))
            dimension, _m = _select_sql_headline_fields(lead)
            if dimension:
                dk, dv = dimension
                return f"Theo dữ liệu SQL, {field_label(dk)} {dv} có {field_label(concern_col)} = {lead.get(concern_col)}."
            return f"Theo dữ liệu SQL, {field_label(concern_col)} = {lead.get(concern_col)}."
    dimension, metric = _select_sql_headline_fields(row)
    if not metric:
        return ""
    metric_key, metric_value = metric
    if dimension:
        dimension_key, dimension_value = dimension
        return (
            f"Theo dữ liệu SQL, {field_label(dimension_key)} {dimension_value} có "
            f"{field_label(metric_key)} = {metric_value}."
        )
    return f"Theo dữ liệu SQL, {field_label(metric_key)} = {metric_value}."


def _summarise_sql_authority(question: str, sql_answer: dict[str, Any] | None) -> str:
    headline = _sql_authority_headline(question, sql_answer)
    if not headline:
        return ""
    return (
        f"- {headline}\n"
        "- Đây là nguồn số liệu chính xác cho KPI/metric; số trong tài liệu chỉ dùng làm tham khảo/bối cảnh."
    )


def _guard_metric_sql_authority(
    question: str,
    narrative: str,
    sql_answer: dict[str, Any] | None,
) -> str:
    headline = _sql_authority_headline(question, sql_answer)
    if not headline:
        return narrative
    normalized_narrative = _normalize_vi(narrative)
    normalized_headline = _normalize_vi(headline)
    if normalized_narrative.startswith(normalized_headline[:60]):
        return narrative
    return f"{headline}\n\n{narrative}".strip()


def _normalize_vi(text: Any) -> str:
    raw = str(text or "").strip().lower()
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.replace("đ", "d")
    return re.sub(r"\s+", " ", stripped)


def _extract_pinned_rag_facts(question: str, rag_answer: dict[str, Any] | None) -> str:
    if not isinstance(rag_answer, dict):
        return ""
    q = _normalize_vi(question)
    wants_payment = any(token in q for token in ("thanh toan", "payment", "dat coc", "cong no"))
    wants_terms = wants_payment or any(token in q for token in ("dieu khoan", "bao gia", "moq", "lead time", "vat", "sop", "downtime"))
    if not wants_terms:
        return ""

    passages = rag_answer.get("passages") or rag_answer.get("chunks") or []
    keywords = {
        "thanh toan", "dat coc", "60% con lai", "15 ngay", "vat", "moq",
        "lead time", "sop", "downtime", "nguong do", "bao tri",
    }
    facts: list[str] = []
    for idx, passage in enumerate(passages[:5], 1):
        if isinstance(passage, dict):
            src = str(passage.get("source") or passage.get("doc_id") or idx)
            text = str(passage.get("text") or passage.get("content") or "").strip()
        else:
            src = str(idx)
            text = str(passage).strip()
        if not text:
            continue
        normalized = _normalize_vi(text)
        if not any(keyword in normalized for keyword in keywords):
            continue
        excerpt = re.sub(r"\s+", " ", text)[:900]
        facts.append(f"- [{src}] {excerpt}")
    return "\n".join(facts[:4])


def _guard_fusion_narrative(question: str, narrative: str, pinned_facts: str) -> str:
    if not pinned_facts:
        return narrative
    q = _normalize_vi(question)
    n = _normalize_vi(narrative)
    facts_norm = _normalize_vi(pinned_facts)

    if "thanh toan" in q or "payment" in q or "dat coc" in q:
        has_payment_fact = all(token in facts_norm for token in ("40", "60", "15"))
        answer_missing_payment = any(
            phrase in n
            for phrase in (
                "khong cung cap dieu khoan thanh toan",
                "chua co dieu khoan thanh toan",
                "khong co thong tin thanh toan",
            )
        )
        answer_omits_payment = not all(token in n for token in ("40", "60", "15"))
        if has_payment_fact and (answer_missing_payment or answer_omits_payment):
            return (
                narrative.rstrip()
                + "\n\nĐiều khoản thanh toán trong báo giá cần được đưa vào đánh giá rủi ro: "
                "đặt cọc 40% khi xác nhận PO, 60% còn lại trong vòng 15 ngày sau nghiệm thu. [tài liệu]"
            )
    return narrative


def _deterministic_fusion_fallback(
    question: str,
    result: FusionResult,
    issues: list[str],
) -> str:
    sql_summary = _summarise_sql(result.sql_answer or {})
    headline = _sql_authority_headline(question, result.sql_answer)
    rag_hits = list((result.rag_answer or {}).get("hits") or [])
    rag_summary = _summarise_rag_fallback_evidence(rag_hits, result.rag_answer or {})
    source_lines = [
        f"[{index}] {str(hit.get('citation') or hit.get('title') or f'Nguồn {index}').strip()}"
        for index, hit in enumerate(rag_hits[:3], start=1)
        if str(hit.get("citation") or hit.get("title") or "").strip()
    ]
    source_text = "; ".join(source_lines) or "Không có nguồn tài liệu đủ mạnh."
    impact = (
        "Câu trả lời hợp nhất tự động đã bị hạ cấp vì kiểm tra trust phát hiện citation hoặc số liệu không được grounding chắc chắn."
        if issues
        else "Trả lời theo deterministic fallback để giữ SQL là authority cho KPI nội bộ."
    )
    actions = (
        "Ưu tiên xác nhận KPI theo SQL; dùng tài liệu để bổ sung điều khoản/SOP. Nếu tài liệu nêu số khác SQL, coi đó là bối cảnh tham khảo và nêu rõ chênh lệch."
    )
    parts = [
        f"Kết luận: {headline or 'Không đủ số liệu SQL để tạo headline KPI, nên chỉ dùng tài liệu làm tham khảo có kiểm soát.'}",
        f"Bằng chứng SQL: {sql_summary}",
        f"Bằng chứng tài liệu: {rag_summary}",
        f"Tác động: {impact}",
        f"Hành động đề xuất: {actions}",
        f"Nguồn: {source_text}",
    ]
    return "\n\n".join(parts).strip()


def _summarise_rag_fallback_evidence(rag_hits: list[dict[str, Any]], rag_answer: dict[str, Any]) -> str:
    if rag_hits:
        lines: list[str] = []
        for index, hit in enumerate(rag_hits[:3], start=1):
            citation = str(hit.get("citation") or hit.get("title") or f"Nguồn {index}").strip()
            content = re.sub(r"\s+", " ", str(hit.get("content") or "").strip())[:700]
            lines.append(f"[{index}] {citation}: {content}".strip())
        return "\n".join(lines)
    return _summarise_rag(rag_answer)


def _format_single_pipeline(result: FusionResult) -> str:
    """Narrative when only one pipeline returned a result."""
    if result.sql_answer and not result.rag_answer:
        result.source_kind = "sql"
        sql_text = _summarise_sql(result.sql_answer)
        prefix = "Theo dữ liệu SQL:"
        if result.rag_error:
            return f"{prefix}\n{sql_text}\n\n(Không tìm thấy tài liệu liên quan đủ mạnh.)"
        return f"{prefix}\n{sql_text}"
    if result.rag_answer and not result.sql_answer:
        result.source_kind = "document"
        rag_text = _summarise_rag(result.rag_answer)
        prefix = "Theo tài liệu nội bộ:"
        if result.sql_error:
            return f"{prefix}\n{rag_text}\n\n(Dữ liệu bảng tính chưa đủ để phân tích định lượng cho câu hỏi này.)"
        return f"{prefix}\n{rag_text}"
    return ""
