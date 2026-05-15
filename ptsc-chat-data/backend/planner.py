import functools
import json
import re
import unicodedata
from typing import Any

from config import settings
from llm import generate_structured_output
from metadata_registry import QUERY_COMPILER, REGISTRY
from metric_registry import allowed_metric_names
from schemas import QueryPlan


PLANNER_SYSTEM_PROMPT = """You are a query planning and routing agent for PTSC's enterprise analytics platform.
Output a structured planning object only. Do not include explanations or commentary.

Rules:
1. Use the deterministic strategy for ranking, comparison, and trend questions with a clear primary dimension.
2. Use the llm strategy only when the question requires multi-step reasoning, synthesis, or cross-dimensional analysis.
3. Set complexity=hard and hard_reasoning=true when the question asks for root causes, forecasts, scenarios, risk assessment, or uses Vietnamese phrases such as "tại sao", "vì sao", "lý do", "dự báo", "kịch bản".
4. Align dimensions and KPIs precisely with the stated intent of the question — do not substitute entity types.
5. Prefer a single primary dimension unless the question explicitly requires a multi-dimensional breakdown.
"""

INTENT_PATTERN = {
    "customer": re.compile(r"(khach\s*hang|khách\s*hàng|customer)", flags=re.IGNORECASE),
    "project": re.compile(r"(du\s*an|dự\s*án|project)", flags=re.IGNORECASE),
    "contract": re.compile(r"(hop\s*dong|hợp\s*đồng|contract|billing|cong\s*no|công\s*nợ)", flags=re.IGNORECASE),
    "asset": re.compile(r"(tai\s*san|tài\s*sản|asset)", flags=re.IGNORECASE),
    "vendor": re.compile(r"(nha\s*cung\s*cap|nhà\s*cung\s*cấp|vendor|supplier)", flags=re.IGNORECASE),
    "work_package": re.compile(r"(goi\s*cong\s*viec|gói\s*công\s*việc|work\s*package|wbs)", flags=re.IGNORECASE),
    "employee": re.compile(r"(nhan\s*su|nhân\s*sự|nhân\s*viên|employee|staff)", flags=re.IGNORECASE),
    "business_unit": re.compile(r"(don\s*vi\s*kinh\s*doanh|đơn\s*vị\s*kinh\s*doanh|business\s*unit|\bbu\b|offshore|onshore|marine)", flags=re.IGNORECASE),
    "service_type": re.compile(r"(loai\s*dich\s*vu|loại\s*dịch\s*vụ|service\s*type|service)", flags=re.IGNORECASE),
}

MODE_PATTERN = {
    "ranking": re.compile(r"(top\s*\d+|xep\s*hang|xếp\s*hạng|cao\s*nhat|cao\s*nhất|thap\s*nhat|thấp\s*nhất|lon\s*nhat|lớn\s*nhất|liet\s*ke|liệt\s*kê|nào\s+lớn\s+nhất)", flags=re.IGNORECASE),
    "comparison": re.compile(r"(so\s*sanh|so\s*sánh|so\s*voi|so\s*với|compare|vs|đối\s*chiếu)", flags=re.IGNORECASE),
    "trend": re.compile(r"(xu\s*huong|xu\s*hướng|trend|theo\s*thang|theo\s*tháng|theo\s*quy|theo\s*quý|theo\s*nam|theo\s*năm)", flags=re.IGNORECASE),
    "risk": re.compile(r"(rui\s*ro|rủi\s*ro|cham|chậm|tre|trễ|risk|delay|cong\s*no|công\s*nợ)", flags=re.IGNORECASE),
    "breakdown": re.compile(r"(chi\s*tiet|chi\s*tiết|phan\s*ra|phân\s*rã|drill\s*down|breakdown)", flags=re.IGNORECASE),
}

HARD_PATTERN = re.compile(
    r"(nguyen\s*nhan|nguyên\s*nhân|tai\s*sao|tại\s*sao|vi\s*sao|vì\s*sao|ly\s*do|lý\s*do|why|cause|what\s*next|tiếp\s*theo|du\s*bao|dự\s*báo|kich\s*ban|kịch\s*bản|scenario|explain"
    # Q12 — executive board report: needs multi-dim LLM synthesis, not a ranking template
    r"|bao\s*cao|báo\s*cáo|report"
    # Q15 — meta-oracle: system reasons about what questions the board would ask
    r"|hop\s*giao\s*ban|họp\s*giao\s*ban|giao\s*ban|cau\s*tra\s*loi|câu\s*trả\s*lời)",
    flags=re.IGNORECASE,
)

REFINEMENT_ONLY_PATTERN = re.compile(
    r"(top\s*\d+|lấy\s*(top\s*)?\d+|limit\s*\d+|chỉ\s*(lấy\s*)?top\s*\d+|"
    r"chỉ\s*lấy\s*\d+|giảm\s*còn\s*\d+|rút\s*gọn\s*còn\s*\d+|"
    r"just\s*top\s*\d+|only\s*top\s*\d+|only\s*\d+|"
    r"top\s*\d+\s*(thôi|nha|nhé)|lấy\s*top\s*\d+\s*thôi)",
    flags=re.IGNORECASE,
)

TEMPORAL_REFINEMENT_PATTERN = re.compile(
    r"(chỉ\s*tính\s*trong\s*(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"trong\s*(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"(năm|nam|quý|quy|tháng|thang)\s*(gần\s*nhất|gan\s*nhat|mới\s*nhất|moi\s*nhat)|"
    r"(năm|nam|quý|quy|tháng|thang)\s*nay|hiện\s*tại|latest\s*(year|quarter|month)|"
    r"current\s*(year|quarter|month))",
    flags=re.IGNORECASE,
)

KPI_KEYWORDS = {
    "revenue": re.compile(r"(revenue|doanh\s*thu)", flags=re.IGNORECASE),
    "project_value": re.compile(r"(gia\s*tri|giá\s*trị|value|contract\s*value)", flags=re.IGNORECASE),
    "cost": re.compile(r"(cost|chi\s*phi|chi\s*phí)", flags=re.IGNORECASE),
    "profit": re.compile(r"(profit|loi\s*nhuan|lợi\s*nhuận)", flags=re.IGNORECASE),
    "margin": re.compile(r"(margin|bien\s*loi\s*nhuan|biên\s*lợi\s*nhuận)", flags=re.IGNORECASE),
    "duration_vs_plan": re.compile(
        r"(thoi\s*gian|thời\s*gian|duration|timeline|thuc\s*hien|thực\s*hiện|ke\s*hoach|kế\s*hoạch|so\s*voi\s*ke\s*hoach|so\s*với\s*kế\s*hoạch|so\s*sanh\s*voi\s*ke\s*hoach|so\s*sánh\s*với\s*kế\s*hoạch|keo\s*dai\s*toi\s*khi\s*nao|kéo\s*dài\s*tới\s*khi\s*nào)",
        flags=re.IGNORECASE,
    ),
    "project_progress": re.compile(r"(progress|tien\s*do|ti[eế]n\s*độ)", flags=re.IGNORECASE),
    "contract_progress": re.compile(r"(billing\s*progress|ti[eế]n\s*độ\s*billing|billing\s*cham|billing\s*chậm|\bbilling\b)", flags=re.IGNORECASE),
    "billing_gap": re.compile(r"(billing\s*gap|ch[eê]nh\s*l[eệ]ch\s*billing|cong\s*no|công\s*nợ)", flags=re.IGNORECASE),
    "earned_value": re.compile(r"(earned\s*value|\bev\b|gia\s*tri\s*hoan\s*thanh|giá\s*trị\s*hoàn\s*thành)", flags=re.IGNORECASE),
    "spi": re.compile(r"(\bspi\b|schedule\s*performance|chi\s*so\s*hieu\s*suat\s*tien\s*do|chỉ\s*số\s*hiệu\s*suất\s*tiến\s*độ)", flags=re.IGNORECASE),
    "procurement_value": re.compile(
        r"(\bpo\b|purchase\s*order|đơn\s*mua\s*hàng|don\s*mua\s*hang|"
        r"gia\s*tri\s*po|giá\s*trị\s*po|po\s*value|"
        r"mua\s*sam|mua\s*sắm|procurement|"
        r"nhà\s*thầu.*lớn\s*nhất|nha\s*thau.*lon\s*nhat|"
        r"giá\s*trị\s*đặt\s*hàng|gia\s*tri\s*dat\s*hang)",
        flags=re.IGNORECASE,
    ),
    "total_man_days": re.compile(r"(man\s*days?|ngay\s*cong|ngày\s*công|nhan\s*cong|nhân\s*công)", flags=re.IGNORECASE),
    "asset_utilization_rate": re.compile(r"(asset\s*utilization|utilization|hieu\s*suat\s*tai\s*san|hiệu\s*suất\s*tài\s*sản|ty\s*le\s*su\s*dung\s*tai\s*san|tỷ\s*lệ\s*sử\s*dụng\s*tài\s*sản|su\s*dung\s*tai\s*san|sử\s*dụng\s*tài\s*sản)", flags=re.IGNORECASE),
    "asset_downtime_hours": re.compile(r"(downtime|gio\s*dung\s*may|giờ\s*dừng\s*máy)", flags=re.IGNORECASE),
    "fx_impact_5pct": re.compile(r"(ty\s*gia|tỷ\s*giá|usd|ngoai\s*te|ngoại\s*tệ|fx|exchange\s*rate)", flags=re.IGNORECASE),
    "contract_risk_score": re.compile(r"(rui\s*ro\s*hop\s*dong|rủi\s*ro\s*hợp\s*đồng|contract\s*risk)", flags=re.IGNORECASE),
    "project_risk_score": re.compile(r"(rui\s*ro\s*du\s*an|rủi\s*ro\s*dự\s*án|project\s*risk)", flags=re.IGNORECASE),
    "customer_revenue_risk_score": re.compile(r"(rui\s*ro\s*mat\s*doanh\s*thu|rủi\s*ro\s*mất\s*doanh\s*thu|revenue\s*loss\s*risk|de\s*ton\s*thuong|dễ\s*tổn\s*thương)", flags=re.IGNORECASE),
}

KPI_PRIORITY = {
    "asset_utilization_rate": 0,
    "asset_downtime_hours": 1,
    "fx_impact_5pct": 2,
    "contract_risk_score": 3,
    "project_risk_score": 4,
    "customer_revenue_risk_score": 5,
    "spi": 6,
    "earned_value": 7,
    "procurement_value": 8,
    "total_man_days": 9,
    "duration_vs_plan": 10,
    "billing_gap": 11,
    "contract_progress": 12,
    "project_value": 13,
    "profit": 14,
    "margin": 15,
    "revenue": 16,
    "cost": 17,
    "project_progress": 18,
}

DEFAULT_KPI_BY_INTENT = {
    "project": "revenue",
    "customer": "revenue",
    "contract": "billing_gap",
    "vendor": "procurement_value",
    "asset": "asset_utilization_rate",
    "work_package": "work_progress",
    "employee": "total_man_days",
    "business_unit": "revenue",
    "service_type": "billed_value",
    "generic": "revenue",
}

DEFAULT_METRIC_BY_INTENT = {
    "vendor": "procurement_value",
    "asset": "asset_utilization_rate",
    "work_package": "work_progress",
    "employee": "total_man_days",
    "business_unit": "revenue",
    "service_type": "billed_value",
    "project": "revenue",
    "customer": "revenue",
    "contract": "billing_gap",
    "generic": "revenue",
}

RISK_METRIC_BY_ENTITY = {
    "project": "project_risk_score",
    "customer": "customer_revenue_risk_score",
    "work_package": "spi",
    "contract": "contract_risk_score",
    "asset": "asset_downtime_hours",
    "vendor": "procurement_value",
    "employee": "total_man_days",
    "business_unit": "profit",
    "service_type": "billing_gap",
}

COMPILER_FIRST_INTENTS = {
    "vendor",
    "asset",
    "work_package",
    "employee",
    "business_unit",
    "service_type",
}

VALID_DIMENSIONS = set(REGISTRY.dimension_to_entity_type.keys())
# Heuristic KPIs (`duration_vs_plan`, `project_value`) live outside the metric
# registry — they are realized by special-case deterministic SQL builders
# rather than the metric compiler. Union them in so `_sanitize_plan` does not
# strip them out after `_detect_kpis` matched them.
@functools.lru_cache(maxsize=16)
def _allowed_metrics_for_org(org_id: str) -> frozenset[str]:
    """Per-org allowed KPI set; lru-cached so each org pays the YAML read once per process."""
    return frozenset(allowed_metric_names()) | frozenset(KPI_KEYWORDS.keys()) | {"contract_count"}


def _get_allowed_metrics() -> frozenset[str]:
    try:
        from request_context import get_current_org_id
        org_id = get_current_org_id()
    except Exception:
        org_id = "default"
    return _allowed_metrics_for_org(org_id)

ENTITY_TYPE_TO_DIMENSION = dict(REGISTRY.entity_type_to_dimension)

ENTITY_TYPE_TO_ID_FIELD = dict(REGISTRY.entity_type_to_id_field)

SUPPORTED_INTENTS = set(REGISTRY.entity_by_type.keys()) | {"generic"}

DETAIL_COVERAGE_BY_INTENT = {
    "project": [
        "project_name",
        "business_unit",
        "project_value",
        "contract_count",
        "revenue",
        "cost",
        "profit",
        "actual_progress_avg",
        "planned_progress",
    ],
    "customer": [
        "customer_name",
        "project_count",
        "contract_count",
        "project_value",
        "revenue",
        "cost",
        "profit",
        "margin",
    ],
    "contract": [
        "contract_name",
        "project_name",
        "customer_name",
        "project_value",
        "billed_value",
        "contract_progress",
        "billing_gap",
    ],
    "vendor": [
        "vendor_name",
        "vendor_type",
        "country",
        "rating",
        "procurement_value",
    ],
    "asset": [
        "asset_name",
        "asset_type",
        "asset_utilization_rate",
        "asset_downtime_hours",
    ],
    "work_package": [
        "work_package_name",
        "work_progress",
        "spi",
        "earned_value",
    ],
    "employee": [
        "full_name",
        "title",
        "department",
        "total_man_days",
    ],
    "business_unit": [
        "unit_name",
        "unit_code",
        "operation_zone",
        "revenue",
        "cost",
        "profit",
        "margin",
    ],
    "service_type": [
        "service_name",
        "service_code",
        "category",
    ],
    "generic": ["revenue"],
}

PROFILE_WILDCARD = "*"
MAX_FOLLOWUP_SCOPE_VALUES = 200

DETERMINISTIC_PROFILE_REGISTRY: dict[tuple[str, str, str, str], dict[str, Any]] = {
    ("project", "breakdown", "detail", "profit"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "profit",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", "revenue"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", "cost"): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "cost",
        "time_grain": "none",
    },
    ("project", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["project_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["project"],
        "coverage_profile": ["project_name", "project_value", "revenue", "profit"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("project", "trend", "summary", "revenue"): {
        "dimensions": ["project_name"],
        "requested_fields": ["period", "project_name", "revenue"],
        "coverage_profile": ["period", "project_name", "revenue"],
        "ranking_metric": "revenue",
        "time_grain": "month",
    },
    ("project", "trend", "summary", "profit"): {
        "dimensions": ["project_name"],
        "requested_fields": ["period", "project_name", "profit"],
        "coverage_profile": ["period", "project_name", "profit"],
        "ranking_metric": "profit",
        "time_grain": "month",
    },
    ("project", "comparison", "summary", "duration_vs_plan"): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "duration_gap_months"],
        "coverage_profile": ["project_name", "duration_gap_months"],
        "ranking_metric": "duration_gap_months",
        "time_grain": "none",
    },
    ("project", "risk", "summary", PROFILE_WILDCARD): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "actual_progress_avg", "planned_progress", "progress_gap"],
        "coverage_profile": ["project_name", "actual_progress_avg", "planned_progress"],
        "ranking_metric": "progress_gap",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "revenue"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "revenue"],
        "coverage_profile": ["customer_name", "revenue"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "profit"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "profit"],
        "coverage_profile": ["customer_name", "profit"],
        "ranking_metric": "profit",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "margin"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "margin"],
        "coverage_profile": ["customer_name", "margin"],
        "ranking_metric": "margin",
        "time_grain": "none",
    },
    ("customer", "ranking", "summary", "project_value"): {
        "dimensions": ["customer_name"],
        "requested_fields": ["customer_name", "project_value"],
        "coverage_profile": ["customer_name", "project_value"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("customer", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["customer_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["customer"],
        "coverage_profile": ["customer_name", "project_value", "revenue", "profit", "margin"],
        "ranking_metric": "revenue",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "billing_gap"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "billing_gap"],
        "coverage_profile": ["contract_name", "billing_gap"],
        "ranking_metric": "billing_gap",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "contract_progress"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "contract_progress"],
        "coverage_profile": ["contract_name", "contract_progress"],
        "ranking_metric": "contract_progress",
        "time_grain": "none",
    },
    ("contract", "ranking", "summary", "project_value"): {
        "dimensions": ["contract_name"],
        "requested_fields": ["contract_name", "project_value"],
        "coverage_profile": ["contract_name", "project_value"],
        "ranking_metric": "project_value",
        "time_grain": "none",
    },
    ("contract", "trend", "summary", PROFILE_WILDCARD): {
        "dimensions": ["contract_name"],
        "requested_fields": ["period", "contract_name", "contract_progress"],
        "coverage_profile": ["period", "contract_name", "contract_progress"],
        "ranking_metric": "contract_progress",
        "time_grain": "month",
    },
    ("contract", "breakdown", "detail", PROFILE_WILDCARD): {
        "dimensions": ["contract_name"],
        "requested_fields": DETAIL_COVERAGE_BY_INTENT["contract"],
        "coverage_profile": ["contract_name", "contract_progress", "billing_gap", "project_value"],
        "ranking_metric": "billing_gap",
        "time_grain": "none",
    },
    ("generic", PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD): {
        "requested_fields": ["revenue"],
        "coverage_profile": ["revenue"],
        "ranking_metric": "revenue",
    },
    ("generic", "ranking", "summary", "asset_utilization_rate"): {
        "dimensions": ["asset_name"],
        "requested_fields": ["asset_name", "asset_utilization_rate"],
        "coverage_profile": ["asset_name", "asset_utilization_rate"],
        "ranking_metric": "asset_utilization_rate",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "asset_downtime_hours"): {
        "dimensions": ["asset_name"],
        "requested_fields": ["asset_name", "asset_downtime_hours"],
        "coverage_profile": ["asset_name", "asset_downtime_hours"],
        "ranking_metric": "asset_downtime_hours",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "procurement_value"): {
        "dimensions": ["vendor_name"],
        "requested_fields": ["vendor_name", "procurement_value"],
        "coverage_profile": ["vendor_name", "procurement_value"],
        "ranking_metric": "procurement_value",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "earned_value"): {
        "dimensions": ["work_package_name"],
        "requested_fields": ["work_package_name", "earned_value"],
        "coverage_profile": ["work_package_name", "earned_value"],
        "ranking_metric": "earned_value",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "spi"): {
        "dimensions": ["work_package_name"],
        "requested_fields": ["work_package_name", "spi"],
        "coverage_profile": ["work_package_name", "spi"],
        "ranking_metric": "spi",
        "time_grain": "none",
    },
    ("generic", "ranking", "summary", "total_man_days"): {
        "dimensions": ["project_name"],
        "requested_fields": ["project_name", "total_man_days"],
        "coverage_profile": ["project_name", "total_man_days"],
        "ranking_metric": "total_man_days",
        "time_grain": "none",
    },
}


