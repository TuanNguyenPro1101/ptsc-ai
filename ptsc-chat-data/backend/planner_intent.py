"""Intent / mode / KPI / demo / refinement detection for the query planner.

This module owns "given a Vietnamese question (+ optional prior context),
what is the user asking about?". It returns primitive values + lists; it does
NOT build SQL or compose a `QueryPlan`. Those concerns belong to
``planner_sql`` and ``planner.py`` respectively.

See ``docs/refactor/planner-split-plan.md`` for the split rationale.
"""

from __future__ import annotations

import functools
import re

from metadata_registry import REGISTRY
from metric_registry import allowed_metric_names, get_current_org_template
from planner_text import match_text, normalize_compact, normalize_text
from schemas import QueryPlan
from semantic import load_template_schema_ddl


# ───── Intent / mode / temporal patterns ──────────────────────────────────────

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
    "ranking": re.compile(r"(\btop(?:\s*\d+)?\b|xep\s*hang|xếp\s*hạng|cao\s*nhat|cao\s*nhất|thap\s*nhat|thấp\s*nhất|lon\s*nhat|lớn\s*nhất|nhi[eề]u\s*nh[aấ]t|liet\s*ke|liệt\s*kê|nào\s+lớn\s+nhất)", flags=re.IGNORECASE),
    "comparison": re.compile(r"(so\s*sanh|so\s*sánh|so\s*voi|so\s*với|compare|vs|đối\s*chiếu)", flags=re.IGNORECASE),
    "trend": re.compile(r"(xu\s*huong|xu\s*hướng|trend|theo\s*ngay|theo\s*ngày|hang\s*ngay|hàng\s*ngày|theo\s*thang|theo\s*tháng|theo\s*quy|theo\s*quý|theo\s*nam|theo\s*năm)", flags=re.IGNORECASE),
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

# ───── Out-of-schema measure detection (trust / honest-abstain) ───────────────
# Common business measures NO template schema backs. A question whose primary
# ask is one of these (carbon/ESG, payroll, CSAT/NPS, safety incidents) used to
# be answered *confidently* by latching onto an incidental dimension keyword
# ("CSAT theo dự án" → a project listing). That is the "confidently answers an
# unanswerable question" failure. We detect it and abstain honestly instead.
#
# Matched ACCENT-SENSITIVELY against ``question.lower()`` (NOT accent-folded):
# folding collapses "lương" (salary) into "lượng" (quantity) and "tai nạn"
# (accident) shares a prefix with "tài năng" (talent) — both would mis-abstain
# legitimate questions ("số lượng nhân viên", "tài năng"). Accent-sensitive
# matching keeps them distinct. Trade-off: an un-accented "luong thuong" misses
# (degrades to today's behaviour — never a false abstain). Precision-biased on
# purpose: a wrong abstain hurts a valid question; a miss is no worse than today.
UNSUPPORTED_MEASURE_PATTERNS: dict[str, str] = {
    "emissions": r"\bcarbon\b|phát thải|khí thải|\bco2\b|\bco₂\b|\besg\b|emission",
    "compensation": r"\bpayroll\b|\bsalary\b|lương thưởng|bảng lương|tiền lương|tiền thưởng|phúc lợi|thu nhập nhân viên|\bbonus\b",
    "attendance": r"chấm công|timekeeping|attendance",
    "satisfaction": r"\bcsat\b|\bnps\b|hài lòng|satisfaction",
    "safety": r"\bltifr\b|tai nạn|an toàn lao động|safety incident|\bhse\b|sự cố an toàn",
    # Anchored to "<spend-noun> + marketing/quảng cáo" so bare "chi phí" / ad
    # *revenue* questions never trip it (only marketing/ad *spend* is unbacked).
    "marketing_spend": r"chi phí marketing|chi phí quảng cáo|ngân sách quảng cáo|ngân sách marketing|chi tiêu quảng cáo|\bad spend\b|marketing spend",
    "financing_terms": r"lãi suất vay|lãi vay|chi phí vốn|\binterest rate\b|\bloan rate\b",
}

_UNSUPPORTED_MEASURE_RX = {
    cat: re.compile(pat, flags=re.IGNORECASE)
    for cat, pat in UNSUPPORTED_MEASURE_PATTERNS.items()
}

