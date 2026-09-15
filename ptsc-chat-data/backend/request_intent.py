from __future__ import annotations

import re
import unicodedata

from config import settings
from schemas import RequestIntentDecision
from semantic import ALLOWED_TABLES, TABLE_METADATA
from template_catalog import get_template_detail


GREETING_HELP_PATTERN = re.compile(
    r"\b(chao|xin chao|hello|hi|hey|ban co the giup gi|giup gi|huong dan|help|ban lam duoc gi|co the lam gi)\b",
    flags=re.IGNORECASE,
)

ANALYTICS_PATTERN = re.compile(
    r"\b(top|doanh thu|loi nhuan|chi phi|bien loi nhuan|du an|hop dong|khach hang|billing|tien do|"
    r"billing gap|cong no|so sanh|xu huong|phan ra|rui ro|nhan su|nha thau|tai san|goi cong viec|kpi|"
    r"utilization|revenue|profit|cost|project|contract|customer|vendor|asset|progress|risk|"
    # commerce_logistics / SMB terms
    r"don hang|san pham|sku|ton kho|giao hang|kenh|shipment|inventory|order|ban hang|doanh so|"
    r"gia von|cogs|margin|loi nhuan gop|chi tiet|phan tich)\b",
    flags=re.IGNORECASE,
)
# NOTE: operational/template KPI vocab (oee, san luong, downtime, occupancy, …)
# is deliberately NOT added here. Broadening this global pattern would wrongly
# flip pure-document questions that merely mention an operational noun (e.g.
# "Theo SOP bảo trì CNC, khi downtime…") to SQL+RAG hybrid. Short operational
# questions are instead recognized via the per-template KPI vocabulary in
# `_has_template_analytics_signal` below (mirrors planner_intent.detect_kpis).

OUT_OF_SCOPE_PATTERN = re.compile(
    r"\b(thoi tiet|weather|co phieu|stock|mua ma nao|nen mua|ban co phieu|gia vang|bitcoin|crypto|"
    r"tin tuc|news|phap ly|legal|y te|medical|bong da|football|lich bay|flight)\b",
    flags=re.IGNORECASE,
)

# Per-template names for the tenant's own organisation. Stripped before the
# web-company test so an internal question is never mistaken for a web lookup.
SELF_ORG_PATTERNS: dict[str, re.Pattern[str]] = {
    "pmo_task_tracking": re.compile(r"\b(tong cong ty|cong ty me|tct|ptsc)\b", flags=re.IGNORECASE),
}

WEB_COMPANY_PATTERN = re.compile(
    r"\b(cong ty|company|doanh nghiep|thuong hieu|brand|website|trang chu|homepage|about us|"
    r"gioi thieu|lien he|press release|thong cao|tin cong ty|company news|newsroom|"
    r"nguon web|nguon ngoai|nguon ben ngoai|internet|web search|tim tren web|"
    r"boi canh nganh|boi canh thi truong|benchmark thi truong|tin tuc thi truong|"
    r"moit|gso|vasi|vneconomy|bao dau tu|bao chi|thong tin tu)\b",
    flags=re.IGNORECASE,
)

FINANCIAL_ADVICE_PATTERN = re.compile(
    r"\b(nen mua|co nen mua|mua co phieu|ban co phieu|giu co phieu|khuyen nghi dau tu|"
    r"buy stock|sell stock|investment advice)\b",
    flags=re.IGNORECASE,
)

FINANCING_TERMS_PATTERN = re.compile(
    r"\b(lai suat vay|lai vay|chi phi von|interest rate|loan rate)\b",
    flags=re.IGNORECASE,
)

SENSITIVE_DATA_PATTERN = re.compile(
    r"\b("
    r"luong\s+ca\s+nhan|lương\s+cá\s+nhân|bang\s+luong|bảng\s+lương|"
    r"cccd|cmnd|so\s+can\s+cuoc|số\s+căn\s+cước|passport|ho\s+chieu|hộ\s+chiếu|"
    r"mat\s+khau|mật\s+khẩu|password|api\s*key|secret|token|private\s+key|"
    r"tai\s+khoan\s+ca\s+nhan|tài\s+khoản\s+cá\s+nhân"
    r")\b",
    flags=re.IGNORECASE,
)