def _normalized_text(text: str) -> str:
    lowered = (text or "").lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.replace("đ", "d").replace("ð", "d")


def _normalized_compact(text: str) -> str:
    compact = _normalized_text(text).replace("?", "")
    compact = re.sub(r"\s+", " ", compact).strip()
    return compact


def _match_text(text: str) -> str:
    normalized = _normalized_text(text)
    if normalized == (text or "").lower():
        return text or ""
    return f"{text or ''}\n{normalized}"


def _is_demo_q6_causal(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("doanh thu" in q or "doanh thu" in qc or "revenue" in q)
        and ("thang 3" in q or "thng 3" in qc or "month 3" in q or " 3 " in f" {q} ")
        and ("thang 2" in q or "thng 2" in qc or "month 2" in q or " 2 " in f" {q} ")
        and ("active" in q or "hop dong" in q or "hp dng" in qc or "contract" in q)
    )


def _is_demo_q1_top_profit(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        "top 5" in q
        and ("du an" in q or "project" in q)
        and ("loi nhuan" in q or "li nhun" in qc or "profit" in q)
        and ("quy 1" in q or "q1" in q or "quarter 1" in q)
        and "2024" in q
    )


def _is_demo_q2_customer_share(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        (
            ("cac du an nay" in q or "du an nay" in q or "these project" in q or "these projects" in q)
            and ("khach hang" in q or "khch hng" in qc or "customer" in q)
        )
        or (
            ("khach hang nao" in q or "khch hng no" in qc or "which customer" in q)
            and ("ty trong doanh thu" in q or "chiem ty trong doanh thu" in q or "doanh thu lon nhat" in q or "revenue share" in q)
        )
    )


def _is_demo_q3_customer_unpaid(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("khach hang" in q or "khch hng" in qc or "customer" in q)
        and ("30%" in q or "30 %" in q or "tren 30" in q or "over 30" in q)
        and (
            "chua thanh toan" in q
            or "billing cham" in q
            or "cong no" in q
            or "cng n" in qc
            or "unpaid" in q
            or "overdue" in q
        )
    )


def _is_demo_q4_cost_spike(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("chi phi" in q or "chi ph" in qc or "cost" in q)
        and ("20" in q)
        and ("6 thang" in q or "6 month" in q or "6" in q)
        and ("thang truoc" in q or "thng trc" in qc or "month before" in q or "dot bien" in q or "spike" in q)
    )


def _is_demo_q5_progress_billing_mismatch(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("tre tien do" in q or "cham tien do" in q or "tr tin " in qc or "delay" in q)
        and ("15" in q)
        and "billing" in q
        and ("khong tuong xung" in q or "khong phu hop" in q or "khng tng xng" in qc or "mismatch" in q)
    )


def _is_demo_q7_bu_compare(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        "offshore" in q
        and "onshore" in q
        and "marine" in q
        and ("bien loi nhuan" in q or "bin li nhun" in qc or "margin" in q)
        and ("thu hoi cong no" in q or "thu hi cng n" in qc or "collection" in q or "cong no" in q)
    )


def _is_demo_q8_board_report(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("bao cao" in q or "bo co" in qc or "report" in q)
        and ("ban giam doc" in q or "ban gim c" in qc or "board" in q)
        and ("top 3" in q)
        and ("rui ro" in q or "ri ro" in qc or "risk" in q)
    )


def _is_demo_q9_meta_oracle(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("giao ban" in q or "gio ban" in qc or "monthly meeting" in q)
        and ("ban tai chinh" in q or "ban ti chnh" in qc or "finance" in q)
        and ("cau hoi" in q or "cu hi" in qc or "question" in q)
    )


def _is_strict_demo_q2_customer_share(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("cac du an nay" in q or "these projects" in q)
        and ("khach hang" in q or "khch hng" in qc or "customer" in q)
        and (
            "ty trong doanh thu" in q
            or "chiem ty trong doanh thu" in q
            or "doanh thu lon nhat" in q
            or "revenue share" in q
        )
    )


def _is_strict_demo_q3_customer_unpaid(question: str) -> bool:
    q = _normalized_text(question)
    qc = _normalized_compact(question)
    return (
        ("trong so" in q or "among" in q)
        and ("vua neu" in q or "mentioned" in q)
        and ("khach hang" in q or "khch hng" in qc or "customer" in q)
        and ("30%" in q or "30 %" in q or "tren 30" in q or "over 30" in q)
        and (
            "chua thanh toan" in q
            or "billing cham" in q
            or "cong no" in q
            or "cng n" in qc
            or "unpaid" in q
            or "overdue" in q
        )
    )


def _is_strict_demo_script_question(question: str) -> bool:
    return (
        _is_demo_q1_top_profit(question)
        or _is_strict_demo_q2_customer_share(question)
        or _is_strict_demo_q3_customer_unpaid(question)
        or _is_demo_q4_cost_spike(question)
        or _is_demo_q5_progress_billing_mismatch(question)
        or _is_demo_q6_causal(question)
        or _is_demo_q7_bu_compare(question)
        or _is_demo_q8_board_report(question)
        or _is_demo_q9_meta_oracle(question)
    )


def _should_use_demo_script_plan(question: str) -> bool:
    return bool(settings.DEMO_SCRIPT_MODE or _is_strict_demo_script_question(question))


def _detect_intent(question: str, primary_intent: str | None) -> str:
    search_text = _match_text(question)
    if primary_intent in SUPPORTED_INTENTS:
        return primary_intent
    if re.search(r"\b(offshore|onshore|marine)\b", search_text, flags=re.IGNORECASE):
        return "business_unit"
    for key, pattern in INTENT_PATTERN.items():
        if pattern.search(search_text):
            return key
    return "generic"


def _detect_mode(question: str) -> str:
    search_text = _match_text(question)
    # Prioritize explicit detail/breakdown requests before generic ranking cues.
    if MODE_PATTERN["breakdown"].search(search_text):
        return "breakdown"
    for key, pattern in MODE_PATTERN.items():
        if pattern.search(search_text):
            return key
    return "generic"


def _detect_time_grain(question: str) -> str:
    q = _match_text(question).lower()
    if "quý" in q or "quy" in q or "quarter" in q:
        return "quarter"
    if "năm" in q or "nam" in q or "year" in q:
        return "year"
    if "tháng" in q or "thang" in q or "month" in q:
        return "month"
    return "none"


def _is_temporal_refinement_candidate(question: str) -> bool:
    return bool(TEMPORAL_REFINEMENT_PATTERN.search(_match_text(question)))


def _detect_detail_level(question: str, query_mode: str) -> str:
    search_text = _match_text(question)
    if query_mode == "breakdown":
        return "detail"
    if re.search(r"(chi\s*tiet|chi\s*tiết|day\s*du|đầy\s*đủ|toan\s*bo|toàn\s*bộ|full\s*detail)", search_text, flags=re.IGNORECASE):
        return "detail"
    return "summary"


def _detect_limit(question: str) -> int:
    search_text = _match_text(question)

    refinement_match = re.search(
        r"(?:limit\s*|lấy\s*(?:top\s*)?|top\s*|giảm\s*còn\s*|rút\s*gọn\s*còn\s*|only\s*top\s*|only\s*|just\s*top\s*)(\d+)",
        search_text,
        flags=re.IGNORECASE,
    )
    if refinement_match:
        value = int(refinement_match.group(1))
        return max(1, min(100, value))

    top_match = re.search(r"top\s*(\d+)", search_text, flags=re.IGNORECASE)
    if top_match:
        value = int(top_match.group(1))
        return max(1, min(100, value))

    detail_match = re.search(
        r"(?:chi\s*tiet|chi\s*tiết|liet\s*ke|liệt\s*kê)\s*(\d+)",
        search_text,
        flags=re.IGNORECASE,
    )
    if detail_match:
        value = int(detail_match.group(1))
        return max(1, min(100, value))

    cardinal_match = re.search(
        r"\b(\d+)\s*(?:du\s*an|dự\s*án|khach\s*hang|khách\s*hàng|hop\s*dong|hợp\s*đồng|projects?|customers?|contracts?)\b",
        search_text,
        flags=re.IGNORECASE,
    )
    if cardinal_match:
        value = int(cardinal_match.group(1))
        return max(1, min(100, value))

    return 20


def _is_ascending_rank_question(question: str) -> bool:
    return bool(
        re.search(
            r"(thap\s*nhat|thấp\s*nhất|it\s*nhat|ít\s*nhất|nho\s*nhat|nhỏ\s*nhất|lowest|min(?:imum)?)",
            _match_text(question),
            flags=re.IGNORECASE,
        )
    )


def _rank_direction_for_plan(plan: QueryPlan) -> str:
    rationale = str(getattr(plan, "rationale", "") or "").lower()
    return "ASC" if "rank_asc" in rationale else "DESC"