UNSUPPORTED_MEASURE_LABELS: dict[str, str] = {
    "emissions": "dữ liệu phát thải / ESG",
    "compensation": "dữ liệu lương thưởng / nhân sự",
    "attendance": "dữ liệu chấm công / nhân sự",
    "satisfaction": "dữ liệu mức độ hài lòng khách hàng (CSAT/NPS)",
    "safety": "dữ liệu an toàn lao động (LTIFR/HSE)",
    "marketing_spend": "dữ liệu chi phí marketing / quảng cáo",
    "financing_terms": "dữ liệu lãi suất vay vốn / chi phí vốn",
    "pmo_foreign_measure": "dữ liệu tài chính/sản xuất (workspace này chỉ có dữ liệu theo dõi nhiệm vụ)",
    "pmo_deadline": "mốc thời hạn đã chuẩn hóa (cột thời hạn hiện là văn bản tự do)",
    "pmo_single_snapshot": "dữ liệu nhiều kỳ báo cáo (hiện mới có 1 kỳ)",
}


def detect_unsupported_measure(question: str) -> str | None:
    """Return the category of an out-of-schema measure the question asks for.

    Categories (``emissions`` / ``compensation`` / ``satisfaction`` / ``safety``)
    are measures absent from every template ``schema.sql`` — answering them is
    always wrong, so the planner abstains. Returns ``None`` when the question is
    (potentially) answerable. Accent-sensitive on purpose (see module comment).
    """
    text = (question or "").lower()
    for category, rx in _UNSUPPORTED_MEASURE_RX.items():
        if rx.search(text):
            return category
    return None


def unsupported_measure_label(category: str) -> str:
    """Vietnamese label for an unsupported-measure category (fallback: raw)."""
    return UNSUPPORTED_MEASURE_LABELS.get(category, category)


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


# ───── KPI keyword + priority + intent default ────────────────────────────────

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