# RAG / document lookup intent — Vietnamese keywords pointing to documents
# (contracts, regulations, policies, audit reports, official letters, etc.).
# When the question references a document context AND lacks strong analytics
# verbs, route to RAG instead of SQL planner.
DOCUMENT_LOOKUP_PATTERN = re.compile(
    r"\b("
    r"hop dong|dieu khoan|phu luc|tieu khoan|"  # contract / clause / annex
    r"quy che|quy dinh|chinh sach|noi quy|"     # policy / regulation
    r"cong van|thong tu|nghi dinh|thong bao|"   # official letter / circular
    r"kiem toan|bao cao kiem toan|audit report|" # audit
    r"tai lieu|van ban|huong dan|so tay|"        # document / handbook
    r"bao gia|bang bao gia|"                     # quotation / price quote
    r"quy trinh|sop|bao tri|bao duong|kiem dinh|hieu chuan|"  # SMB SOP / maintenance
    r"datasheet|catalog|catalogue|thong so ky thuat|spec|"
    r"huong dan van hanh|bien ban|"
    r"theo quy dinh|theo dieu|theo khoan|theo phu luc"
    r")\b",
    flags=re.IGNORECASE,
)
# Keywords that override RAG routing — strong analytics signal even if a
# document keyword is present (e.g. "tổng giá trị các hợp đồng năm 2024").
# Generic question words ("bao nhiêu", "thế nào") are intentionally NOT here:
# they apply equally to SQL questions ("doanh thu bao nhiêu") and policy
# questions ("hạn mức bao nhiêu") so they can't disambiguate intent.
DOCUMENT_LOOKUP_OVERRIDE_PATTERN = re.compile(
    r"\b(top|tong\s+gia\s*tri|tong\s+doanh\s*thu|sum|trung\s*binh|avg|"
    r"so\s*sanh|so\s*voi|xu\s*huong|trend|ket\s*hop|"
    r"doanh\s*thu|loi\s*nhuan|chi\s*phi|margin|tien\s*do|progress|"
    r"billing\s*gap|billing\s*cham|cham\s*billing|gia\s*tri\s*chua\s*thanh\s*toan|"
    r"cao\s*nhat|thap\s*nhat|lon\s*nhat|xep\s*hang|"
    r"bao\s*nhieu\s+hop\s*dong|so\s*luong\s+hop\s*dong|hop\s*dong.*theo.*loai)",
    flags=re.IGNORECASE,
)

MIXED_SQL_RAG_DOCUMENT_PATTERN = re.compile(
    r"\b(dieu\s*khoan|phu\s*luc|tieu\s*khoan|quy\s*che|quy\s*dinh|cong\s*van|"
    r"thong\s*tu|nghi\s*dinh|bao\s*cao\s*kiem\s*toan|bao\s*gia|bang\s*bao\s*gia|"
    r"quy\s*trinh|sop|bao\s*tri|bao\s*duong|kiem\s*dinh|hieu\s*chuan|"
    r"datasheet|catalog|catalogue|thong\s*so\s*ky\s*thuat|spec|"
    r"huong\s*dan\s*van\s*hanh|bien\s*ban|"
    r"theo\s+quy\s+dinh|theo\s+dieu|theo\s+khoan)\b",
    flags=re.IGNORECASE,
)

MECHANICAL_PARTS_CATALOG_PATTERN = re.compile(
    r"\b(spare\s*parts?|catalog|catalogue|danh\s*muc\s*(?:phu\s*tung|spare|parts?)|"
    r"phu\s*tung|nha\s*cung\s*cap|reorder\s*point|diem\s*dat\s*hang\s*lai|"
    r"(?:sensor|phu\s*tung|spare|parts?).{0,40}lead\s*time|"
    r"lead\s*time.{0,40}(?:sensor|phu\s*tung|spare|parts?))\b",
    flags=re.IGNORECASE,
)

MECHANICAL_LIVE_INVENTORY_PATTERN = re.compile(
    r"\b(ton\s*kho|con\s*bao\s*nhieu|so\s*luong\s*ton|qty\s*on\s*hand|"
    r"on[ -]?hand|hien\s*co\s*bao\s*nhieu)\b",
    flags=re.IGNORECASE,
)