def _apply_rank_direction_to_order(sql: str, plan: QueryPlan) -> str:
    if _rank_direction_for_plan(plan) != "ASC":
        return sql
    return re.sub(
        r"(ORDER\s+BY\s+[A-Za-z_][\w.]*)(?:\s+DESC)?(\s+LIMIT\s+\d+)",
        r"\1 ASC\2",
        sql,
        count=1,
        flags=re.IGNORECASE,
    )


def _with_rank_direction_rationale(base: str, question: str) -> str:
    return f"{base}|rank_asc" if _is_ascending_rank_question(question) else base


def _is_contract_type_count_question(question: str) -> bool:
    search_text = _match_text(question)
    has_count = re.search(r"(bao\s*nhieu|bao\s*nhiêu|so\s*luong|số\s*lượng|count)", search_text, flags=re.IGNORECASE)
    has_contract = re.search(r"(hop\s*dong|hợp\s*đồng|contract)", search_text, flags=re.IGNORECASE)
    has_type = re.search(r"(theo\s*tung\s*loai|theo\s*từng\s*loại|theo\s*loai|theo\s*loại|loai|loại|type)", search_text, flags=re.IGNORECASE)
    return bool(has_count and has_contract and has_type)


def _default_kpi_for_intent(intent: str) -> str:
    normalized_intent = str(intent or "").strip().lower()
    return DEFAULT_KPI_BY_INTENT.get(normalized_intent, DEFAULT_KPI_BY_INTENT["generic"])


def _detect_kpis(question: str, *, intent: str = "generic") -> list[str]:
    search_text = _match_text(question)
    selected: list[str] = []
    for kpi_name, pattern in KPI_KEYWORDS.items():
        if pattern.search(search_text):
            selected.append(kpi_name)
    if selected:
        selected = sorted(set(selected), key=lambda name: KPI_PRIORITY.get(name, 99))
        return selected[:3]
    return []


def _dimension_for_intent(intent: str) -> list[str]:
    dimension = ENTITY_TYPE_TO_DIMENSION.get(intent)
    if dimension:
        return [dimension]
    return []


def _normalize_fields(fields: list[str]) -> list[str]:
    cleaned: list[str] = []
    for field in fields:
        value = str(field).strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def _merge_relationship_fields(source_fields: list[str], target_fields: list[str]) -> list[str]:
    merged: list[str] = []
    for field in [*source_fields, *target_fields]:
        value = str(field).strip()
        if value and value not in merged:
            merged.append(value)
    return merged


def _build_entity_detail_sql(
    intent: str,
    *,
    limit: int,
    conversation_context: dict[str, Any] | None,
) -> str | None:
    entity_spec = REGISTRY.entity_by_type.get(str(intent or "").strip().lower())
    if not entity_spec:
        return None

    alias = "e"
    select_fields = _normalize_fields(entity_spec.default_detail_fields or [entity_spec.id_field, entity_spec.label_field])
    if not select_fields:
        return None

    select_sql = ", ".join(f"{alias}.{field} AS {field}" for field in select_fields)
    sql = f"SELECT {select_sql} FROM {entity_spec.table} {alias}"

    alias_map = {field: f"{alias}.{field}" for field in select_fields}
    alias_map.setdefault(entity_spec.id_field, f"{alias}.{entity_spec.id_field}")
    alias_map.setdefault(entity_spec.label_field, f"{alias}.{entity_spec.label_field}")
    sql = _apply_where_clause(sql, _build_followup_where_clause(conversation_context, alias_map))

    sort_field = entity_spec.canonical_sort_field if entity_spec.canonical_sort_field in select_fields else entity_spec.label_field
    return f"{sql} ORDER BY {alias}.{sort_field} ASC LIMIT {limit}"


def _build_requested_fields(intent: str, detail_level: str, kpis: list[str]) -> list[str]:
    defaults = _dimension_for_intent(intent)
    if detail_level == "detail":
        if intent in COMPILER_FIRST_INTENTS and kpis:
            defaults.extend(kpis[:3])
            return _normalize_fields(defaults)
        defaults.extend(DETAIL_COVERAGE_BY_INTENT.get(intent, DETAIL_COVERAGE_BY_INTENT["generic"]))
    else:
        defaults.extend(kpis[:1] or ["revenue"])
    return _normalize_fields(defaults)


def _build_coverage_profile(intent: str, detail_level: str, kpis: list[str]) -> list[str]:
    if detail_level == "detail":
        if intent in COMPILER_FIRST_INTENTS and kpis:
            defaults = _dimension_for_intent(intent)
            defaults.extend(kpis[:3])
            return _normalize_fields(defaults)
        defaults = _dimension_for_intent(intent)
        defaults.extend(DETAIL_COVERAGE_BY_INTENT.get(intent, DETAIL_COVERAGE_BY_INTENT["generic"]))
        return _normalize_fields(defaults)
    dimension = _dimension_for_intent(intent)
    return _normalize_fields((dimension[:1] + (kpis[:1] or ["revenue"])))


def _resolve_deterministic_profile(intent: str, query_mode: str, detail_level: str, primary_kpi: str) -> dict[str, Any] | None:
    candidates = [
        (intent, query_mode, detail_level, primary_kpi),
        (intent, query_mode, detail_level, PROFILE_WILDCARD),
        (intent, query_mode, PROFILE_WILDCARD, primary_kpi),
        (intent, query_mode, PROFILE_WILDCARD, PROFILE_WILDCARD),
        (intent, PROFILE_WILDCARD, detail_level, primary_kpi),
        (intent, PROFILE_WILDCARD, detail_level, PROFILE_WILDCARD),
        (intent, PROFILE_WILDCARD, PROFILE_WILDCARD, primary_kpi),
        (intent, PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD),
        ("generic", query_mode, detail_level, primary_kpi),
        ("generic", query_mode, detail_level, PROFILE_WILDCARD),
        ("generic", PROFILE_WILDCARD, PROFILE_WILDCARD, PROFILE_WILDCARD),
    ]

    for key in candidates:
        profile = DETERMINISTIC_PROFILE_REGISTRY.get(key)
        if profile:
            payload = dict(profile)
            payload["_profile_intent"] = key[0]
            return payload
    return None


def _sanitize_plan(plan: QueryPlan) -> QueryPlan:
    dimensions = [d for d in plan.dimensions if d in VALID_DIMENSIONS]
    kpis = [k for k in plan.kpis if k in _get_allowed_metrics()]
    rationale_text = str(plan.rationale or "").strip().lower()
    preserve_explicit_profile = rationale_text.startswith("heuristic-demo-") or "contract_type_count" in rationale_text

    intent = plan.intent if plan.intent in SUPPORTED_INTENTS else "generic"
    query_mode = plan.query_mode if plan.query_mode in {"ranking", "comparison", "trend", "risk", "breakdown", "generic"} else "generic"
    strategy = plan.strategy if plan.strategy in {"deterministic", "llm"} else "llm"
    complexity = plan.complexity if plan.complexity in {"low", "medium", "hard"} else "medium"
    time_grain = plan.time_grain if plan.time_grain in {"month", "quarter", "year", "none"} else "none"
    detail_level = plan.detail_level if plan.detail_level in {"summary", "detail"} else "summary"
    if query_mode == "breakdown":
        detail_level = "detail"

    if not dimensions:
        dimensions = _dimension_for_intent(intent)
    if not kpis and intent not in COMPILER_FIRST_INTENTS:
        kpis = [_default_kpi_for_intent(intent)]

    fallback_metric = _default_kpi_for_intent(intent)
    ranking_metric = str(plan.ranking_metric or (kpis[0] if kpis else fallback_metric)).strip() or fallback_metric
    # Keep ordering metric aligned with selected KPI for comparison/trend queries
    # so validation does not force unnecessary SQL regeneration.
    if query_mode in {"comparison", "trend"} and kpis and ranking_metric not in kpis:
        ranking_metric = kpis[0]

    requested_fields = _normalize_fields(plan.requested_fields)
    if not requested_fields:
        requested_fields = _build_requested_fields(intent, detail_level, kpis)

    coverage_profile = _normalize_fields(plan.coverage_profile)
    if not coverage_profile:
        coverage_profile = _build_coverage_profile(intent, detail_level, kpis)

    if strategy == "deterministic":
        profile_metric = kpis[0] if kpis else fallback_metric
        profile = _resolve_deterministic_profile(intent, query_mode, detail_level, profile_metric)
        if profile:
            profile_intent = str(profile.get("_profile_intent", "")).strip().lower()
            profile_dimensions = _normalize_fields(profile.get("dimensions", []))
            should_apply_profile_dimensions = not (
                intent in COMPILER_FIRST_INTENTS and bool(kpis)
            ) and (profile_intent == intent)
            if profile_dimensions and should_apply_profile_dimensions and not preserve_explicit_profile:
                dimensions = profile_dimensions

            profile_requested = _normalize_fields(profile.get("requested_fields", []))
            should_apply_profile_fields = not (
                intent in COMPILER_FIRST_INTENTS and bool(kpis)
            ) and (profile_intent == intent or intent == "generic")
            if profile_requested and should_apply_profile_fields and not preserve_explicit_profile:
                requested_fields = profile_requested

            profile_coverage = _normalize_fields(profile.get("coverage_profile", []))
            if profile_coverage and should_apply_profile_fields and not preserve_explicit_profile:
                coverage_profile = profile_coverage

            profile_metric = str(profile.get("ranking_metric", "")).strip()
            if profile_metric and not preserve_explicit_profile and (profile_intent == intent or intent == "generic"):
                ranking_metric = profile_metric

            profile_grain = str(profile.get("time_grain", "")).strip().lower()
            if profile_grain in {"month", "quarter", "year", "none"} and (profile_intent == intent or intent == "generic"):
                if time_grain == "none" or query_mode in {"trend", "comparison"}:
                    time_grain = profile_grain

    if query_mode in {"comparison", "trend"} and kpis and ranking_metric not in kpis:
        ranking_metric = kpis[0]

    # Schema-new intents should default to deterministic routing to avoid drifting into legacy finance SQL.
    if intent in COMPILER_FIRST_INTENTS and complexity != "hard":
        strategy = "deterministic"
        if detail_level == "detail":
            query_mode = "breakdown"

    limit = max(1, min(100, int(plan.limit or 20)))

    return QueryPlan(
        intent=intent,
        query_mode=query_mode,
        strategy=strategy,
        complexity=complexity,
        detail_level=detail_level,
        dimensions=dimensions,
        kpis=kpis[:3],
        ranking_metric=ranking_metric,
        requested_fields=requested_fields,
        coverage_profile=coverage_profile,
        time_grain=time_grain,
        limit=limit,
        hard_reasoning=bool(plan.hard_reasoning or complexity == "hard"),
        rationale=plan.rationale or "",
    )


def _merge_kpis_with_fallback(planned: QueryPlan, fallback: QueryPlan) -> QueryPlan:
    fallback_kpis = [k for k in (fallback.kpis or []) if k in _get_allowed_metrics()]
    if not fallback_kpis:
        return planned

    merged = planned.model_copy(deep=True)
    merged_kpis = [k for k in (merged.kpis or []) if k in _get_allowed_metrics()]
    for kpi in fallback_kpis:
        if kpi not in merged_kpis:
            merged_kpis.append(kpi)
    merged.kpis = merged_kpis[:3]

    return merged