TEMPLATE_KPI_KEYWORDS = {
    "mechanical_manufacturing": [
        # Narrow patterns first — prevent over-broad matches hijacking routing
        ("production_yield", re.compile(r"(th[uư]c\s*t[eế].*(k[eế]\s*ho[aạ]ch|plan)|actual.*plan|planned.*actual|so\s*v[oớ]i\s*k[eế]\s*ho[aạ]ch|[dđ][aạ]t\s*k[eế]\s*ho[aạ]ch)", flags=re.IGNORECASE)),
        ("oee", re.compile(r"(\boee\b|hi[eệ]u\s*su[aấ]t\s*thi[eế]t\s*b[iị]|overall\s*equipment|availability|performance|quality)", flags=re.IGNORECASE)),
        ("defect_by_reason", re.compile(r"(nguy[eê]n\s*nh[aâ]n\s*l[oỗ]i|pareto.*l[oỗ]i|l[oỗ]i.*nguy[eê]n\s*nh[aâ]n|defect\s*(?:reason|pareto))", flags=re.IGNORECASE)),
        ("defect_rate", re.compile(r"(t[yỷ]\s*l[eệ]\s*l[oỗ]i|defect|ph[eế]\s*ph[aẩ]m|\bng\b|scrap)", flags=re.IGNORECASE)),
        # B1 — lead time (narrow: must mention time/lead/cycle explicitly)
        ("production_lead_time_days", re.compile(r"(lead\s*time|th[oờ]i\s*gian\s*s[aả]n\s*xu[aấ]t|cycle\s*time|th[oờ]i\s*gian\s*ho[aà]n\s*th[aà]nh|s[aả]n\s*xu[aấ]t\s*m[aấ]t\s*bao\s*l[aâ]u)", flags=re.IGNORECASE)),
        ("production_yield", re.compile(r"(s[aả]n\s*l[uư][oợ]ng|output|kh[oố]i\s*l[uư][oợ]ng\s*s[aả]n\s*xu[aấ]t|s[oố]\s*l[uư][oợ]ng\s*s[aả]n\s*xu[aấ]t|yield|good\s*qty|t[yỷiỉ]\s*l[eệ]\s*[đd][aạ]t|m[aá]y.*ch[aạ]y\s*nhi[eề]u|ch[aạ]y\s*nhi[eề]u\s*nh[aấ]t|ho[aạ]t\s*[đd][oộ]ng\s*nhi[eề]u)", flags=re.IGNORECASE)),
        ("mtbf_hours", re.compile(r"(\bmtbf\b|[đd][oộ]\s*tin\s*c[aậ]y\s*m[aá]y|th[oờ]i\s*gian\s*gi[uữ]a\s*h[oỏ]ng\s*h[oó]c|mean\s*time\s*between\s*failures?)", flags=re.IGNORECASE)),
        ("mttr_hours", re.compile(r"(\bmttr\b|th[oờ]i\s*gian\s*s[uử]a\s*ch[uữ]a|th[oờ]i\s*gian\s*kh[oô]i\s*ph[uụ]c|mean\s*time\s*to\s*repair)", flags=re.IGNORECASE)),
        ("downtime_hours_by_reason", re.compile(r"(downtime|d[uừ]ng\s*m[aá]y|gi[oờ]\s*d[uừ]ng\s*m[aá]y|th[oờ]i\s*gian\s*d[uừ]ng|breakdown)", flags=re.IGNORECASE)),
        ("otd_pct", re.compile(r"((giao|[đd][oơ]n).*(đ[uú]ng\s*h[aạ]n|đ[uú]ng\s*h[eẹ]n)|on[-\s]*time\s*delivery|\botd\b)", flags=re.IGNORECASE)),
        ("late_order_rate", re.compile(r"([đd][oơ]n.*tr[eễ]|giao.*tr[eễ]|late\s*order|t[yỷ]\s*l[eệ]\s*[đd][oơ]n\s*tr[eễ])", flags=re.IGNORECASE)),
        ("order_lead_time_days", re.compile(r"(lead\s*time.*([đd][oơ]n|giao)|th[oờ]i\s*gian\s*giao\s*th[ựu]c\s*t[eế]|th[oờ]i\s*gian\s*t[ừư]\s*[đd][ặa]t\s*h[aà]ng\s*[đd][ếe]n\s*giao|actual\s*ship\s*lead\s*time)", flags=re.IGNORECASE)),
        # B2 — channel MoM (narrow: channel + comparison/growth signal)
        ("sales_by_channel", re.compile(r"(k[eê]nh.*(t[aă]ng\s*tr[uư][oở]ng|so\s*v[oớ]i|mom|t[aă]ng|gi[aả]m)|(t[aă]ng\s*tr[uư][oở]ng|so\s*s[aá]nh|mom).*k[eê]nh)", flags=re.IGNORECASE)),
        ("sales_revenue", re.compile(r"(doanh\s*thu|revenue|doanh\s*s[oố]|sales|b[aá]n\s*h[aà]ng|t[oổ]ng\s*gi[aá]\s*tr[iị]\s*[đd][oơ]n\s*h[aà]ng|order\s*value)", flags=re.IGNORECASE)),
        # F2 (dev brief 2026-07-11): broadened beyond "công nợ"/"phải thu" to catch
        # bare "nợ" — covers "nợ nhiều nhất" (who owes most), "còn nợ", "dư nợ", all
        # of which contain "nợ" as a standalone word. Previously these fell through
        # to the default sales_revenue KPI (wrong metric entirely).
        ("ar_days_outstanding", re.compile(r"(c[oô]ng\s*n[oợ]|ph[aả]i\s*thu|\bar\b|\bdso\b|accounts\s*receivable|receivables|days\s*outstanding|thu\s*h[oồ]i\s*c[oô]ng\s*n[oợ]|\bn[oợ]\b)", flags=re.IGNORECASE)),
        ("gross_margin_by_sku", re.compile(r"(gross\s*margin|bi[eê]n\s*l[oợ]i\s*nhu[aậ]n|margin|l[oợ]i\s*nhu[aậ]n|profit)", flags=re.IGNORECASE)),
        ("inventory_on_hand_days", re.compile(r"(t[oồ]n\s*kho|inventory\s*days|days\s*on\s*hand|\bdoh\b|stock\s*days)", flags=re.IGNORECASE)),
        ("wip_value", re.compile(r"(\bwip\b|h[aà]ng\s*d[oở]\s*dang|work\s*in\s*progress)", flags=re.IGNORECASE)),
    ],
    "commerce_logistics": [
        ("revenue_by_channel", re.compile(r"(k[eê]nh|online|offline|marketplace|channel).*(doanh\s*thu|revenue|doanh\s*s[oố])|(doanh\s*thu|revenue).*(k[eê]nh|online|offline|marketplace|channel)", flags=re.IGNORECASE)),
        ("revenue_net", re.compile(r"(top.*sku|sku.*doanh\s*thu|s[aả]n\s*ph[aẩ]m.*doanh\s*thu|doanh\s*thu\s*thu[aầ]n|net\s*revenue|net\s*sales|doanh\s*thu|revenue|doanh\s*s[oố])", flags=re.IGNORECASE)),
        ("gross_margin_pct", re.compile(r"(bi[eê]n\s*l[oợ]i\s*nhu[aậ]n|gross\s*margin|margin|t[yỷ]\s*su[aấ]t\s*l[oợ]i\s*nhu[aậ]n)", flags=re.IGNORECASE)),
        ("gross_profit", re.compile(r"(gross\s*profit|l[oợ]i\s*nhu[aậ]n\s*g[oộ]p|l[aã]i\s*g[oộ]p|profit|l[oợ]i\s*nhu[aậ]n)", flags=re.IGNORECASE)),
        ("inventory_turnover", re.compile(r"(v[oò]ng\s*quay\s*t[oồ]n\s*kho|inventory\s*turnover|turnover)", flags=re.IGNORECASE)),
        ("dio", re.compile(r"(\bdio\b|s[oố]\s*ng[aà]y\s*t[oồ]n\s*kho|days\s*inventory)", flags=re.IGNORECASE)),
        ("stockout_rate", re.compile(r"(h[eế]t\s*h[aà]ng|stockout|out\s*of\s*stock|t[oồ]n\s*kho|s[aắ]p\s*h[eế]t|c[oò]n\s*bao\s*nhi[eê]u\s*h[aà]ng|t[oồ]n\s*k-?ho\s*hi[eệ]n\s*t[aạ]i)", flags=re.IGNORECASE)),
        ("aov", re.compile(r"(\baov\b|gi[aá]\s*tr[iị]\s*[dđ][oơ]n|average\s*order)", flags=re.IGNORECASE)),
        ("order_count", re.compile(r"(bao\s*nhi[eê]u\s*[dđ][oơ]n|s[oố]\s*[dđ][oơ]n\s*h[aà]ng|s[oố]\s*l[uư][oợ]ng\s*[dđ][oơ]n|[dđ][eế]m\s*[dđ][oơ]n|t[oổ]ng\s*s[oố]\s*[dđ][oơ]n)", flags=re.IGNORECASE)),
        ("on_time_delivery_pct", re.compile(r"(giao\s*(?:h[aà]ng\s*)?[dđ][uú]ng\s*h[aạ]n|on[-\s]*time\s*delivery|\botd\b|giao\s*h[aà]ng.*ch[aậ]m|tuy[eế]n.*giao|t[yỷ]\s*l[eệ]\s*giao)", flags=re.IGNORECASE)),
        ("driver_otd", re.compile(r"(t[aà]i\s*x[eế]|driver).*(giao|[dđ][oơ]n|otd|on[-\s]*time|[dđ][uú]ng\s*h[aạ]n)", flags=re.IGNORECASE)),
        ("return_rate", re.compile(r"([dđ][oổ]i\s*tr[aả]|return\s*rate|ho[aà]n\s*h[aà]ng|tr[aả]\s*h[aà]ng)", flags=re.IGNORECASE)),
        ("cost_per_delivery", re.compile(r"(chi\s*ph[ií]\s*giao|delivery\s*cost|cost\s*per\s*order)", flags=re.IGNORECASE)),
    ],
    "real_estate_services": [
        ("new_customers", re.compile(r"(kh[aá]ch\s*m[oớ]i|kh[aá]ch\s*h[aà]ng\s*m[oớ]i|new\s*customer|bao\s*nhi[eê]u\s*kh[aá]ch\s*m[oớ]i)", flags=re.IGNORECASE)),
        ("occupancy_rate", re.compile(r"(c[oô]ng\s*su[aấ]t\s*ph[oò]ng|occupancy|\bocc\b|t[yỷ]\s*l[eệ]\s*l[aấ]p\s*[dđ][aầ]y)", flags=re.IGNORECASE)),
        ("revpar", re.compile(r"(revpar|doanh\s*thu.*ph[oò]ng\s*kh[aả]\s*d[uụ]ng|revenue\s*per\s*available\s*room)", flags=re.IGNORECASE)),
        ("adr", re.compile(r"(\badr\b|average\s*daily\s*rate|gi[aá]\s*ph[oò]ng\s*trung\s*b[iì]nh)", flags=re.IGNORECASE)),
        ("agent_productivity", re.compile(r"(agent|m[oô]i\s*gi[oớ]i).*(doanh\s*s[oố]|hi[eệ]u\s*su[aấ]t|n[aă]ng\s*su[aấ]t|deal)|(doanh\s*s[oố]|hi[eệ]u\s*su[aấ]t|n[aă]ng\s*su[aấ]t|deal).*(agent|m[oô]i\s*gi[oớ]i)", flags=re.IGNORECASE)),
        ("units_sold", re.compile(r"(c[aă]n.*b[aá]n|units\s*sold|[dđ][aã]\s*b[aá]n|s[oố]\s*c[aă]n|s[oố]\s*h[oợ]p\s*[dđ][oồ]ng)", flags=re.IGNORECASE)),
        ("recognized_revenue_pct_completion", re.compile(r"(doanh\s*thu\s*ghi\s*nh[aậ]n|recognized\s*revenue|ifrs\s*15|percent\s*of\s*completion|\bpoc\b|doanh\s*thu|revenue)", flags=re.IGNORECASE)),
        ("commission_payout", re.compile(r"(hoa\s*h[oồ]ng|commission|agent\s*commission|ph[ií]\s*m[oô]i\s*gi[oớ]i)", flags=re.IGNORECASE)),
        ("cogs_pct_fnb", re.compile(r"(\bcogs\b|food\s*cost|beverage\s*cost|gi[aá]\s*v[oố]n|chi\s*ph[ií])", flags=re.IGNORECASE)),
        ("pipeline_coverage", re.compile(r"(pipeline|ph[uủ]\s*pipeline|booking\s*pipeline)", flags=re.IGNORECASE)),
        ("conversion_rate", re.compile(r"(conversion|t[yỷ]\s*l[eệ]\s*chuy[eể]n\s*[dđ][oổ]i|booking\s*to\s*sale|t[yỷ]\s*l[eệ]\s*ch[oố]t)", flags=re.IGNORECASE)),
        ("sell_through_rate", re.compile(r"(sell\s*through|t[yỷ]\s*l[eệ]\s*h[aấ]p\s*th[uụ]|absorption|t[yỷ]\s*l[eệ]\s*b[aá]n)", flags=re.IGNORECASE)),
        ("asp", re.compile(r"(\basp\b|gi[aá]\s*b[aá]n\s*trung\s*b[iì]nh|average\s*selling\s*price)", flags=re.IGNORECASE)),
    ],
}

