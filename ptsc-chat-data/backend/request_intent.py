from __future__ import annotations

import re
import unicodedata

from schemas import RequestIntentDecision
from semantic import ALLOWED_TABLES, TABLE_METADATA


GREETING_HELP_PATTERN = re.compile(
    r"\b(chao|xin chao|hello|hi|hey|ban co the giup gi|giup gi|huong dan|help|ban lam duoc gi|co the lam gi)\b",
    flags=re.IGNORECASE,
)

ANALYTICS_PATTERN = re.compile(
    r"\b(top|doanh thu|loi nhuan|chi phi|bien loi nhuan|du an|hop dong|khach hang|billing|tien do|"
    r"cong no|so sanh|xu huong|phan ra|rui ro|nhan su|nha thau|tai san|goi cong viec|kpi|"
    r"revenue|profit|cost|project|contract|customer|vendor|asset|progress|risk)\b",
    flags=re.IGNORECASE,
)

OUT_OF_SCOPE_PATTERN = re.compile(
    r"\b(thoi tiet|weather|co phieu|stock|mua ma nao|nen mua|ban co phieu|gia vang|bitcoin|crypto|"
    r"tin tuc|news|phap ly|legal|y te|medical|bong da|football|lich bay|flight)\b",
    flags=re.IGNORECASE,
)

FINANCIAL_ADVICE_PATTERN = re.compile(
    r"\b(nen mua|co nen mua|mua co phieu|ban co phieu|giu co phieu|khuyen nghi dau tu|"
    r"buy stock|sell stock|investment advice)\b",
    flags=re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    lowered = str(text or "").lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.replace("đ", "d")


def _domain_labels_from_allowed_tables() -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for table in ALLOWED_TABLES:
        meta = TABLE_METADATA.get(table, {})
        label = str(meta.get("label", "")).strip()
        if not label:
            continue
        if table.startswith("dim_") or table.startswith("fact_"):
            key = label.lower()
            if key not in seen:
                seen.add(key)
                labels.append(label)
    return labels


def build_capability_menu() -> str:
    labels = _domain_labels_from_allowed_tables()
    if labels:
        domain_text = ", ".join(labels[:10])
    else:
        domain_text = "khách hàng, dự án, hợp đồng, doanh thu, lợi nhuận, billing và tiến độ"
    examples = default_suggested_questions()
    example_text = "\n".join(f"- {item}" for item in examples)
    return (
        "Tôi có thể hỗ trợ phân tích dữ liệu PTSC trong các nhóm: "
        f"{domain_text}.\n\n"
        "Bạn có thể hỏi ví dụ:\n"
        f"{example_text}"
    )


def default_suggested_questions() -> list[str]:
    return [
        "Top 5 khách hàng theo doanh thu hiện tại",
        "Top 5 dự án có lợi nhuận cao nhất",
        "Hợp đồng nào có tiến độ billing chậm?",
        "Dự án nào đang trễ tiến độ nhưng billing vẫn cao?",
    ]


def classify_request_intent(question: str) -> RequestIntentDecision:
    normalized = _normalize_text(question)
    suggested = default_suggested_questions()

    if OUT_OF_SCOPE_PATTERN.search(normalized) or FINANCIAL_ADVICE_PATTERN.search(normalized):
        return RequestIntentDecision(
            request_intent="out_of_scope",
            confidence=0.98,
            reason="question_requests_external_or_financial_advice",
            blocked=True,
            suggested_questions=suggested,
        )

    if GREETING_HELP_PATTERN.search(normalized) and not ANALYTICS_PATTERN.search(normalized):
        return RequestIntentDecision(
            request_intent="greeting_or_help",
            confidence=0.95,
            reason="greeting_or_capability_help",
            blocked=True,
            suggested_questions=suggested,
        )

    return RequestIntentDecision(
        request_intent="analytics_query",
        confidence=0.9,
        reason="analytics_keywords_or_default",
        blocked=False,
        suggested_questions=suggested,
    )


def build_direct_response(decision: RequestIntentDecision) -> str:
    if decision.request_intent == "greeting_or_help":
        return build_capability_menu()

    if decision.request_intent == "out_of_scope":
        labels = _domain_labels_from_allowed_tables()
        domain_text = ", ".join(labels[:8]) if labels else "dữ liệu PTSC nội bộ"
        examples = "\n".join(f"- {item}" for item in decision.suggested_questions)
        return (
            "Tôi không thể trả lời yêu cầu này bằng dữ liệu hiện có hoặc đưa khuyến nghị mua/bán đầu tư. "
            f"Phạm vi hiện tại là phân tích dữ liệu PTSC như: {domain_text}.\n\n"
            "Bạn có thể chuyển sang một câu hỏi hợp lệ, ví dụ:\n"
            f"{examples}"
        )

    return ""