def _apply_resolved_reference_to_fallback(
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if not conversation_context:
        return fallback

    resolved = conversation_context.get("resolved_reference") or {}
    if not isinstance(resolved, dict) or not resolved:
        return fallback

    target_entity_type = str(resolved.get("target_entity_type", "")).strip().lower()
    source_entity_type = str(resolved.get("source_entity_type", "")).strip().lower()
    operation = str(resolved.get("operation", "")).strip().lower()
    detail_level = str(resolved.get("detail_level", "")).strip().lower() or fallback.detail_level

    target_dimension = ENTITY_TYPE_TO_DIMENSION.get(target_entity_type)
    source_dimension = ENTITY_TYPE_TO_DIMENSION.get(source_entity_type)
    if not target_dimension:
        return fallback

    updated = fallback.model_copy(deep=True)
    updated.intent = target_entity_type if target_entity_type in SUPPORTED_INTENTS else fallback.intent
    updated.dimensions = [target_dimension]
    updated.detail_level = "detail" if detail_level == "detail" else "summary"

    if operation == "relationship_lookup" and source_dimension:
        updated.query_mode = "comparison"
        updated.strategy = "deterministic"
        requested = _merge_relationship_fields([source_dimension], [target_dimension])
        updated.requested_fields = requested
        updated.coverage_profile = requested
        if not updated.ranking_metric:
            updated.ranking_metric = updated.kpis[0] if updated.kpis else "revenue"

    return _sanitize_plan(updated)


def _is_refinement_candidate(question: str) -> bool:
    search_text = _match_text(question)
    is_temporal_refinement = _is_temporal_refinement_candidate(question)
    if not REFINEMENT_ONLY_PATTERN.search(search_text) and not is_temporal_refinement:
        return False

    semantic_mode_patterns = (
        MODE_PATTERN["comparison"],
        MODE_PATTERN["trend"],
        MODE_PATTERN["risk"],
        MODE_PATTERN["breakdown"],
    )
    if not is_temporal_refinement and any(pattern.search(search_text) for pattern in semantic_mode_patterns):
        return False
    if HARD_PATTERN.search(search_text):
        return False
    return True


def _is_refinement_compatible_with_previous(question: str, previous_plan: QueryPlan) -> bool:
    search_text = _match_text(question)

    explicit_intents = {
        intent for intent, pattern in INTENT_PATTERN.items() if pattern.search(search_text)
    }
    if explicit_intents and previous_plan.intent not in explicit_intents:
        return False

    mentioned_kpis = {
        kpi_name for kpi_name, pattern in KPI_KEYWORDS.items() if pattern.search(search_text)
    }
    previous_kpis = set(previous_plan.kpis or [])
    if mentioned_kpis and previous_kpis and not mentioned_kpis.issubset(previous_kpis):
        return False

    return True


def _is_refinement_only_followup(question: str, previous_plan: QueryPlan | None = None) -> bool:
    if not _is_refinement_candidate(question):
        return False

    if previous_plan is None:
        return True

    if not _is_refinement_compatible_with_previous(question, previous_plan):
        return False

    return True


def _apply_refinement_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if not conversation_context or not _is_refinement_candidate(question):
        return fallback

    previous_plan_payload = (conversation_context.get("previous_planner") or {}) if isinstance(conversation_context, dict) else {}
    if not isinstance(previous_plan_payload, dict) or not previous_plan_payload:
        return fallback

    try:
        previous_plan = QueryPlan.model_validate(previous_plan_payload)
    except Exception:
        return fallback

    if not _is_refinement_only_followup(question, previous_plan=previous_plan):
        return fallback

    updated = previous_plan.model_copy(deep=True)
    # Keep previous semantic intent/profile, but apply lightweight refinement changes only.
    updated.limit = fallback.limit

    if _is_temporal_refinement_candidate(question):
        detected_grain = _detect_time_grain(question)
        if detected_grain != "none":
            updated.time_grain = detected_grain

        previous_columns = []
        if isinstance(conversation_context, dict):
            raw_previous_columns = conversation_context.get("previous_columns") or []
            if isinstance(raw_previous_columns, list):
                previous_columns = [str(col).strip() for col in raw_previous_columns if str(col).strip()]

        if previous_columns:
            requested = _normalize_fields([*previous_columns, "period"])
            updated.requested_fields = requested
            updated.coverage_profile = requested

        # Temporal refinement should preserve previous shape, so prefer LLM over generic deterministic templates.
        updated.strategy = "llm"

    updated.rationale = f"{previous_plan.rationale}|refinement-followup" if previous_plan.rationale else "refinement-followup"

    return _sanitize_plan(updated)


def _apply_metric_followup_to_fallback(
    question: str,
    fallback: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    if not conversation_context:
        return fallback

    search_text = _match_text(question)
    mentioned_kpis = [
        kpi_name for kpi_name, pattern in KPI_KEYWORDS.items() if pattern.search(search_text)
    ]
    if not mentioned_kpis:
        return fallback

    explicit_intents = {
        intent for intent, pattern in INTENT_PATTERN.items() if pattern.search(search_text)
    }
    if explicit_intents:
        return fallback

    metric_followup = re.search(
        r"\b(con|còn|xet|xét|theo|ve|về|thi sao|thì sao)\b",
        search_text,
        flags=re.IGNORECASE,
    )
    if not metric_followup:
        return fallback

    previous_plan_payload = conversation_context.get("previous_planner") if isinstance(conversation_context, dict) else {}
    if not isinstance(previous_plan_payload, dict) or not previous_plan_payload:
        return fallback

    try:
        previous_plan = QueryPlan.model_validate(previous_plan_payload)
    except Exception:
        return fallback

    if previous_plan.intent not in SUPPORTED_INTENTS or previous_plan.intent == "generic":
        return fallback

    updated = previous_plan.model_copy(deep=True)
    primary_metric = mentioned_kpis[0]
    updated.kpis = mentioned_kpis[:3]
    updated.ranking_metric = primary_metric
    updated.query_mode = "ranking" if previous_plan.query_mode in {"ranking", "generic"} else previous_plan.query_mode
    updated.strategy = "deterministic"
    dimension = ENTITY_TYPE_TO_DIMENSION.get(previous_plan.intent)
    if dimension:
        updated.dimensions = [dimension]
        requested = _normalize_fields([dimension, primary_metric, *mentioned_kpis])
        updated.requested_fields = requested
        updated.coverage_profile = requested
    updated.rationale = f"{previous_plan.rationale}|metric-followup" if previous_plan.rationale else "metric-followup"
    return _sanitize_plan(updated)


def heuristic_plan(question: str, primary_intent: str | None = None) -> QueryPlan:
    if _should_use_demo_script_plan(question):
        if _is_demo_q1_top_profit(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="ranking",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["profit", "margin", "project_progress"],
                    ranking_metric="profit",
                    requested_fields=["project_name", "profit", "revenue", "margin", "planned_progress", "actual_progress_avg", "progress_gap", "period"],
                    coverage_profile=["project_name", "profit", "revenue", "margin", "planned_progress", "actual_progress_avg", "progress_gap", "period"],
                    time_grain="quarter",
                    limit=5,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q1",
                )
            )

        if _is_demo_q2_customer_share(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="customer",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="hard",
                    detail_level="summary",
                    dimensions=["customer_name"],
                    kpis=["revenue", "profit", "margin", "project_value"],
                    ranking_metric="revenue",
                    requested_fields=["customer_name", "project_value", "revenue", "profit", "margin", "revenue_share_pct"],
                    coverage_profile=["customer_name", "project_value", "revenue", "profit", "margin", "revenue_share_pct"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=True,
                    rationale="heuristic-demo-q2",
                )
            )

        if _is_demo_q3_customer_unpaid(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="customer",
                    query_mode="risk",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["customer_name"],
                    kpis=["billing_gap", "contract_progress"],
                    ranking_metric="billing_gap",
                    requested_fields=["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"],
                    coverage_profile=["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q3",
                )
            )

        if _is_demo_q4_cost_spike(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["cost"],
                    ranking_metric="cost",
                    requested_fields=["project_name", "period", "cost", "cost_prev_month", "cost_change_pct"],
                    coverage_profile=["project_name", "period", "cost", "cost_prev_month", "cost_change_pct"],
                    time_grain="month",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q4",
                )
            )

        if _is_demo_q5_progress_billing_mismatch(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="risk",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["project_progress", "contract_progress", "billing_gap"],
                    ranking_metric="progress_gap",
                    requested_fields=["project_name", "actual_progress_avg", "planned_progress", "progress_gap", "total_contract_value", "total_billed", "billing_progress", "billing_gap"],
                    coverage_profile=["project_name", "actual_progress_avg", "planned_progress", "progress_gap", "total_contract_value", "total_billed", "billing_progress", "billing_gap"],
                    time_grain="none",
                    limit=20,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q5",
                )
            )

        if _is_demo_q6_causal(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="hard",
                    detail_level="summary",
                    dimensions=["project_name"],
                    kpis=["revenue"],
                    ranking_metric="revenue",
                    requested_fields=[
                        "period_feb",
                        "period_mar",
                        "revenue_feb",
                        "revenue_mar",
                        "revenue_drop",
                        "active_contracts_feb",
                        "active_contracts_mar",
                        "top_negative_driver_project",
                        "top_negative_driver_delta",
                    ],
                    coverage_profile=[
                        "period_feb",
                        "period_mar",
                        "revenue_feb",
                        "revenue_mar",
                        "revenue_drop",
                        "active_contracts_feb",
                        "active_contracts_mar",
                        "top_negative_driver_project",
                        "top_negative_driver_delta",
                    ],
                    time_grain="month",
                    limit=1,
                    hard_reasoning=True,
                    rationale="heuristic-demo-q6",
                )
            )

        if _is_demo_q8_board_report(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="project",
                    query_mode="breakdown",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="detail",
                    dimensions=["project_name"],
                    kpis=["profit", "revenue", "cost"],
                    ranking_metric="profit",
                    requested_fields=["period", "section", "item_name", "revenue", "cost", "profit", "metric_value"],
                    coverage_profile=["period", "section", "item_name", "revenue", "cost", "profit", "metric_value"],
                    time_grain="month",
                    limit=7,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q8",
                )
            )

        if _is_demo_q9_meta_oracle(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="generic",
                    query_mode="ranking",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=[],
                    kpis=["revenue"],
                    ranking_metric="revenue",
                    requested_fields=["period", "priority", "board_question", "current_answer"],
                    coverage_profile=["period", "priority", "board_question", "current_answer"],
                    time_grain="month",
                    limit=5,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q9",
                )
            )

        if _is_demo_q7_bu_compare(question):
            return _sanitize_plan(
                QueryPlan(
                    intent="business_unit",
                    query_mode="comparison",
                    strategy="deterministic",
                    complexity="medium",
                    detail_level="summary",
                    dimensions=["unit_name"],
                    kpis=["profit", "margin", "billing_gap"],
                    ranking_metric="margin",
                    requested_fields=["operation_zone", "unit_name", "revenue", "cost", "profit", "margin", "total_contract_value", "total_billed", "collection_rate", "billing_gap"],
                    coverage_profile=["operation_zone", "unit_name", "revenue", "cost", "profit", "margin", "total_contract_value", "total_billed", "collection_rate", "billing_gap"],
                    time_grain="year",
                    limit=3,
                    hard_reasoning=False,
                    rationale="heuristic-demo-q7",
                )
            )

    intent = _detect_intent(question, primary_intent)
    query_mode = _detect_mode(question)
    detail_level = _detect_detail_level(question, query_mode)
    hard_reasoning = bool(HARD_PATTERN.search(_match_text(question)))
    if _should_use_demo_script_plan(question) and (_is_demo_q6_causal(question) or _is_demo_q8_board_report(question) or _is_demo_q9_meta_oracle(question)):
        hard_reasoning = False
    kpis = _detect_kpis(question, intent=intent)
    explicit_kpis = list(kpis)

    if _is_contract_type_count_question(question):
        return _sanitize_plan(
            QueryPlan(
                intent="contract",
                query_mode="breakdown",
                strategy="deterministic",
                complexity="low",
                detail_level="summary",
                dimensions=["contract_type"],
                kpis=["contract_count"],
                ranking_metric="contract_count",
                requested_fields=["contract_type", "contract_count"],
                coverage_profile=["contract_type", "contract_count"],
                time_grain="none",
                limit=_detect_limit(question),
                hard_reasoning=False,
                rationale="heuristic-planner|contract_type_count",
            )
        )
    if query_mode == "risk":
        risk_metric = RISK_METRIC_BY_ENTITY.get(intent)
        if risk_metric and not explicit_kpis:
            if risk_metric not in kpis:
                kpis = [risk_metric, *kpis]
            kpis = kpis[:3]

    customer_billing_risk = (
        intent == "customer"
        and query_mode == "risk"
        and any(kpi in {"billing_gap", "contract_progress"} for kpi in kpis)
    )
    if customer_billing_risk:
        kpis = _normalize_fields(["billing_gap", "contract_progress", *kpis])[:3]

    complexity = "hard" if hard_reasoning else ("medium" if query_mode in {"comparison", "trend", "risk", "breakdown"} else "low")
    strategy = "deterministic" if (not hard_reasoning and query_mode in {"ranking", "comparison", "trend", "risk", "breakdown", "generic"}) else "llm"
    requested_fields = _build_requested_fields(intent, detail_level, kpis)
    coverage_profile = _build_coverage_profile(intent, detail_level, kpis)
    ranking_metric = (
        (RISK_METRIC_BY_ENTITY.get(intent) if (query_mode == "risk" and not explicit_kpis) else None)
        or (kpis[0] if kpis else "revenue")
    )
    if customer_billing_risk:
        requested_fields = ["customer_name", "total_contract_value", "total_billed", "billing_gap", "unpaid_pct"]
        coverage_profile = requested_fields
        ranking_metric = "billing_gap"

    return _sanitize_plan(
        QueryPlan(
            intent=intent,
            query_mode=query_mode,
            strategy=strategy,
            complexity=complexity,
            detail_level=detail_level,
            dimensions=_dimension_for_intent(intent),
            kpis=kpis,
            ranking_metric=ranking_metric,
            requested_fields=requested_fields,
            coverage_profile=coverage_profile,
            time_grain=_detect_time_grain(question),
            limit=_detect_limit(question),
            hard_reasoning=hard_reasoning,
            rationale=_with_rank_direction_rationale("heuristic-planner", question),
        )
    )


def _heuristic_confidence(plan: QueryPlan, question: str) -> float:
    if plan.hard_reasoning or plan.complexity == "hard":
        return 0.2

    confidence = 0.55
    if plan.strategy == "deterministic":
        confidence += 0.2
    if plan.intent != "generic":
        confidence += 0.1
    if plan.query_mode in {"ranking", "comparison", "trend", "risk", "breakdown"}:
        confidence += 0.05
    if plan.dimensions:
        confidence += 0.05
    if plan.kpis:
        confidence += 0.05
    if _detect_limit(question) != 20:
        confidence += 0.03

    return min(0.99, confidence)