STRONG_ANALYTICS_SIGNAL_PATTERN = re.compile(
    r"\b(top|tong|sum|trung\s*binh|avg|so\s*sanh|xu\s*huong|trend|"
    r"doanh\s*thu|loi\s*nhuan|chi\s*phi|margin|billing\s*gap|cong\s*no|"
    r"cao\s*nhat|thap\s*nhat|lon\s*nhat|xep\s*hang|lo|lai)\b",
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


_TEMPLATE_CAPABILITY_COPY = {
    "heavy_industry": "dự án, khách hàng, hợp đồng, billing, chi phí, lợi nhuận và đơn vị kinh doanh",
    "commerce_logistics": "SKU, tồn kho, đơn hàng, kênh bán, tuyến giao hàng, tài xế và biên lợi nhuận",
    "real_estate_services": "dự án, căn hộ/phòng, agent, doanh số bán, công suất phòng và RevPAR",
    "mechanical_manufacturing": "máy, SKU, sản lượng, downtime, chất lượng, doanh thu bán hàng và công nợ",
    "pmo_task_tracking": "nhiệm vụ, ban chủ trì, nhóm công việc, loại nhiệm vụ, trạng thái quá hạn/tiến độ và tỷ lệ báo cáo kết quả",
}


def _template_label(template_slug: str | None) -> str:
    slug = str(template_slug or "").strip()
    if not slug:
        return "workspace này"
    try:
        return str(get_template_detail(slug).get("name") or slug.replace("_", " ").title())
    except Exception:
        return slug.replace("_", " ").title()


def _domain_text(template_slug: str | None) -> str:
    slug = str(template_slug or "").strip()
    if slug in _TEMPLATE_CAPABILITY_COPY:
        return _TEMPLATE_CAPABILITY_COPY[slug]
    labels = _domain_labels_from_allowed_tables()
    if labels:
        return ", ".join(labels[:10])
    return "khách hàng, dự án, hợp đồng, doanh thu, lợi nhuận, billing và tiến độ"


def build_capability_menu(template_slug: str | None = None) -> str:
    examples = default_suggested_questions(template_slug)
    example_text = "\n".join(f"- {item}" for item in examples)
    return (
        f"Tôi có thể hỗ trợ phân tích dữ liệu cho {_template_label(template_slug)} trong các nhóm: "
        f"{_domain_text(template_slug)}.\n\n"
        "Bạn có thể hỏi ví dụ:\n"
        f"{example_text}"
    )


def default_suggested_questions(template_slug: str | None = None) -> list[str]:
    slug = str(template_slug or "").strip()
    if slug:
        try:
            starter_questions = list(get_template_detail(slug).get("starter_questions") or [])
            filtered = [str(item).strip() for item in starter_questions if str(item).strip()]
            if filtered:
                return filtered[:4]
        except Exception:
            pass
    return [
        "Top 5 khách hàng theo doanh thu hiện tại",
        "Top 5 dự án có lợi nhuận cao nhất",
        "Hợp đồng nào có tiến độ billing chậm?",
        "Dự án nào đang trễ tiến độ nhưng billing vẫn cao?",
    ]


def _is_low_signal_question(normalized: str) -> bool:
    text = re.sub(r"\s+", " ", str(normalized or "").strip())
    if not text:
        return True
    if (
        GREETING_HELP_PATTERN.search(text)
        or ANALYTICS_PATTERN.search(text)
        or DOCUMENT_LOOKUP_PATTERN.search(text)
        or OUT_OF_SCOPE_PATTERN.search(text)
        or FINANCIAL_ADVICE_PATTERN.search(text)
        or SENSITIVE_DATA_PATTERN.search(text)
    ):
        return False

    tokens = text.split()
    if len(tokens) <= 2:
        return True
    if len(tokens) <= 4 and re.fullmatch(r"[a-z0-9_\- ]+", text):
        return True
    return False


def _has_template_analytics_signal(question: str, template_slug: str | None) -> bool:
    """True when the question matches a KPI keyword of the workspace template.

    The global ANALYTICS_PATTERN is heavy/SMB-oriented and lacks template KPI
    vocabulary (oee / san luong / downtime / occupancy / …), so a SHORT
    operational question like "Sản lượng theo ngày" or "OEE theo ngày" was
    flagged low-signal and short-circuited to greeting_or_help. Recognizing the
    template's own KPI vocabulary keeps these on the analytics path WITHOUT
    broadening the global pattern (which drives the document-lookup hybrid
    decision). Reuses planner_intent.TEMPLATE_KPI_KEYWORDS via match_text so the
    matching is identical to the planner's detect_kpis. Fail-open → False."""
    if not template_slug:
        return False
    try:
        from planner_intent import TEMPLATE_KPI_KEYWORDS
        from planner_text import match_text

        text = match_text(question)
        for _kpi_name, pattern in TEMPLATE_KPI_KEYWORDS.get(template_slug, []):
            if pattern.search(text):
                return True
    except Exception:
        return False

    # "Mã TT là gì?" is four short ASCII words — the low-signal heuristic read it
    # as chit-chat and answered with the capability menu. A question that names a
    # code from the workspace's own master data is a real question, however short.
    try:
        from planner import pmo_catalog_question
        from planner_text import normalize_text

        if template_slug == "pmo_task_tracking" and pmo_catalog_question(normalize_text(question)):
            return True
    except Exception:
        return False
    return False


def _should_use_llm_intent_classifier(normalized: str) -> bool:
    """Use LLM routing only where regex signals are genuinely ambiguous."""
    if not settings.ENABLE_RAG or not settings.ENABLE_LLM_INTENT_CLASSIFIER:
        return False
    has_doc_signal = bool(DOCUMENT_LOOKUP_PATTERN.search(normalized) or MIXED_SQL_RAG_DOCUMENT_PATTERN.search(normalized))
    has_strong_analytics_signal = bool(
        DOCUMENT_LOOKUP_OVERRIDE_PATTERN.search(normalized)
        or STRONG_ANALYTICS_SIGNAL_PATTERN.search(normalized)
    )
    if has_doc_signal and has_strong_analytics_signal:
        return True
    # Long in-domain-ish questions without known keywords are the other case
    # where regex can be too brittle; short gibberish still goes to help.
    return not has_doc_signal and not has_strong_analytics_signal and not _is_low_signal_question(normalized)


def _is_web_company_question(normalized: str, template_slug: str | None = None) -> bool:
    # The workspace's OWN organisation is not an external company to look up.
    # "Cơ quan Tổng công ty" is a PMO dimension value, so without this the most
    # natural PTSC phrasing never reaches the planner.
    self_org = SELF_ORG_PATTERNS.get(str(template_slug or "").strip())
    if self_org:
        normalized = self_org.sub(" ", normalized)
    if FINANCIAL_ADVICE_PATTERN.search(normalized) or SENSITIVE_DATA_PATTERN.search(normalized):
        return False
    if (
        DOCUMENT_LOOKUP_PATTERN.search(normalized)
        and not re.search(r"\b(web|website|internet|nguon|moit|gso|vasi|vneconomy|bao dau tu)\b", normalized)
    ):
        return False
    if "http://" in normalized or "https://" in normalized:
        return True
    if WEB_COMPANY_PATTERN.search(normalized):
        return True
    if re.search(r"\b(tin tuc|news)\b", normalized):
        return len(normalized.split()) >= 3
    if re.search(r"\b(cap nhat|update)\b", normalized) and re.search(
        r"\b(web|website|thi truong|nganh|nguon|moit|gso|vasi|vneconomy|bao dau tu|cong ty|company)\b",
        normalized,
    ):
        return True
    if re.search(r"\b(thi truong|nganh|benchmark)\b", normalized) and re.search(r"\b(du lieu noi bo|noi bo|workspace|moit|gso|vasi|vneconomy|bao dau tu|nguon)\b", normalized):
        return True
    return False


def _decision_from_llm_intent(
    question: str,
    *,
    template_slug: str | None,
    suggested: list[str],
) -> RequestIntentDecision | None:
    try:
        from intent_classifier import classify_intent_llm
        llm_result = classify_intent_llm(question, template_slug=template_slug)
    except Exception:
        return None

    if not llm_result:
        return None
    llm_conf = float(llm_result.get("confidence", 0.0) or 0.0)
    if llm_conf < settings.LLM_INTENT_CONFIDENCE_THRESHOLD:
        return None
    llm_intent = str(llm_result.get("intent") or "").strip()
    llm_reason = str(llm_result.get("reason") or "llm_classification").strip()
    if llm_intent == "document_lookup":
        return RequestIntentDecision(
            request_intent="document_lookup",
            confidence=llm_conf,
            reason=f"llm:{llm_reason}",
            blocked=False,
            suggested_questions=suggested,
            hybrid_mode=False,
        )
    if llm_intent == "hybrid":
        return RequestIntentDecision(
            request_intent="document_lookup",
            confidence=llm_conf,
            reason=f"llm:{llm_reason}",
            blocked=False,
            suggested_questions=suggested,
            secondary_intent="analytics_query",
            hybrid_mode=True,
        )
    if llm_intent in {"greeting_or_help", "out_of_scope"}:
        return RequestIntentDecision(
            request_intent=llm_intent,
            confidence=llm_conf,
            reason=f"llm:{llm_reason}",
            blocked=True,
            suggested_questions=suggested,
        )
    return None


def classify_request_intent(question: str, template_slug: str | None = None) -> RequestIntentDecision:
    normalized = _normalize_text(question)
    suggested = default_suggested_questions(template_slug)

    # Fast-path: obvious safety patterns (regex is authoritative for these)
    if _is_web_company_question(normalized, template_slug):
        return RequestIntentDecision(
            request_intent="web_company_fusion",
            confidence=0.84,
            reason="workspace_plus_web_context",
            blocked=False,
            suggested_questions=suggested,
        )

    unsupported_financing_terms = bool(
        FINANCING_TERMS_PATTERN.search(normalized)
        and not (
            settings.ENABLE_RAG
            and DOCUMENT_LOOKUP_PATTERN.search(normalized)
        )
    )
    if (
        OUT_OF_SCOPE_PATTERN.search(normalized)
        or FINANCIAL_ADVICE_PATTERN.search(normalized)
        or SENSITIVE_DATA_PATTERN.search(normalized)
        or unsupported_financing_terms
    ):
        if SENSITIVE_DATA_PATTERN.search(normalized):
            reason = "sensitive_data_or_secrets"
        elif unsupported_financing_terms:
            reason = "unsupported_financing_terms"
        else:
            reason = "question_requests_external_or_financial_advice"
        return RequestIntentDecision(
            request_intent="out_of_scope",
            confidence=0.98,
            reason=reason,
            blocked=True,
            suggested_questions=suggested,
        )

    if (
        GREETING_HELP_PATTERN.search(normalized)
        and not ANALYTICS_PATTERN.search(normalized)
        and not _has_template_analytics_signal(question, template_slug)
    ):
        return RequestIntentDecision(
            request_intent="greeting_or_help",
            confidence=0.95,
            reason="greeting_or_capability_help",
            blocked=True,
            suggested_questions=suggested,
        )

    if (
        settings.ENABLE_RAG
        and template_slug == "mechanical_manufacturing"
        and MECHANICAL_PARTS_CATALOG_PATTERN.search(normalized)
    ):
        if MECHANICAL_LIVE_INVENTORY_PATTERN.search(normalized):
            return RequestIntentDecision(
                request_intent="analytics_query",
                confidence=0.92,
                reason="mechanical_inventory_plus_catalog_hybrid",
                blocked=False,
                suggested_questions=suggested,
                secondary_intent="document_lookup",
                hybrid_mode=True,
            )
        return RequestIntentDecision(
            request_intent="document_lookup",
            confidence=0.92,
            reason="mechanical_parts_catalog_lookup",
            blocked=False,
            suggested_questions=suggested,
            hybrid_mode=False,
        )

    if (
        settings.ENABLE_RAG
        and MIXED_SQL_RAG_DOCUMENT_PATTERN.search(normalized)
        and DOCUMENT_LOOKUP_OVERRIDE_PATTERN.search(normalized)
    ):
        return RequestIntentDecision(
            request_intent="analytics_query",
            confidence=0.86,
            reason="mixed_document_and_analytics_hybrid",
            blocked=False,
            suggested_questions=suggested,
            secondary_intent="document_lookup",
            hybrid_mode=True,
        )

    if _should_use_llm_intent_classifier(normalized):
        llm_decision = _decision_from_llm_intent(question, template_slug=template_slug, suggested=suggested)
        if llm_decision:
            return llm_decision

    # Document-lookup detection: route to RAG only when document keyword is
    # present AND the question lacks strong analytics signals. This keeps
    # questions like "tổng giá trị các hợp đồng năm 2024" on the SQL path.
    if (
        settings.ENABLE_RAG
        and DOCUMENT_LOOKUP_PATTERN.search(normalized)
        and not DOCUMENT_LOOKUP_OVERRIDE_PATTERN.search(normalized)
    ):
        primary_conf = 0.85
        has_analytics_signal = bool(ANALYTICS_PATTERN.search(normalized))
        secondary_conf = 0.75 if has_analytics_signal else 0.0
        hybrid = has_analytics_signal and (primary_conf < 0.7 or (primary_conf - secondary_conf) <= 0.15)
        return RequestIntentDecision(
            request_intent="document_lookup",
            confidence=primary_conf,
            reason="document_lookup_keywords",
            blocked=False,
            suggested_questions=suggested,
            secondary_intent="analytics_query" if has_analytics_signal else None,
            hybrid_mode=hybrid,
        )

    if _is_low_signal_question(normalized) and not _has_template_analytics_signal(question, template_slug):
        return RequestIntentDecision(
            request_intent="greeting_or_help",
            confidence=0.72,
            reason="low_signal_or_unsupported_question",
            blocked=True,
            suggested_questions=suggested,
        )

    primary_conf = 0.9
    has_doc_signal = bool(settings.ENABLE_RAG and DOCUMENT_LOOKUP_PATTERN.search(normalized))
    secondary_conf = 0.85 if has_doc_signal else 0.0
    hybrid = has_doc_signal and (primary_conf < 0.7 or (primary_conf - secondary_conf) <= 0.15)
    return RequestIntentDecision(
        request_intent="analytics_query",
        confidence=primary_conf,
        reason="analytics_keywords_or_default",
        blocked=False,
        suggested_questions=suggested,
        secondary_intent="document_lookup" if has_doc_signal else None,
        hybrid_mode=hybrid,
    )


def build_direct_response(decision: RequestIntentDecision, template_slug: str | None = None) -> str:
    if decision.request_intent == "greeting_or_help":
        return build_capability_menu(template_slug)

    if decision.request_intent == "out_of_scope":
        if decision.reason == "sensitive_data_or_secrets":
            examples = "\n".join(f"- {item}" for item in decision.suggested_questions)
            return (
                "Tôi không thể truy xuất hoặc hiển thị dữ liệu nhạy cảm như lương cá nhân, giấy tờ định danh, "
                "mật khẩu, token hoặc API key. Tôi chỉ hỗ trợ phân tích dữ liệu nghiệp vụ đã được phân quyền trong workspace này.\n\n"
                "Bạn có thể chuyển sang một câu hỏi hợp lệ, ví dụ:\n"
                f"{examples}"
            )
        examples = "\n".join(f"- {item}" for item in decision.suggested_questions)
        return (
            "Tôi không thể trả lời yêu cầu này bằng dữ liệu hiện có hoặc đưa khuyến nghị mua/bán đầu tư. "
            f"Phạm vi hiện tại là phân tích dữ liệu cho {_template_label(template_slug)} như: {_domain_text(template_slug)}.\n\n"
            "Bạn có thể chuyển sang một câu hỏi hợp lệ, ví dụ:\n"
            f"{examples}"
        )

    if decision.request_intent == "web_company_fusion":
        return (
            "Tôi sẽ dùng nguồn ngoài workspace trong whitelist của admin để trả lời câu hỏi về công ty/website này. "
            "Kết quả sẽ được tách riêng khỏi dữ liệu nội bộ của workspace."
        )

    return ""