LEGACY_KPI_TEMPLATE_MAP = {
    "mechanical_manufacturing": {
        "revenue": "sales_revenue",
        "cost": "gross_margin_by_sku",
        "profit": "gross_margin_by_sku",
        "margin": "gross_margin_by_sku",
        "billing_gap": "ar_days_outstanding",
        "asset_downtime_hours": "downtime_hours_by_reason",
    },
    "commerce_logistics": {
        "revenue": "revenue_net",
        "cost": "cost_per_delivery",
        "profit": "gross_profit",
        "margin": "gross_margin_pct",
    },
    "real_estate_services": {
        "revenue": "recognized_revenue_pct_completion",
        "cost": "cogs_pct_fnb",
        "profit": "recognized_revenue_pct_completion",
        "margin": "cogs_pct_fnb",
        "project_value": "asp",
    },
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

COMPILER_FIRST_INTENTS = {
    "vendor",
    "asset",
    "work_package",
    "employee",
    "business_unit",
    "service_type",
}

ENTITY_TYPE_TO_DIMENSION = dict(REGISTRY.entity_type_to_dimension)
SUPPORTED_INTENTS = set(REGISTRY.entity_by_type.keys()) | {"generic"}


@functools.lru_cache(maxsize=None)
def _supported_intents_for_template(template: str) -> frozenset[str]:
    resolved_template = str(template or "").strip() or "heavy_industry"
    try:
        ddl = load_template_schema_ddl(resolved_template).lower()
    except Exception:
        return frozenset(SUPPORTED_INTENTS)

    supported = {"generic"}
    for intent, dimension in ENTITY_TYPE_TO_DIMENSION.items():
        if re.search(rf"\b{re.escape(str(dimension or '').lower())}\b", ddl):
            supported.add(intent)
    return frozenset(supported)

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


# ───── KPI / metric resolution ────────────────────────────────────────────────

@functools.lru_cache(maxsize=16)
def allowed_metrics_for_org(org_id: str) -> frozenset[str]:
    """Per-org allowed KPI set; lru-cached so each org pays the YAML read once per process."""
    return frozenset(allowed_metric_names()) | frozenset(KPI_KEYWORDS.keys()) | {"contract_count"}


def get_allowed_metrics() -> frozenset[str]:
    try:
        from request_context import get_current_org_id
        org_id = get_current_org_id()
    except Exception:
        org_id = "default"
    return allowed_metrics_for_org(org_id)


def default_kpi_for_intent(intent: str) -> str:
    normalized_intent = str(intent or "").strip().lower()
    return DEFAULT_KPI_BY_INTENT.get(normalized_intent, DEFAULT_KPI_BY_INTENT["generic"])


def dimension_for_intent(intent: str) -> list[str]:
    dimension = ENTITY_TYPE_TO_DIMENSION.get(intent)
    if dimension:
        return [dimension]
    return []


def metric_expr(metric: str) -> str:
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


# ───── Demo question detectors (hardcoded patterns for the 9-Q demo script) ───

def is_demo_q1_top_profit(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        "top 5" in q
        and ("du an" in q or "project" in q)
        and ("loi nhuan" in q or "li nhun" in qc or "profit" in q)
        and ("quy 1" in q or "q1" in q or "quarter 1" in q)
        and "2024" in q
    )


def is_demo_q2_customer_share(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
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


def is_demo_q3_customer_unpaid(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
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


def is_demo_q4_cost_spike(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        ("chi phi" in q or "chi ph" in qc or "cost" in q)
        and ("20" in q)
        and ("6 thang" in q or "6 month" in q or "6" in q)
        and ("thang truoc" in q or "thng trc" in qc or "month before" in q or "dot bien" in q or "spike" in q)
    )


def is_demo_q5_progress_billing_mismatch(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        ("tre tien do" in q or "cham tien do" in q or "tr tin " in qc or "delay" in q)
        and ("15" in q)
        and "billing" in q
        and ("khong tuong xung" in q or "khong phu hop" in q or "khng tng xng" in qc or "mismatch" in q)
    )


def is_demo_q6_causal(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        ("doanh thu" in q or "doanh thu" in qc or "revenue" in q)
        and ("thang 3" in q or "thng 3" in qc or "month 3" in q or " 3 " in f" {q} ")
        and ("thang 2" in q or "thng 2" in qc or "month 2" in q or " 2 " in f" {q} ")
        and ("active" in q or "hop dong" in q or "hp dng" in qc or "contract" in q)
    )


def is_demo_q7_bu_compare(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        "offshore" in q
        and "onshore" in q
        and "marine" in q
        and ("bien loi nhuan" in q or "bin li nhun" in qc or "margin" in q)
        and ("thu hoi cong no" in q or "thu hi cng n" in qc or "collection" in q or "cong no" in q)
    )


def is_demo_q8_board_report(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        ("bao cao" in q or "bo co" in qc or "report" in q)
        and ("ban giam doc" in q or "ban gim c" in qc or "board" in q)
        and ("top 3" in q)
        and ("rui ro" in q or "ri ro" in qc or "risk" in q)
    )


def is_demo_q9_meta_oracle(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
    return (
        ("giao ban" in q or "gio ban" in qc or "monthly meeting" in q)
        and ("ban tai chinh" in q or "ban ti chnh" in qc or "finance" in q)
        and ("cau hoi" in q or "cu hi" in qc or "question" in q)
    )


def is_strict_demo_q2_customer_share(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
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


def is_strict_demo_q3_customer_unpaid(question: str) -> bool:
    q = normalize_text(question)
    qc = normalize_compact(question)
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


def is_strict_demo_script_question(question: str) -> bool:
    return (
        is_demo_q1_top_profit(question)
        or is_strict_demo_q2_customer_share(question)
        or is_strict_demo_q3_customer_unpaid(question)
        or is_demo_q4_cost_spike(question)
        or is_demo_q5_progress_billing_mismatch(question)
        or is_demo_q6_causal(question)
        or is_demo_q7_bu_compare(question)
        or is_demo_q8_board_report(question)
        or is_demo_q9_meta_oracle(question)
    )


def should_use_demo_script_plan(question: str) -> bool:
    from config import settings  # local import to avoid module-load order dependency
    # The demo-script plans (q1..q9) are heavy_industry fixtures with hardcoded
    # heavy intents/KPIs. They must never sit on a non-heavy (pilot) path — a canned
    # heavy plan would silently mis-serve the tenant. Demo is demo-only. (No-context
    # callers default to heavy_industry, so the demo 9q + DEMO_SCRIPT_MODE are
    # unaffected; only real non-heavy tenants are gated out.)
    if get_current_org_template() != "heavy_industry":
        return False
    return bool(settings.DEMO_SCRIPT_MODE or is_strict_demo_script_question(question))


# ───── Intent / mode / time-grain / detail / limit / KPI detection ────────────

def detect_intent(question: str, primary_intent: str | None) -> str:
    search_text = match_text(question)
    supported_intents = _supported_intents_for_template(get_current_org_template())
    if primary_intent in supported_intents:
        return primary_intent
    if "business_unit" in supported_intents and re.search(r"\b(offshore|onshore|marine)\b", search_text, flags=re.IGNORECASE):
        return "business_unit"
    for key, pattern in INTENT_PATTERN.items():
        if key not in supported_intents:
            continue
        if pattern.search(search_text):
            return key
    return "generic"


def detect_mode(question: str) -> str:
    search_text = match_text(question)
    # Prioritize explicit detail/breakdown requests before generic ranking cues.
    if MODE_PATTERN["breakdown"].search(search_text):
        return "breakdown"
    for key, pattern in MODE_PATTERN.items():
        if pattern.search(search_text):
            return key
    return "generic"


def detect_time_grain(question: str) -> str:
    q = match_text(question).lower()
    # Day grain is checked FIRST: "... theo ngày trong tháng gần nhất" wants a
    # day-grain series WITHIN the latest month — day is the bucket, the month is
    # only the window. A bare "ngay" (≈ "immediately") must not trip it, so
    # require a grain phrase (theo/hàng/mỗi/từng ngày | daily | per/by day).
    if re.search(r"theo\s*ng[aà]y|h[aà]ng\s*ng[aà]y|m[oỗ]i\s*ng[aà]y|t[uừ]ng\s*ng[aà]y|\bdaily\b|per\s*day|by\s*day", q):
        return "day"
    if "quý" in q or "quy" in q or "quarter" in q:
        return "quarter"
    if "năm" in q or "nam" in q or "year" in q:
        return "year"
    if "tháng" in q or "thang" in q or "month" in q:
        return "month"
    return "none"


def is_temporal_refinement_candidate(question: str) -> bool:
    return bool(TEMPORAL_REFINEMENT_PATTERN.search(match_text(question)))


def detect_detail_level(question: str, query_mode: str) -> str:
    search_text = match_text(question)
    if query_mode == "breakdown":
        return "detail"
    if re.search(r"(chi\s*tiet|chi\s*tiết|day\s*du|đầy\s*đủ|toan\s*bo|toàn\s*bộ|full\s*detail)", search_text, flags=re.IGNORECASE):
        return "detail"
    return "summary"


def detect_limit(question: str) -> int:
    search_text = match_text(question)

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

    # "5 ban nào có nhiều nhiệm vụ nhất?" — a leading count with a ranking cue.
    # The cardinal pattern above only knows heavy_industry nouns, so on every
    # other template this fell back to 20 and quietly showed four times what the
    # question asked for. The count must LEAD the question and a superlative must
    # be present, so a measurement further in ("quá hạn trên 6 tháng") is not read
    # as a row count.
    leading_match = re.search(
        r"^\s*(?:cho\s*toi\s*|cho\s*tôi\s*|xem\s*|liet\s*ke\s*|liệt\s*kê\s*)?(\d+)\s+[^\d\s]",
        search_text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if leading_match and re.search(r"\bnhat\b|\bnhất\b", search_text, flags=re.IGNORECASE):
        value = int(leading_match.group(1))
        return max(1, min(100, value))

    return 20


def is_ascending_rank_question(question: str) -> bool:
    # "ít nhất"/"thấp nhất" as strictly adjacent words misses the equally natural
    # "X nào có ÍT <measured noun> NHẤT" ("… fewest TASKS", "… lowest ORDERS…") —
    # the measured noun sits between "ít" and "nhất". Allow up to 3 words between.
    return bool(
        re.search(
            r"(thap\s*nhat|thấp\s*nhất|it\s*nhat|ít\s*nhất|nho\s*nhat|nhỏ\s*nhất|lowest|min(?:imum)?|"
            r"\bit\b(?:\s+\S+){0,5}\s+nhat\b|\bít\b(?:\s+\S+){0,5}\s+nhất\b)",
            match_text(question),
            flags=re.IGNORECASE,
        )
    )


def is_contract_type_count_question(question: str) -> bool:
    search_text = match_text(question)
    has_count = re.search(r"(bao\s*nhieu|bao\s*nhiêu|so\s*luong|số\s*lượng|count)", search_text, flags=re.IGNORECASE)
    has_contract = re.search(r"(hop\s*dong|hợp\s*đồng|contract)", search_text, flags=re.IGNORECASE)
    has_type = re.search(r"(theo\s*tung\s*loai|theo\s*từng\s*loại|theo\s*loai|theo\s*loại|loai|loại|type)", search_text, flags=re.IGNORECASE)
    return bool(has_count and has_contract and has_type)


def detect_kpis(question: str, *, intent: str = "generic") -> list[str]:
    search_text = match_text(question)
    template = get_current_org_template()

    # Org Memory metric_definition injection: tenant-specific term → KPI mapping
    # takes priority over default keyword matching.
    try:
        from org_memory_store import get_approved
        from request_context import get_current_org_id
        tenant = get_current_org_id("default")
        metric_defs = get_approved(tenant_id=tenant, category="metric_definition")
        org_memory_matches: list[str] = []
        for entry in metric_defs:
            entry_key = str(entry.get("key", "")).lower()
            entry_aliases = [a.lower() for a in entry.get("aliases", [])]
            all_terms = [entry_key] + entry_aliases
            for term in all_terms:
                # Match complete terms, not arbitrary substrings. The seeded
                # inventory alias "ton" must not match "tong" in "Tổng AR".
                if term and re.search(
                    rf"(?<!\w){re.escape(term)}(?!\w)",
                    search_text,
                    flags=re.IGNORECASE,
                ):
                    canonical_kpi = entry.get("value", entry.get("key", ""))
                    if canonical_kpi:
                        org_memory_matches.append(canonical_kpi)
                    break
        if org_memory_matches:
            return list(dict.fromkeys(org_memory_matches))[:3]
    except Exception:
        pass

    template_matches: list[str] = []
    for kpi_name, pattern in TEMPLATE_KPI_KEYWORDS.get(template, []):
        if pattern.search(search_text):
            template_matches.append(kpi_name)
    if template_matches:
        return list(dict.fromkeys(template_matches))[:3]

    selected: list[str] = []
    for kpi_name, pattern in KPI_KEYWORDS.items():
        if pattern.search(search_text):
            selected.append(LEGACY_KPI_TEMPLATE_MAP.get(template, {}).get(kpi_name, kpi_name))
    if selected:
        selected = sorted(set(selected), key=lambda name: KPI_PRIORITY.get(name, 99))
        return selected[:3]
    return []


# ───── Refinement / follow-up detection ───────────────────────────────────────

def is_refinement_candidate(question: str) -> bool:
    search_text = match_text(question)
    is_temporal_refinement = is_temporal_refinement_candidate(question)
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


def is_refinement_compatible_with_previous(question: str, previous_plan: QueryPlan) -> bool:
    search_text = match_text(question)

    supported_intents = _supported_intents_for_template(get_current_org_template())
    explicit_intents = {
        intent for intent, pattern in INTENT_PATTERN.items() if pattern.search(search_text)
        if intent in supported_intents
    }
    if explicit_intents and previous_plan.intent not in explicit_intents:
        return False

    mentioned_kpis = {
        kpi_name for kpi_name, pattern in KPI_KEYWORDS.items() if pattern.search(search_text)
    }
    # Global KPI_KEYWORDS is heavy_industry-oriented and misses template KPIs
    # (oee/production_yield/downtime/...). Union in the current template's
    # patterns so a topic switch on a non-heavy template is detected — otherwise
    # mentioned_kpis stays empty and a fresh topic is mistaken for a refinement.
    try:
        template = get_current_org_template()
    except Exception:
        template = ""
    for kpi_name, pattern in TEMPLATE_KPI_KEYWORDS.get(template, []):
        if pattern.search(search_text):
            mentioned_kpis.add(kpi_name)
    previous_kpis = set(previous_plan.kpis or [])
    if mentioned_kpis and previous_kpis and not mentioned_kpis.issubset(previous_kpis):
        return False

    return True


def is_refinement_only_followup(question: str, previous_plan: QueryPlan | None = None) -> bool:
    if not is_refinement_candidate(question):
        return False

    if previous_plan is None:
        return True

    if not is_refinement_compatible_with_previous(question, previous_plan):
        return False

    return True