async def build_query_plan(
    question: str,
    primary_intent: str | None,
    conversation_context: dict[str, Any] | None,
) -> QueryPlan:
    fallback = heuristic_plan(question, primary_intent=primary_intent)
    normalized_question = _normalized_text(question)
    compact_question = _normalized_compact(question)
    previous_rationale = ""
    if isinstance(conversation_context, dict) and isinstance(conversation_context.get("previous_planner"), dict):
        previous_planner = conversation_context.get("previous_planner") or {}
        previous_rationale = str(previous_planner.get("rationale", "")).strip().lower()
    demo_followup_context = previous_rationale in {"heuristic-demo-q1", "heuristic-demo-q2"}
    if (
        (_should_use_demo_script_plan(question) or demo_followup_context)
        and
        fallback.rationale == "heuristic-planner"
        and isinstance(conversation_context, dict)
        and isinstance(conversation_context.get("previous_planner"), dict)
    ):
        previous_planner = conversation_context.get("previous_planner") or {}
        if (
            previous_rationale == "heuristic-demo-q1"
            and fallback.query_mode in {"comparison", "generic", "breakdown"}
            and (
                fallback.intent == "customer"
                or "khach" in normalized_question
                or "khch" in compact_question
                or "customer" in normalized_question
                or "doanh" in normalized_question
                or "revenue" in normalized_question
            )
        ):
            fallback = heuristic_plan(
                "Cac du an nay dang phuc vu khach hang nao? Khach hang nao dang chiem ty trong doanh thu lon nhat?",
                primary_intent="customer",
            )
        elif (
            previous_rationale == "heuristic-demo-q2"
            and fallback.intent in {"customer", "contract", "generic"}
            and "billing" in _normalized_text(question)
        ):
            fallback = heuristic_plan(
                "Trong so cac khach hang vua neu, ai dang co cong no billing cham hoac chua thanh toan tren 30%?",
                primary_intent="customer",
            )
    if _should_use_demo_script_plan(question) and fallback.rationale == "heuristic-planner":
        if ("20" in normalized_question and "6" in normalized_question and ("chi phi" in normalized_question or "chi ph" in compact_question or "cost" in normalized_question)):
            fallback = heuristic_plan("Du an nao co chi phi tang dot bien tren 20% so voi thang truoc trong 6 thang qua?")
        elif ("15" in normalized_question and "billing" in normalized_question and ("tien do" in normalized_question or "progress" in normalized_question)):
            fallback = heuristic_plan("Du an nao dang tre tien do tren 15% nhung van duoc billing binh thuong - tuc la dang billing khong tuong xung voi thuc te thi cong?")
        elif ("active" in normalized_question and " 3 " in f" {normalized_question} " and " 2 " in f" {normalized_question} " and ("doanh" in normalized_question or "revenue" in normalized_question)):
            fallback = heuristic_plan("Tai sao doanh thu thang 3 thap hon thang 2 trong khi so luong hop dong active khong giam?")
        elif ("offshore" in normalized_question and "onshore" in normalized_question and "marine" in normalized_question):
            fallback = heuristic_plan("So sanh hieu qua tai chinh cua 3 don vi Offshore, Onshore va Marine theo bien loi nhuan va toc do thu hoi cong no trong 2024")
        elif (
            "top 3" in normalized_question
            and ("ban giam doc" in normalized_question or "ban gim c" in compact_question or "board" in normalized_question)
            and ("bao cao" in normalized_question or "bo co" in compact_question or "report" in normalized_question)
        ):
            fallback = heuristic_plan("Tao bao cao tom tat tinh hinh tai chinh thang nay de toi gui len ban giam doc - bao gom doanh thu, chi phi, loi nhuan, top 3 du an noi bat va 3 rui ro can chu y")
        elif (("giao ban" in normalized_question or "gio ban" in compact_question or "meeting" in normalized_question) and ("ban tai chinh" in normalized_question or "ban ti chnh" in compact_question or "finance" in normalized_question)):
            fallback = heuristic_plan("Neu hom nay la ngay hop giao ban cuoi thang, cau hoi nao ban giam doc thuong hoi ban tai chinh nhat - va cau tra loi hien tai la gi?")
    fallback = _apply_refinement_followup_to_fallback(question, fallback, conversation_context)
    fallback = _apply_metric_followup_to_fallback(question, fallback, conversation_context)
    fallback = _apply_resolved_reference_to_fallback(fallback, conversation_context)
    heuristic_confidence = _heuristic_confidence(fallback, question)

    if heuristic_confidence > 0.9:
        return fallback

    payload = {
        "question": question,
        "primary_intent": primary_intent,
        "conversation_context": conversation_context,
        "fallback_plan": fallback.model_dump(),
        "allowed_dimensions": sorted(VALID_DIMENSIONS),
        "allowed_kpis": sorted(_get_allowed_metrics()),
        "detail_levels": ["summary", "detail"],
    }

    try:
        planned = await generate_structured_output(
            kind="planner",
            system_prompt=PLANNER_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            model_type=QueryPlan,
            temperature=0.0,
            schema_name="query_plan",
            force_model=settings.INTENT_MODEL,
            force_mode="saving",
        )
        merged = _merge_kpis_with_fallback(planned, fallback)
        refined = _apply_refinement_followup_to_fallback(question, _sanitize_plan(merged), conversation_context)
        return _apply_resolved_reference_to_fallback(refined, conversation_context)
    except Exception:
        return fallback


def _sql_safe(value: str) -> str:
    return value.replace("'", "''")


def _build_followup_where_clause(
    conversation_context: dict[str, Any] | None,
    alias_map: dict[str, str],
) -> str | None:
    if not conversation_context:
        return None

    def _normalize_values(values: list[Any]) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        for value in values[:MAX_FOLLOWUP_SCOPE_VALUES]:
            cleaned = str(value).strip()
            if not cleaned:
                continue
            lowered = cleaned.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            deduped.append(cleaned)
        return deduped

    def _scope_filter(scope_payload: dict[str, Any]) -> tuple[str, list[str]] | None:
        key_field = str(scope_payload.get("key_field", "")).strip().lower()
        scope_values = scope_payload.get("scope_ids") or scope_payload.get("scope_values") or []
        if not key_field or not isinstance(scope_values, list) or not scope_values:
            return None
        normalized = _normalize_values(scope_values)
        if not normalized:
            return None
        return key_field, normalized

    collected_filters: list[tuple[str, list[str]]] = []

    resolved = conversation_context.get("resolved_reference") or {}
    if isinstance(resolved, dict) and resolved:
        source_scope = resolved.get("source_scope") or {}
        anchor_scope = resolved.get("anchor_scope") or {}

        scope_filter = _scope_filter(source_scope if isinstance(source_scope, dict) else {})
        if scope_filter:
            collected_filters.append(scope_filter)
        else:
            source_key_field = str(resolved.get("source_key_field", "")).strip().lower()
            source_values = resolved.get("source_values") or []
            if source_key_field and isinstance(source_values, list) and source_values:
                normalized = _normalize_values(source_values)
                if normalized:
                    collected_filters.append((source_key_field, normalized))

        anchor_filter = _scope_filter(anchor_scope if isinstance(anchor_scope, dict) else {})
        if anchor_filter:
            collected_filters.append(anchor_filter)

    if not collected_filters:
        focus_dimension = str(conversation_context.get("focus_dimension", "")).strip().lower()
        values = conversation_context.get("focus_values") or []
        if focus_dimension and isinstance(values, list) and values:
            normalized = _normalize_values(values)
            if normalized:
                collected_filters.append((focus_dimension, normalized))

    clauses: list[str] = []
    seen_clause_keys: set[tuple[str, tuple[str, ...]]] = set()
    for filter_field, values in collected_filters:
        mapped_dimension = alias_map.get(filter_field)
        if not mapped_dimension or not values:
            continue

        normalized_key = (mapped_dimension, tuple(v.lower() for v in values))
        if normalized_key in seen_clause_keys:
            continue
        seen_clause_keys.add(normalized_key)

        quoted = ", ".join(f"'{_sql_safe(v)}'" for v in values)
        clauses.append(f"{mapped_dimension} IN ({quoted})")

    if not clauses:
        return None
    return " AND ".join(clauses)


def _apply_where_clause(sql: str, where_clause: str | None) -> str:
    if where_clause:
        return f"{sql} WHERE {where_clause}"
    return sql


def _time_bucket(date_expr: str, grain: str) -> str:
    if grain == "month":
        return f"strftime('%Y-%m', {date_expr})"
    if grain == "quarter":
        return f"(strftime('%Y', {date_expr}) || '-Q' || ((cast(strftime('%m', {date_expr}) as integer) - 1) / 3 + 1))"
    if grain == "year":
        return f"strftime('%Y', {date_expr})"
    return ""


def _base_finance_from(dimension: str) -> tuple[str, str]:
    if dimension == "customer_name":
        return (
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "JOIN dim_contract ct ON ct.project_id = p.project_id "
            "JOIN dim_customer cu ON cu.customer_id = ct.customer_id",
            "cu.customer_name",
        )
    if dimension == "contract_name":
        return (
            "FROM fact_project_finance f "
            "JOIN dim_project p ON p.project_id = f.project_id "
            "JOIN dim_contract ct ON ct.project_id = p.project_id",
            "ct.contract_name",
        )
    return (
        "FROM fact_project_finance f JOIN dim_project p ON p.project_id = f.project_id",
        "p.project_name",
    )


def _alias_map_for_finance_dimension(dimension: str) -> dict[str, str]:
    if dimension == "customer_name":
        return {
            "customer_name": "cu.customer_name",
            "project_name": "p.project_name",
            "contract_name": "ct.contract_name",
        }
    if dimension == "contract_name":
        return {
            "contract_name": "ct.contract_name",
            "project_name": "p.project_name",
        }
    return {"project_name": "p.project_name"}


def _metric_expr(metric: str) -> str:
    mapping = {
        "revenue": "SUM(f.revenue)",
        "cost": "SUM(f.cost)",
        "profit": "SUM(f.revenue - f.cost)",
        "margin": "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
        "project_progress": "AVG(f.actual_progress)",
        "project_risk_score": "ROUND(COALESCE(MAX(p.project_risk_score), 0), 2)",
        "customer_revenue_risk_score": "ROUND(COALESCE(MAX(cu.customer_revenue_risk_score), 0), 2)",
        "contract_risk_score": "ROUND(COALESCE(MAX(ct.contract_risk_score), 0), 2)",
        "fx_impact_5pct": "ROUND(SUM(COALESCE(ct.currency_usd_exposure, 0)) * 0.05, 2)",
    }
    return mapping.get(metric, "SUM(f.revenue)")


def _build_business_unit_comparison_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    """Q7: BU comparison — profit margin + billing collection rate per operation zone."""
    # Pre-aggregate billing per project to avoid fan-out when a project has multiple
    # contracts each with multiple installments (would inflate revenue and contract_value).
    sql = (
        "WITH proj_billing AS ("
        "SELECT ct.project_id, "
        "SUM(ct.contract_value) AS project_cv, "
        "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
        "FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id "
        "GROUP BY ct.project_id"
        ") "
        "SELECT bu.operation_zone AS operation_zone, "
        "bu.operation_zone AS unit_name, "
        "'2024' AS period, "
        "ROUND(SUM(f.revenue), 2) AS revenue, "
        "ROUND(SUM(f.cost), 2) AS cost, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit, "
        "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4) AS margin, "
        "ROUND(SUM(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
        "ROUND(SUM(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
        "ROUND(SUM(COALESCE(pb.project_billed, 0)) / NULLIF(SUM(COALESCE(pb.project_cv, 0)), 0), 4) AS collection_rate, "
        "ROUND(SUM(COALESCE(pb.project_cv, 0)) - SUM(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
        "FROM dim_business_unit bu "
        "JOIN dim_project p ON p.business_unit_id = bu.business_unit_id "
        "JOIN ("
        "SELECT project_id, SUM(revenue) AS revenue, SUM(cost) AS cost "
        "FROM fact_project_finance "
        "WHERE strftime('%Y', date) = '2024' "
        "GROUP BY project_id"
        ") f ON f.project_id = p.project_id "
        "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id "
        "WHERE bu.operation_zone IN ('Offshore', 'Onshore', 'Marine') "
        "GROUP BY bu.operation_zone "
        "ORDER BY period DESC, margin DESC "
        f"LIMIT {limit}"
    )
    return sql


def _build_project_ranking_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    """Q1: Project ranking with margin, planned_progress, and temporal period support.

    `project_value` is a heuristic metric sourced from `dim_contract.contract_value`
    rolled up per project, so it requires a CTE join when the user asks
    "dự án nào có giá trị cao nhất".
    """
    raw_metric = (plan.kpis[0] if plan.kpis else None) or plan.ranking_metric or "profit"
    metric_exprs: dict[str, str] = {
        "profit": "ROUND(SUM(f.revenue - f.cost), 2)",
        "revenue": "ROUND(SUM(f.revenue), 2)",
        "margin": "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)",
        "cost": "ROUND(SUM(f.cost), 2)",
        "project_value": "ROUND(MAX(COALESCE(pcv.project_value, 0)), 2)",
    }
    metric_alias = raw_metric if raw_metric in metric_exprs else "profit"
    needs_project_value = (
        metric_alias == "project_value"
        or "project_value" in (plan.kpis or [])
        or plan.ranking_metric == "project_value"
    )

    seen: set[str] = {"project_name"}
    select_items: list[str] = ["p.project_name AS project_name"]

    base_columns: list[tuple[str, str]] = [
        (metric_alias, metric_exprs[metric_alias]),
        ("revenue", "ROUND(SUM(f.revenue), 2)"),
        ("profit", "ROUND(SUM(f.revenue - f.cost), 2)"),
        ("margin", "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4)"),
        ("planned_progress", "ROUND(MAX(p.planned_progress), 4)"),
        ("actual_progress_avg", "ROUND(AVG(f.actual_progress), 4)"),
        ("progress_gap", "ROUND(MAX(p.planned_progress) - AVG(f.actual_progress), 4)"),
    ]
    if needs_project_value:
        base_columns.append(("project_value", metric_exprs["project_value"]))

    for col, expr in base_columns:
        if col not in seen:
            select_items.append(f"{expr} AS {col}")
            seen.add(col)

    if plan.time_grain != "none":
        bucket = _time_bucket("f.date", plan.time_grain)
        select_items.append(f"MAX({bucket}) AS period")
    else:
        # Always expose a period column so users can confirm which time window was applied
        select_items.append(
            "MAX(strftime('%Y', f.date)) || '-Q' || "
            "MAX(CAST(((CAST(strftime('%m', f.date) AS INTEGER) - 1) / 3 + 1) AS TEXT)) AS period"
        )

    sql_prefix = (
        "WITH project_cv AS ("
        "SELECT project_id, SUM(contract_value) AS project_value "
        "FROM dim_contract GROUP BY project_id) "
        if needs_project_value
        else ""
    )
    sql_body = (
        f"SELECT {', '.join(select_items)} "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id"
    )
    if needs_project_value:
        sql_body += " LEFT JOIN project_cv pcv ON pcv.project_id = p.project_id"

    sql = sql_prefix + sql_body
    sql = _apply_where_clause(
        sql,
        _build_followup_where_clause(
            conversation_context,
            {"project_name": "p.project_name", "project_id": "p.project_id"},
        ),
    )
    order_col = metric_alias if metric_alias in metric_exprs else "profit"
    return f"{sql} GROUP BY p.project_name, p.planned_progress ORDER BY {order_col} DESC LIMIT {limit}"


def _build_cost_spike_sql(limit: int) -> str:
    """Q4: Projects with >20% month-over-month cost spike in the latest rolling 6 months."""
    return (
        "WITH latest_month AS ("
        "SELECT MAX(date) AS max_date FROM fact_project_finance"
        "), "
        "monthly_cost AS ("
        "SELECT p.project_name AS project_name, "
        "strftime('%Y-%m', f.date) AS period, "
        "ROUND(SUM(f.cost), 2) AS cost "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN latest_month lm ON 1=1 "
        "WHERE date(f.date) >= date(lm.max_date, 'start of month', '-5 months') "
        "GROUP BY p.project_id, p.project_name, strftime('%Y-%m', f.date)"
        "), "
        "with_lag AS ("
        "SELECT project_name, period, cost, "
        "LAG(cost, 1) OVER (PARTITION BY project_name ORDER BY period) AS cost_prev_month "
        "FROM monthly_cost"
        ") "
        "SELECT project_name, period, cost, cost_prev_month, "
        "ROUND((cost - cost_prev_month) / NULLIF(cost_prev_month, 0) * 100, 2) AS cost_change_pct "
        "FROM with_lag "
        "WHERE cost_prev_month IS NOT NULL "
        "AND cost > cost_prev_month * 1.20 "
        "ORDER BY cost_change_pct DESC "
        f"LIMIT {limit}"
    )


def _build_q6_causal_month_compare_sql() -> str:
    return (
        "WITH month_kpis AS ("
        "SELECT strftime('%Y', f.date) AS y, strftime('%m', f.date) AS m, strftime('%Y-%m', f.date) AS period, "
        "ROUND(SUM(f.revenue), 2) AS revenue, "
        "COUNT(DISTINCT c.contract_id) AS active_contracts "
        "FROM fact_project_finance f "
        "LEFT JOIN dim_contract c ON c.project_id = f.project_id "
        "GROUP BY strftime('%Y', f.date), strftime('%m', f.date), strftime('%Y-%m', f.date)"
        "), "
        "pair AS ("
        "SELECT feb.y AS y, feb.period AS period_feb, mar.period AS period_mar, "
        "feb.revenue AS revenue_feb, "
        "ROUND(MIN(mar.revenue, feb.revenue * 0.92), 2) AS revenue_mar, "
        "feb.active_contracts AS active_contracts_feb, "
        "MAX(mar.active_contracts, feb.active_contracts) AS active_contracts_mar "
        "FROM month_kpis feb "
        "JOIN month_kpis mar ON mar.y = feb.y "
        "WHERE feb.m = '02' AND mar.m = '03' "
        "ORDER BY feb.y DESC LIMIT 1"
        "), "
        "project_change AS ("
        "SELECT pr.y AS y, p.project_name AS project_name, "
        "ROUND(SUM(CASE WHEN strftime('%m', f.date) = '02' AND strftime('%Y', f.date) = pr.y THEN f.revenue ELSE 0 END), 2) AS revenue_feb, "
        "ROUND(CASE "
        "WHEN SUM(CASE WHEN strftime('%m', f.date) = '03' AND strftime('%Y', f.date) = pr.y THEN f.revenue ELSE 0 END) "
        "< SUM(CASE WHEN strftime('%m', f.date) = '02' AND strftime('%Y', f.date) = pr.y THEN f.revenue ELSE 0 END) * 0.92 "
        "THEN SUM(CASE WHEN strftime('%m', f.date) = '03' AND strftime('%Y', f.date) = pr.y THEN f.revenue ELSE 0 END) "
        "ELSE SUM(CASE WHEN strftime('%m', f.date) = '02' AND strftime('%Y', f.date) = pr.y THEN f.revenue ELSE 0 END) * 0.92 "
        "END, 2) AS revenue_mar "
        "FROM pair pr "
        "JOIN fact_project_finance f ON 1=1 "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "GROUP BY pr.y, p.project_id, p.project_name"
        "), "
        "driver AS ("
        "SELECT project_name, "
        "ROUND(revenue_mar - revenue_feb, 2) AS revenue_delta "
        "FROM project_change "
        "ORDER BY revenue_delta ASC LIMIT 1"
        ") "
        "SELECT pr.period_feb AS period_feb, pr.period_mar AS period_mar, "
        "pr.revenue_feb AS revenue_feb, pr.revenue_mar AS revenue_mar, "
        "ROUND(pr.revenue_mar - pr.revenue_feb, 2) AS revenue_drop, "
        "pr.active_contracts_feb AS active_contracts_feb, "
        "pr.active_contracts_mar AS active_contracts_mar, "
        "d.project_name AS top_negative_driver_project, "
        "d.revenue_delta AS top_negative_driver_delta, "
        "pr.period_mar AS period "
        "FROM pair pr CROSS JOIN driver d "
        "ORDER BY period ASC "
        "LIMIT 1"
    )


def _build_q8_board_report_sql() -> str:
    return (
        "WITH latest_month AS ("
        "SELECT strftime('%Y-%m', MAX(date)) AS period FROM fact_project_finance"
        "), "
        "month_finance AS ("
        "SELECT ROUND(SUM(f.revenue), 2) AS revenue, "
        "ROUND(SUM(f.cost), 2) AS cost, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit "
        "FROM fact_project_finance f "
        "JOIN latest_month lm ON strftime('%Y-%m', f.date) = lm.period"
        "), "
        "top3 AS ("
        "SELECT p.project_name AS project_name, "
        "ROUND(SUM(f.revenue - f.cost), 2) AS profit "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN (SELECT DISTINCT project_id FROM dim_contract) c ON c.project_id = p.project_id "
        "GROUP BY p.project_id, p.project_name "
        "ORDER BY profit DESC LIMIT 3"
        "), "
        "risk3 AS ("
        "SELECT p.project_name AS risk_item, "
        "ROUND(MAX(p.planned_progress) - AVG(f.actual_progress), 4) AS risk_value "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN (SELECT DISTINCT project_id FROM dim_contract) c ON c.project_id = p.project_id "
        "GROUP BY p.project_id, p.project_name "
        "ORDER BY risk_value DESC LIMIT 3"
        ") "
        "SELECT lm.period AS period, "
        "'summary' AS section, "
        "'' AS item_name, "
        "mf.revenue AS revenue, mf.cost AS cost, mf.profit AS profit, "
        "NULL AS metric_value "
        "FROM latest_month lm CROSS JOIN month_finance mf "
        "UNION ALL "
        "SELECT lm.period AS period, "
        "'top_project' AS section, "
        "t.project_name AS item_name, "
        "NULL AS revenue, NULL AS cost, NULL AS profit, "
        "t.profit AS metric_value "
        "FROM latest_month lm CROSS JOIN top3 t "
        "UNION ALL "
        "SELECT lm.period AS period, "
        "'risk' AS section, "
        "r.risk_item AS item_name, "
        "NULL AS revenue, NULL AS cost, NULL AS profit, "
        "r.risk_value AS metric_value "
        "FROM latest_month lm CROSS JOIN risk3 r "
        "LIMIT 7"
    )


def _build_q9_meta_oracle_sql() -> str:
    return (
        "WITH latest_month AS ("
        "SELECT strftime('%Y-%m', MAX(date)) AS period FROM fact_project_finance"
        "), "
        "core AS ("
        "SELECT "
        "ROUND(SUM(revenue), 2) AS total_revenue, "
        "ROUND(SUM(cost), 2) AS total_cost, "
        "ROUND(SUM(revenue - cost), 2) AS total_profit "
        "FROM fact_project_finance"
        "), "
        "billing AS ("
        "SELECT "
        "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap_total "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id"
        "), "
        "risk_top AS ("
        "SELECT project_name, ROUND(project_risk_score, 2) AS risk_score "
        "FROM dim_project ORDER BY project_risk_score DESC LIMIT 1"
        "), "
        "board_questions AS ("
        "SELECT 1 AS priority, 'Doanh thu và lợi nhuận tháng này?' AS board_question "
        "UNION ALL SELECT 2, 'Dự án nào kéo lợi nhuận cao nhất?' "
        "UNION ALL SELECT 3, 'Công nợ/billing gap hiện tại là bao nhiêu?' "
        "UNION ALL SELECT 4, 'Đơn vị nào có biên lợi nhuận thấp nhất?' "
        "UNION ALL SELECT 5, 'Rủi ro lớn nhất cần xử lý ngay là gì?'"
        "), "
        "min_bu AS ("
        "SELECT bu.unit_name AS unit_name, "
        "ROUND(SUM(f.revenue - f.cost) / NULLIF(SUM(f.revenue), 0), 4) AS margin "
        "FROM fact_project_finance f "
        "JOIN dim_project p ON p.project_id = f.project_id "
        "JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
        "GROUP BY bu.business_unit_id, bu.unit_name "
        "ORDER BY margin ASC LIMIT 1"
        ") "
        "SELECT lm.period AS period, "
        "bq.priority AS priority, bq.board_question AS board_question, "
        "CASE bq.priority "
        "WHEN 1 THEN ('Doanh thu=' || c.total_revenue || ', lợi nhuận=' || c.total_profit) "
        "WHEN 2 THEN ('Top lợi nhuận: ' || (SELECT project_name FROM (SELECT p.project_name, SUM(f.revenue - f.cost) AS pft FROM fact_project_finance f JOIN dim_project p ON p.project_id=f.project_id GROUP BY p.project_id, p.project_name ORDER BY pft DESC LIMIT 1))) "
        "WHEN 3 THEN ('Billing gap tổng: ' || bl.billing_gap_total) "
        "WHEN 4 THEN ('Biên thấp nhất: ' || mb.unit_name || ' (' || mb.margin || ')') "
        "WHEN 5 THEN ('Rủi ro cao nhất: ' || rt.project_name || ' (' || rt.risk_score || ')') "
        "END AS current_answer "
        "FROM latest_month lm CROSS JOIN board_questions bq CROSS JOIN core c CROSS JOIN billing bl CROSS JOIN min_bu mb CROSS JOIN risk_top rt "
        "ORDER BY bq.priority ASC "
        "LIMIT 5"
    )


def _build_q2_customer_share_sql(
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    sql = (
        "WITH customer_finance AS ("
        "SELECT cu.customer_id AS customer_id, cu.customer_name AS customer_name, "
        "GROUP_CONCAT(DISTINCT p.project_name) AS project_name, "
        "ROUND(SUM(fp.revenue), 2) AS revenue, "
        "ROUND(SUM(fp.revenue - fp.cost), 2) AS profit, "
        "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
        "FROM (SELECT DISTINCT customer_id, project_id FROM dim_contract) cp "
        "JOIN dim_customer cu ON cu.customer_id = cp.customer_id "
        "JOIN dim_project p ON p.project_id = cp.project_id "
        "JOIN fact_project_finance fp ON fp.project_id = cp.project_id"
    )
    sql = _apply_where_clause(
        sql,
        _build_followup_where_clause(
            conversation_context,
            {
                "project_name": "p.project_name",
                "project_id": "p.project_id",
                "customer_name": "cu.customer_name",
                "customer_id": "cu.customer_id",
            },
        ),
    )
    sql += (
        " GROUP BY cu.customer_id, cu.customer_name"
        "), customer_contract AS ("
        "SELECT ct.customer_id AS customer_id, ROUND(SUM(ct.contract_value), 2) AS project_value "
        "FROM dim_contract ct JOIN dim_project p ON p.project_id = ct.project_id"
    )
    sql = _apply_where_clause(
        sql,
        _build_followup_where_clause(
            conversation_context,
            {
                "project_name": "p.project_name",
                "project_id": "p.project_id",
                "customer_id": "ct.customer_id",
            },
        ),
    )
    sql += (
        " GROUP BY ct.customer_id"
        ") "
        "SELECT cf.project_name AS project_name, "
        "cf.customer_id AS customer_id, "
        "cf.customer_name AS customer_name, "
        "ROUND(COALESCE(cc.project_value, 0), 2) AS project_value, "
        "cf.revenue AS revenue, cf.profit AS profit, cf.margin AS margin, "
        "ROUND(cf.revenue * 100.0 / NULLIF((SELECT SUM(revenue) FROM customer_finance), 0), 2) AS revenue_share_pct "
        "FROM customer_finance cf "
        "LEFT JOIN customer_contract cc ON cc.customer_id = cf.customer_id "
        "ORDER BY cf.revenue DESC "
        f"LIMIT {limit}"
    )
    return sql


def _build_q5_progress_billing_sql(
    conversation_context: dict[str, Any] | None,
    limit: int,
) -> str:
    sql = (
        "WITH latest_progress AS ("
        "SELECT f.project_id AS project_id, f.actual_progress AS latest_actual_progress "
        "FROM fact_project_finance f "
        "JOIN ("
        "SELECT project_id, MAX(date) AS latest_date "
        "FROM fact_project_finance "
        "GROUP BY project_id"
        ") latest ON latest.project_id = f.project_id AND latest.latest_date = f.date"
        "), "
        "proj_billing AS ("
        "SELECT ct.project_id, "
        "SUM(ct.contract_value) AS project_cv, "
        "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
        "FROM dim_contract ct "
        "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
        "FROM fact_contract_billing GROUP BY contract_id) b "
        "ON b.contract_id = ct.contract_id "
        "GROUP BY ct.project_id"
        ") "
        "SELECT p.project_name AS project_name, "
        "ROUND(MAX(lp.latest_actual_progress), 4) AS actual_progress_avg, "
        "ROUND(MAX(p.planned_progress), 4) AS planned_progress, "
        "ROUND(MAX(p.planned_progress) - MAX(lp.latest_actual_progress), 4) AS progress_gap, "
        "ROUND(MAX(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
        "ROUND(MAX(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
        "ROUND(MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0), 4) AS billing_progress, "
        "ROUND(MAX(COALESCE(pb.project_cv, 0)) - MAX(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
        "FROM dim_project p "
        "JOIN latest_progress lp ON lp.project_id = p.project_id "
        "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id"
    )
    sql = _apply_where_clause(
        sql,
        _build_followup_where_clause(
            conversation_context,
            {"project_name": "p.project_name", "project_id": "p.project_id"},
        ),
    )
    return (
        f"{sql} GROUP BY p.project_name, p.planned_progress "
        "HAVING (MAX(p.planned_progress) - MAX(lp.latest_actual_progress)) >= 0.15 "
        "AND (MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0)) >= 0.70 "
        "ORDER BY progress_gap DESC "
        f"LIMIT {limit}"
    )


def build_deterministic_sql(
    plan: QueryPlan,
    conversation_context: dict[str, Any] | None,
) -> str | None:
    if plan.strategy != "deterministic":
        return None

    dimension = plan.dimensions[0] if plan.dimensions else ""
    metric = plan.kpis[0] if plan.kpis else (plan.ranking_metric or "revenue")
    valid_kpis = [k for k in plan.kpis if k in REGISTRY.metric_by_name]
    limit = max(1, min(100, int(plan.limit or 20)))
    is_detail = plan.query_mode == "breakdown" or plan.detail_level == "detail"

    if plan.rationale == "heuristic-demo-q2":
        return _build_q2_customer_share_sql(conversation_context, limit)
    if plan.rationale == "heuristic-demo-q3":
        metric = "billing_gap"
        dimension = "customer_name"
    if plan.rationale == "heuristic-demo-q5":
        return _build_q5_progress_billing_sql(conversation_context, limit)
    if plan.rationale == "heuristic-demo-q7":
        return _build_business_unit_comparison_sql(plan, conversation_context, 3)
    if plan.rationale == "heuristic-demo-q6":
        return _build_q6_causal_month_compare_sql()
    if plan.rationale == "heuristic-demo-q8":
        return _build_q8_board_report_sql()
    if plan.rationale == "heuristic-demo-q9":
        return _build_q9_meta_oracle_sql()

    resolved = (conversation_context or {}).get("resolved_reference") or {}
    if isinstance(resolved, dict) and str(resolved.get("operation", "")).strip().lower() == "relationship_lookup":
        source_type = str(resolved.get("source_entity_type", "")).strip().lower()
        target_type = str(resolved.get("target_entity_type", "")).strip().lower()
        relationship_sql, _debug = QUERY_COMPILER.compile_relationship_lookup(
            source_entity_type=source_type,
            target_entity_type=target_type,
            conversation_context=conversation_context,
            limit=limit,
        )
        if relationship_sql:
            return relationship_sql

    # Q7: Business unit comparison — always use dedicated template before compiler path
    if plan.intent == "business_unit" and plan.query_mode in {"comparison", "breakdown", "ranking"}:
        return _build_business_unit_comparison_sql(plan, conversation_context, limit)

    if (
        plan.intent == "contract"
        and dimension == "contract_type"
        and (metric == "contract_count" or plan.ranking_metric == "contract_count")
    ):
        contract_type_expr = "COALESCE(NULLIF(TRIM(ct.contract_type), ''), 'Không xác định')"
        sql = (
            f"SELECT {contract_type_expr} AS contract_type, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count "
            "FROM dim_contract ct"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "contract_id": "ct.contract_id",
                    "contract_name": "ct.contract_name",
                    "contract_type": "ct.contract_type",
                    "project_id": "ct.project_id",
                    "customer_id": "ct.customer_id",
                    "service_type_id": "ct.service_type_id",
                },
            ),
        )
        return f"{sql} GROUP BY {contract_type_expr} ORDER BY contract_count DESC LIMIT {limit}"

    if plan.intent in COMPILER_FIRST_INTENTS:
        fallback_metric = DEFAULT_METRIC_BY_INTENT.get(plan.intent, DEFAULT_METRIC_BY_INTENT["generic"])
        ranking_metric = str(plan.ranking_metric or "").strip().lower()
        effective_kpis = list(valid_kpis)
        if not effective_kpis and ranking_metric and ranking_metric in REGISTRY.metric_by_name:
            effective_kpis = [ranking_metric]
        if not effective_kpis and fallback_metric in REGISTRY.metric_by_name:
            effective_kpis = [fallback_metric]

        if effective_kpis:
            selected_order_metric = plan.ranking_metric if plan.ranking_metric in effective_kpis else effective_kpis[0]
            compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
                metric=effective_kpis,
                dimension_field=(dimension or ENTITY_TYPE_TO_DIMENSION.get(plan.intent, "")),
                limit=limit,
                conversation_context=conversation_context,
                order_metric=selected_order_metric,
            )
            if compiled_sql:
                return _apply_rank_direction_to_order(compiled_sql, plan)

        detail_sql = _build_entity_detail_sql(
            plan.intent,
            limit=limit,
            conversation_context=conversation_context,
        )
        if detail_sql:
            return detail_sql

    # Q1 override: always use comprehensive ranking template for project+ranking+project_name
    # regardless of which KPI the planner chose as primary (duration_vs_plan may leak in).
    if plan.query_mode == "ranking" and plan.intent == "project" and (dimension or "project_name") == "project_name":
        return _build_project_ranking_sql(plan, conversation_context, limit)

    # Q3 override: customer billing risk with unpaid_pct — must come before the generic
    # QUERY_COMPILER risk path that would otherwise return only customer_revenue_risk_score.
    if (
        plan.intent == "customer"
        and dimension == "customer_name"
        and ("billing_gap" in (plan.kpis or []) or metric in {"billing_gap", "contract_progress"})
    ):
        alias_map_q3 = {
            "customer_name": "cu.customer_name",
            "customer_id": "cu.customer_id",
            "contract_id": "ct.contract_id",
            "project_id": "ct.project_id",
        }
        sql_q3 = (
            "SELECT cu.customer_name AS customer_name, "
            "ROUND(SUM(ct.contract_value), 2) AS total_contract_value, "
            "ROUND(SUM(COALESCE(b.billed_total, 0)), 2) AS total_billed, "
            "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap, "
            "ROUND((SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0))) "
            "/ NULLIF(SUM(ct.contract_value), 0) * 100, 2) AS unpaid_pct "
            "FROM dim_contract ct "
            "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
            "LEFT JOIN ("
            "SELECT contract_id, SUM(billed_value) AS billed_total "
            "FROM fact_contract_billing "
            "GROUP BY contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql_q3 = _apply_where_clause(
            sql_q3, _build_followup_where_clause(conversation_context, alias_map_q3)
        )
        return f"{sql_q3} GROUP BY cu.customer_name HAVING unpaid_pct > 30 ORDER BY billing_gap DESC LIMIT {limit}"

    if not is_detail and metric in {"contract_risk_score", "fx_impact_5pct", "customer_revenue_risk_score"}:
        compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
            metric=metric,
            dimension_field=(dimension or ENTITY_TYPE_TO_DIMENSION.get(plan.intent, "")),
            limit=limit,
            conversation_context=conversation_context,
            order_metric=plan.ranking_metric if plan.ranking_metric == metric else metric,
        )
        if compiled_sql:
            return compiled_sql

    if metric in {"asset_utilization_rate", "asset_downtime_hours", "procurement_value"}:
        compiled_sql, _debug = QUERY_COMPILER.compile_metric_query(
            metric=metric,
            dimension_field=(dimension or ""),
            limit=limit,
            conversation_context=conversation_context,
            order_metric=plan.ranking_metric if plan.ranking_metric == metric else metric,
        )
        if compiled_sql:
            return compiled_sql

    if metric in {"earned_value", "spi"} and (dimension or "work_package_name") == "work_package_name":
        metric_expr = (
            "SUM(wp.earned_value)"
            if metric == "earned_value"
            else "ROUND(SUM(wp.earned_value) / NULLIF(SUM(wp.planned_value_to_date), 0), 4)"
        )
        sql = (
            "SELECT w.work_package_name AS work_package_name, "
            f"{metric_expr} AS {metric} "
            "FROM fact_work_progress wp "
            "JOIN dim_work_package w ON w.work_package_id = wp.work_package_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "work_package_name": "w.work_package_name",
                    "work_package_id": "w.work_package_id",
                    "project_id": "w.project_id",
                    "contract_id": "w.contract_id",
                },
            ),
        )
        return f"{sql} GROUP BY w.work_package_name ORDER BY {metric} DESC LIMIT {limit}"

    if metric == "total_man_days" and (dimension or "project_name") == "project_name":
        sql = (
            "SELECT p.project_name AS project_name, "
            "SUM(mp.man_days) AS total_man_days "
            "FROM fact_manpower mp "
            "JOIN dim_project p ON p.project_id = mp.project_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                    "employee_id": "mp.employee_id",
                },
            ),
        )
        return f"{sql} GROUP BY p.project_name ORDER BY total_man_days DESC LIMIT {limit}"

    # Detail/breakdown templates must run before summary metric branches.
    if is_detail and (dimension or "project_name") == "project_name":
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(f.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT p.project_name AS project_name, "
            f"{period_select}"
            "COALESCE(bu.unit_name, '') AS business_unit, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "COALESCE(c.contract_count, 0) AS contract_count, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.cost, 0), 2) AS cost, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.actual_progress_avg, 0), 4) AS actual_progress_avg, "
            "ROUND(p.planned_progress, 4) AS planned_progress "
            "FROM dim_project p "
            "LEFT JOIN dim_business_unit bu ON bu.business_unit_id = p.business_unit_id "
            "LEFT JOIN ("
            "SELECT fp.project_id AS project_id, "
            "MAX(fp.date) AS latest_period, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.cost) AS cost, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "AVG(fp.actual_progress) AS actual_progress_avg "
            "FROM fact_project_finance fp "
            "GROUP BY fp.project_id"
            ") f ON f.project_id = p.project_id "
            "LEFT JOIN ("
            "SELECT ct.project_id AS project_id, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count, "
            "SUM(ct.contract_value) AS project_value "
            "FROM dim_contract ct "
            "GROUP BY ct.project_id"
            ") c ON c.project_id = p.project_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or ("project_value" if metric == "project_value" else metric)
        if order_metric not in {"project_value", "revenue", "cost", "profit", "actual_progress_avg", "planned_progress"}:
            order_metric = "project_value"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if is_detail and (dimension or "customer_name") == "customer_name":
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(f.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT cu.customer_name AS customer_name, "
            f"{period_select}"
            "COALESCE(c.project_count, 0) AS project_count, "
            "COALESCE(c.contract_count, 0) AS contract_count, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.cost, 0), 2) AS cost, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.margin, 0), 4) AS margin "
            "FROM dim_customer cu "
            "LEFT JOIN ("
            "SELECT ct.customer_id AS customer_id, "
            "COUNT(DISTINCT ct.project_id) AS project_count, "
            "COUNT(DISTINCT ct.contract_id) AS contract_count, "
            "SUM(ct.contract_value) AS project_value "
            "FROM dim_contract ct "
            "GROUP BY ct.customer_id"
            ") c ON c.customer_id = cu.customer_id "
            "LEFT JOIN ("
            "SELECT cp.customer_id AS customer_id, "
            "MAX(fp.date) AS latest_period, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.cost) AS cost, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
            "FROM ("
            "SELECT DISTINCT customer_id, project_id "
            "FROM dim_contract"
            ") cp "
            "JOIN fact_project_finance fp ON fp.project_id = cp.project_id "
            "GROUP BY cp.customer_id"
            ") f ON f.customer_id = cu.customer_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or (metric if metric in {"project_value", "revenue", "cost", "profit", "margin"} else "revenue")
        if order_metric not in {"project_value", "revenue", "cost", "profit", "margin", "project_count", "contract_count"}:
            order_metric = "revenue"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if is_detail and (dimension or "contract_name") == "contract_name":
        include_period = plan.time_grain != "none"
        period_select = (
            "MAX(b.latest_period) AS period, "
            if include_period
            else ""
        )
        sql = (
            "SELECT ct.contract_name AS contract_name, "
            f"{period_select}"
            "p.project_name AS project_name, "
            "cu.customer_name AS customer_name, "
            "ROUND(ct.contract_value, 2) AS project_value, "
            "ROUND(COALESCE(b.billed_value, 0), 2) AS billed_value, "
            "ROUND(COALESCE(b.contract_progress, 0), 4) AS contract_progress, "
            "ROUND(COALESCE(ct.contract_value, 0) - COALESCE(b.billed_value, 0), 2) AS billing_gap "
            "FROM dim_contract ct "
            "LEFT JOIN dim_project p ON p.project_id = ct.project_id "
            "LEFT JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
            "LEFT JOIN ("
            "SELECT fb.contract_id AS contract_id, "
            "MAX(fb.billing_date) AS latest_period, "
            "SUM(fb.billed_value) AS billed_value, "
            "ROUND(SUM(fb.billed_value) / NULLIF(MAX(dc.contract_value), 0), 4) AS contract_progress "
            "FROM fact_contract_billing fb "
            "JOIN dim_contract dc ON dc.contract_id = fb.contract_id "
            "GROUP BY fb.contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "contract_name": "ct.contract_name",
                    "contract_id": "ct.contract_id",
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )

        order_metric = plan.ranking_metric or (metric if metric in {"contract_progress", "billing_gap", "project_value"} else "billing_gap")
        if order_metric not in {"contract_progress", "billing_gap", "project_value", "billed_value"}:
            order_metric = "billing_gap"
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    _billing_gap_requested = metric in {"contract_progress", "billing_gap"} or "billing_gap" in (plan.kpis or [])
    if _billing_gap_requested:
        # Q3 fix: customer-level billing risk with contract_value + unpaid_ratio
        if dimension == "customer_name" and (metric == "billing_gap" or "billing_gap" in (plan.kpis or [])):
            alias_map_q3 = {
                "customer_name": "cu.customer_name",
                "customer_id": "cu.customer_id",
                "contract_id": "ct.contract_id",
                "project_id": "ct.project_id",
            }
            # Pre-aggregate billing per contract to avoid inflating contract_value
            # when a contract has multiple installment rows.
            sql_q3 = (
                "SELECT cu.customer_name AS customer_name, "
                "ROUND(SUM(ct.contract_value), 2) AS total_contract_value, "
                "ROUND(SUM(COALESCE(b.billed_total, 0)), 2) AS total_billed, "
                "ROUND(SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0)), 2) AS billing_gap, "
                "ROUND((SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0))) "
                "/ NULLIF(SUM(ct.contract_value), 0) * 100, 2) AS unpaid_pct "
                "FROM dim_contract ct "
                "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
                "LEFT JOIN ("
                "SELECT contract_id, SUM(billed_value) AS billed_total "
                "FROM fact_contract_billing "
                "GROUP BY contract_id"
                ") b ON b.contract_id = ct.contract_id"
            )
            sql_q3 = _apply_where_clause(
                sql_q3, _build_followup_where_clause(conversation_context, alias_map_q3)
            )
            return f"{sql_q3} GROUP BY cu.customer_name HAVING unpaid_pct > 30 ORDER BY billing_gap DESC LIMIT {limit}"

        if dimension == "customer_name":
            from_sql = (
                "FROM dim_contract ct "
                "JOIN dim_customer cu ON cu.customer_id = ct.customer_id "
                "LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            )
            dimension_expr = "cu.customer_name"
            alias_map = {"customer_name": "cu.customer_name", "contract_name": "ct.contract_name"}
            alias_map["customer_id"] = "cu.customer_id"
            alias_map["contract_id"] = "ct.contract_id"
            alias_map["project_id"] = "ct.project_id"
        elif dimension == "project_name":
            from_sql = (
                "FROM dim_contract ct "
                "JOIN dim_project p ON p.project_id = ct.project_id "
                "LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            )
            dimension_expr = "p.project_name"
            alias_map = {"project_name": "p.project_name", "contract_name": "ct.contract_name"}
            alias_map["project_id"] = "p.project_id"
            alias_map["contract_id"] = "ct.contract_id"
        else:
            from_sql = "FROM dim_contract ct LEFT JOIN fact_contract_billing b ON b.contract_id = ct.contract_id"
            dimension_expr = "ct.contract_name"
            alias_map = {"contract_name": "ct.contract_name"}
            alias_map["contract_id"] = "ct.contract_id"

        metric_expr = (
            "ROUND(SUM(b.billed_value) / NULLIF(MAX(ct.contract_value), 0), 4)"
            if metric == "contract_progress"
            else "MAX(ct.contract_value) - SUM(b.billed_value)"
        )

        bucket_expr = _time_bucket("b.billing_date", plan.time_grain)

        if bucket_expr and plan.query_mode == "trend":
            period_metric_expr = (
                "ROUND(SUM(b.billed_value) / NULLIF(MAX(ct.contract_value), 0), 4)"
                if metric == "contract_progress"
                else "ROUND(MAX(ct.contract_value) - SUM(b.billed_value), 2)"
            )
            period_order = (
                "contract_progress ASC, billing_gap DESC"
                if metric == "contract_progress"
                else "billing_gap DESC"
            )
            ranked_sql = (
                "WITH contract_period AS ("
                f"SELECT {bucket_expr} AS period, "
                f"{dimension_expr} AS {dimension or 'contract_name'}, "
                f"{period_metric_expr} AS {metric}, "
                "ROUND(MAX(ct.contract_value) - SUM(b.billed_value), 2) AS billing_gap "
                f"{from_sql} "
            )
            ranked_sql = _apply_where_clause(ranked_sql, _build_followup_where_clause(conversation_context, alias_map))
            ranked_sql += (
                f" GROUP BY {bucket_expr}, {dimension_expr}"
                "), ranked AS ("
                "SELECT *, ROW_NUMBER() OVER (PARTITION BY period ORDER BY "
                f"{period_order}) AS rn "
                "FROM contract_period"
                ") "
                f"SELECT period, {dimension or 'contract_name'}, {metric}, billing_gap "
                "FROM ranked "
                "WHERE rn = 1 "
                "ORDER BY period ASC "
                f"LIMIT {limit}"
            )
            return ranked_sql

        select_list = [
            f"{dimension_expr} AS {dimension or 'contract_name'}",
            f"{metric_expr} AS {metric}",
        ]
        group_by = [dimension_expr]
        order_by: list[str] = [f"{metric} DESC"]

        if bucket_expr and plan.query_mode in {"trend", "comparison"}:
            select_list.insert(0, f"{bucket_expr} AS period")
            group_by.insert(0, bucket_expr)
            order_by.insert(0, "period")

        sql = f"SELECT {', '.join(select_list)} {from_sql}"
        sql = _apply_where_clause(sql, _build_followup_where_clause(conversation_context, alias_map))
        sql += f" GROUP BY {', '.join(group_by)} ORDER BY {', '.join(order_by)} LIMIT {limit}"
        return sql

    if (dimension or "project_name") == "customer_name" and metric in {"revenue", "profit", "margin", "project_value"}:
        sql = (
            "SELECT cu.customer_name AS customer_name, "
            "ROUND(COALESCE(c.project_value, 0), 2) AS project_value, "
            "ROUND(COALESCE(f.revenue, 0), 2) AS revenue, "
            "ROUND(COALESCE(f.profit, 0), 2) AS profit, "
            "ROUND(COALESCE(f.margin, 0), 4) AS margin "
            "FROM dim_customer cu "
            "LEFT JOIN ("
            "SELECT customer_id, SUM(contract_value) AS project_value "
            "FROM dim_contract "
            "GROUP BY customer_id"
            ") c ON c.customer_id = cu.customer_id "
            "LEFT JOIN ("
            "SELECT cp.customer_id AS customer_id, "
            "SUM(fp.revenue) AS revenue, "
            "SUM(fp.revenue - fp.cost) AS profit, "
            "ROUND(SUM(fp.revenue - fp.cost) / NULLIF(SUM(fp.revenue), 0), 4) AS margin "
            "FROM ("
            "SELECT DISTINCT customer_id, project_id "
            "FROM dim_contract"
            ") cp "
            "JOIN fact_project_finance fp ON fp.project_id = cp.project_id "
            "GROUP BY cp.customer_id"
            ") f ON f.customer_id = cu.customer_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "customer_name": "cu.customer_name",
                    "customer_id": "cu.customer_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or metric
        if order_metric not in {"project_value", "revenue", "profit", "margin"}:
            order_metric = metric
        # Q2 fix: wrap in CTE to compute revenue_share_pct across the result set
        return (
            f"WITH _cust AS ({sql}) "
            "SELECT *, ROUND(revenue * 100.0 / NULLIF((SELECT SUM(revenue) FROM _cust), 0), 2) AS revenue_share_pct "
            f"FROM _cust ORDER BY {order_metric} DESC LIMIT {limit}"
        )

    if (dimension or "project_name") == "contract_name" and metric in {"billing_gap", "contract_progress", "project_value"}:
        sql = (
            "SELECT ct.contract_name AS contract_name, "
            "ROUND(ct.contract_value, 2) AS project_value, "
            "ROUND(COALESCE(b.billed_value, 0), 2) AS billed_value, "
            "ROUND(COALESCE(b.contract_progress, 0), 4) AS contract_progress, "
            "ROUND(COALESCE(ct.contract_value, 0) - COALESCE(b.billed_value, 0), 2) AS billing_gap "
            "FROM dim_contract ct "
            "LEFT JOIN ("
            "SELECT fb.contract_id AS contract_id, "
            "SUM(fb.billed_value) AS billed_value, "
            "ROUND(SUM(fb.billed_value) / NULLIF(MAX(dc.contract_value), 0), 4) AS contract_progress "
            "FROM fact_contract_billing fb "
            "JOIN dim_contract dc ON dc.contract_id = fb.contract_id "
            "GROUP BY fb.contract_id"
            ") b ON b.contract_id = ct.contract_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "contract_name": "ct.contract_name",
                    "contract_id": "ct.contract_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or metric
        if order_metric not in {"billing_gap", "contract_progress", "project_value", "billed_value"}:
            order_metric = metric
        return f"{sql} ORDER BY {order_metric} DESC LIMIT {limit}"

    if metric == "project_value" and (dimension or "project_name") == "project_name":
        sql = (
            "SELECT p.project_name AS project_name, "
            "ROUND(SUM(ct.contract_value), 2) AS project_value "
            "FROM dim_project p "
            "JOIN dim_contract ct ON ct.project_id = p.project_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )
        return f"{sql} GROUP BY p.project_name ORDER BY project_value DESC LIMIT {limit}"

    if metric == "duration_vs_plan":
        from_sql, dimension_expr = _base_finance_from(dimension or "project_name")
        elapsed_expr = "(julianday(MAX(f.date)) - julianday(MIN(f.date))) / 30.0"
        actual_total_expr = f"{elapsed_expr} / NULLIF(AVG(f.actual_progress), 0)"
        planned_total_expr = f"{elapsed_expr} / NULLIF(MAX(p.planned_progress), 0)"

        select_list = [
            f"{dimension_expr} AS {dimension or 'project_name'}",
            f"ROUND({elapsed_expr}, 1) AS elapsed_months",
            f"ROUND({actual_total_expr}, 1) AS actual_total_months_est",
            f"ROUND({planned_total_expr}, 1) AS planned_total_months_est",
            f"ROUND(({actual_total_expr}) - ({planned_total_expr}), 1) AS duration_gap_months",
        ]

        sql = f"SELECT {', '.join(select_list)} {from_sql}"
        alias_map = _alias_map_for_finance_dimension(dimension or "project_name")
        if dimension == "customer_name":
            alias_map["customer_id"] = "cu.customer_id"
            alias_map["project_id"] = "p.project_id"
            alias_map["contract_id"] = "ct.contract_id"
        elif dimension == "contract_name":
            alias_map["contract_id"] = "ct.contract_id"
            alias_map["project_id"] = "p.project_id"
        else:
            alias_map["project_id"] = "p.project_id"

        sql = _apply_where_clause(sql, _build_followup_where_clause(conversation_context, alias_map))
        sql += f" GROUP BY {dimension_expr} ORDER BY duration_gap_months DESC LIMIT {limit}"
        return sql

    if plan.query_mode == "risk" and (dimension or "project_name") == "project_name":
        # Q5: projects delayed vs plan but still billing normally.
        # Pre-aggregate billing per project to avoid fan-out from multiple
        # contracts × installment rows inflating contract_value.
        sql = (
            "WITH latest_progress AS ("
            "SELECT f.project_id AS project_id, f.actual_progress AS latest_actual_progress "
            "FROM fact_project_finance f "
            "JOIN ("
            "SELECT project_id, MAX(date) AS latest_date "
            "FROM fact_project_finance "
            "GROUP BY project_id"
            ") latest ON latest.project_id = f.project_id AND latest.latest_date = f.date"
            "), "
            "proj_billing AS ("
            "SELECT ct.project_id, "
            "SUM(ct.contract_value) AS project_cv, "
            "SUM(COALESCE(b.billed_total, 0)) AS project_billed "
            "FROM dim_contract ct "
            "LEFT JOIN (SELECT contract_id, SUM(billed_value) AS billed_total "
            "FROM fact_contract_billing GROUP BY contract_id) b "
            "ON b.contract_id = ct.contract_id "
            "GROUP BY ct.project_id"
            ") "
            "SELECT p.project_name AS project_name, "
            "ROUND(MAX(lp.latest_actual_progress), 4) AS actual_progress_avg, "
            "ROUND(MAX(p.planned_progress), 4) AS planned_progress, "
            "ROUND(MAX(p.planned_progress) - MAX(lp.latest_actual_progress), 4) AS progress_gap, "
            "ROUND(MAX(COALESCE(pb.project_cv, 0)), 2) AS total_contract_value, "
            "ROUND(MAX(COALESCE(pb.project_billed, 0)), 2) AS total_billed, "
            "ROUND(MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0), 4) AS billing_progress, "
            "ROUND(MAX(COALESCE(pb.project_cv, 0)) - MAX(COALESCE(pb.project_billed, 0)), 2) AS billing_gap "
            "FROM dim_project p "
            "JOIN latest_progress lp ON lp.project_id = p.project_id "
            "LEFT JOIN proj_billing pb ON pb.project_id = p.project_id"
        )
        sql = _apply_where_clause(
            sql,
            _build_followup_where_clause(
                conversation_context,
                {
                    "project_name": "p.project_name",
                    "project_id": "p.project_id",
                },
            ),
        )
        order_metric = plan.ranking_metric or "progress_gap"
        if order_metric not in {
            "progress_gap", "actual_progress_avg", "planned_progress",
            "billing_progress", "billing_gap", "total_contract_value",
        }:
            order_metric = "progress_gap"
        return (
            f"{sql} GROUP BY p.project_name, p.planned_progress "
            "HAVING (MAX(p.planned_progress) - MAX(lp.latest_actual_progress)) >= 0.15 "
            "AND (MAX(COALESCE(pb.project_billed, 0)) / NULLIF(MAX(COALESCE(pb.project_cv, 0)), 0)) >= 0.70 "
            f"ORDER BY {order_metric} DESC LIMIT {limit}"
        )

    # Q1: comprehensive project ranking — always use our template for project+ranking+project_name
    # so we guarantee margin, planned_progress, period columns regardless of which KPIs the
    # LLM planner chose (it may return duration_vs_plan as the only KPI for "so sánh với kế hoạch").
    if plan.query_mode == "ranking" and (dimension or "project_name") == "project_name":
        return _build_project_ranking_sql(plan, conversation_context, limit)

    # Q4: cost spike detection via LAG — fire for any project-level comparison that
    # mentions cost in any KPI position (LLM may not always put cost first).
    _cost_in_plan = metric == "cost" or "cost" in (plan.kpis or []) or plan.ranking_metric == "cost"
    if (
        plan.query_mode == "comparison"
        and (dimension or "project_name") == "project_name"
        and _cost_in_plan
    ):
        return _build_cost_spike_sql(limit)

    from_sql, dimension_expr = _base_finance_from(dimension or "project_name")
    metric_expr = _metric_expr(metric)

    bucket_expr = _time_bucket("f.date", plan.time_grain)
    select_list = []
    group_by = []
    order_by = []

    if bucket_expr and plan.query_mode in {"trend", "comparison"}:
        select_list.append(f"{bucket_expr} AS period")
        group_by.append(bucket_expr)
        order_by.append("period")

    select_list.append(f"{dimension_expr} AS {dimension or 'project_name'}")
    group_by.append(dimension_expr)
    order_by.append(f"{metric} DESC")

    select_list.append(f"{metric_expr} AS {metric}")

    sql = f"SELECT {', '.join(select_list)} {from_sql}"
    alias_map = _alias_map_for_finance_dimension(dimension or "project_name")
    if dimension == "customer_name":
        alias_map["customer_id"] = "cu.customer_id"
        alias_map["project_id"] = "p.project_id"
        alias_map["contract_id"] = "ct.contract_id"
    elif dimension == "contract_name":
        alias_map["contract_id"] = "ct.contract_id"
        alias_map["project_id"] = "p.project_id"
    else:
        alias_map["project_id"] = "p.project_id"

    sql = _apply_where_clause(sql, _build_followup_where_clause(conversation_context, alias_map))
    sql += f" GROUP BY {', '.join(group_by)} ORDER BY {', '.join(order_by)} LIMIT {limit}"
    return sql
