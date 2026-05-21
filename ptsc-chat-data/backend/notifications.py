"""Email notification layer — Resend SDK wrapper.

One function per template. All sends are audit-logged.
Transactional emails (password reset, billing alerts) bypass marketing opt-in checks.
Marketing emails check org_members.marketing_opt_in before calling Resend.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any

from config import settings
from observability import utcnow_iso
from operational_store import OperationalStore

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates" / "emails"

# Industry → human label for Day 3 email
_INDUSTRY_LABEL = {
    "heavy_industry": "Công nghiệp nặng / Dầu khí / EPC",
    "commerce_logistics": "Thương mại & Logistics",
    "real_estate_services": "Bất động sản & Dịch vụ",
    "mechanical_manufacturing": "Sản xuất Cơ khí",
}

# Starter questions per industry for Day 3 email
_STARTER_QUESTIONS: dict[str, list[str]] = {
    "heavy_industry": [
        "Top 5 dự án có lợi nhuận cao nhất quý này?",
        "Dự án nào có chi phí tăng đột biến trên 20% so với tháng trước?",
        "Khách hàng nào chiếm tỷ trọng doanh thu lớn nhất?",
    ],
    "commerce_logistics": [
        "SKU nào có nguy cơ hết hàng trong 7 ngày tới?",
        "Tài xế nào có tỷ lệ giao hàng thất bại cao nhất 30 ngày qua?",
        "Kênh bán nào tăng trưởng tốt nhất tháng này?",
    ],
    "real_estate_services": [
        "Dự án nào còn nhiều căn available nhất hiện tại?",
        "Agent nào có doanh số cao nhất tháng này?",
        "RevPAR tuần qua của từng dự án là bao nhiêu?",
    ],
    "mechanical_manufacturing": [
        "OEE của từng máy tháng này — máy nào đang thấp nhất?",
        "Tỷ lệ sản phẩm lỗi theo SKU tháng qua là bao nhiêu?",
        "Khách hàng nào đang có công nợ quá hạn trên 60 ngày?",
    ],
}


def _load_template(template_id: str) -> dict[str, str]:
    path = _TEMPLATES_DIR / f"{template_id}.md"
    if not path.exists():
        raise FileNotFoundError(f"Email template not found: {path}")
    content = path.read_text(encoding="utf-8")
    # Parse frontmatter (--- block at top)
    lines = content.split("\n")
    meta: dict[str, str] = {}
    body_start = 0
    if lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], 1):
            if line.strip() == "---":
                body_start = i + 1
                break
            if ":" in line:
                key, _, val = line.partition(":")
                meta[key.strip()] = val.strip().strip('"')
    body = "\n".join(lines[body_start:]).strip()
    meta["body"] = body
    return meta


def _render(template: str, context: dict[str, Any]) -> str:
    for key, value in context.items():
        template = template.replace(f"{{{{{key}}}}}", str(value))
    return template


def _send_email(*, to: str, subject: str, html: str, from_email: str | None = None) -> dict[str, Any]:
    """Call Resend API. Returns response dict or raises on failure."""
    import resend
    resend.api_key = str(settings.RESEND_API_KEY or "")
    if not resend.api_key:
        return {"id": "dry-run", "dry_run": True}
    sender = from_email or str(settings.EMAIL_FROM or "noreply@orca.thegeng.com")
    params: resend.Emails.SendParams = {
        "from": sender,
        "to": [to],
        "subject": subject,
        "html": html,
    }
    resp = resend.Emails.send(params)
    return dict(resp)


def _audit_send(
    *,
    org_id: str,
    user_id: str,
    template_id: str,
    to_email: str,
    resend_id: str,
) -> None:
    try:
        store = OperationalStore(str(settings.DB_PATH))
        store.append_audit_log({
            "tenant_id": org_id,
            "user_id": user_id,
            "action": f"email.{template_id}",
            "source": "notifications",
            "query_id": resend_id,
            "created_at": utcnow_iso(),
        })
    except Exception:
        pass  # audit failure never blocks email delivery


def _markdown_to_html(md: str) -> str:
    """Minimal markdown → HTML (no external dep required)."""
    import re
    html = md
    # Headers
    html = re.sub(r"^## (.+)$", r"<h2>\1</h2>", html, flags=re.MULTILINE)
    html = re.sub(r"^# (.+)$", r"<h1>\1</h1>", html, flags=re.MULTILINE)
    # Bold
    html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
    # Links
    html = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', html)
    # Checkboxes / list items
    html = re.sub(r"^✅ (.+)$", r"<p>✅ \1</p>", html, flags=re.MULTILINE)
    # Table rows (simple)
    lines = html.split("\n")
    out = []
    in_table = False
    for line in lines:
        if line.startswith("|") and "|" in line[1:]:
            if not in_table:
                out.append("<table>")
                in_table = True
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue  # separator row
            out.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
        else:
            if in_table:
                out.append("</table>")
                in_table = False
            out.append(line)
    if in_table:
        out.append("</table>")
    html = "\n".join(out)
    # Paragraphs
    html = re.sub(r"\n\n+", "</p><p>", html)
    html = f"<p>{html}</p>"
    html = re.sub(r"<p>\s*<(h[12]|table|tr)", r"<\1", html)
    return f"<html><body style='font-family:sans-serif;max-width:600px;margin:40px auto'>{html}</body></html>"


def _make_unsubscribe_url(user_id: str, org_id: str) -> str:
    base = str(settings.APP_BASE_URL or "http://localhost:8000").rstrip("/")
    token = _sign_unsubscribe_token(user_id, org_id)
    return f"{base}/api/users/me/unsubscribe?token={token}"


def _sign_unsubscribe_token(user_id: str, org_id: str, ttl_days: int = 30) -> str:
    expiry = int(time.time()) + ttl_days * 86400
    payload = f"{user_id}:{org_id}:{expiry}"
    secret = str(settings.UNSUBSCRIBE_TOKEN_SECRET or settings.SUPABASE_JWT_SECRET or "orca-unsub-secret")
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    import base64
    token_data = f"{payload}:{sig}"
    return base64.urlsafe_b64encode(token_data.encode()).decode()


def verify_unsubscribe_token(token: str) -> tuple[str, str] | None:
    """Returns (user_id, org_id) if token is valid, else None."""
    import base64
    try:
        decoded = base64.urlsafe_b64decode(token.encode()).decode()
        parts = decoded.rsplit(":", 1)
        if len(parts) != 2:
            return None
        payload, sig = parts
        secret = str(settings.UNSUBSCRIBE_TOKEN_SECRET or settings.SUPABASE_JWT_SECRET or "orca-unsub-secret")
        expected_sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_sig, sig):
            return None
        p_parts = payload.split(":")
        if len(p_parts) != 3:
            return None
        user_id, org_id, expiry_str = p_parts
        if int(time.time()) > int(expiry_str):
            return None
        return user_id, org_id
    except Exception:
        return None


def _build_context(
    org: dict[str, Any],
    user_id: str,
    user_email: str,
    template_id: str,
) -> dict[str, Any]:
    industry = str(org.get("industry") or "heavy_industry")
    org_id = str(org.get("org_id") or "default")
    created_at = str(org.get("created_at") or "")
    days_used = 0
    if created_at:
        import datetime
        try:
            created = datetime.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            days_used = max(0, (datetime.datetime.now(datetime.timezone.utc) - created).days)
        except Exception:
            pass

    app_url = str(settings.APP_BASE_URL or "https://app.orca.ai")
    pricing_url = f"{app_url.rstrip('/')}/pricing"

    # Day 3: build starter questions list
    questions = _STARTER_QUESTIONS.get(industry, _STARTER_QUESTIONS["heavy_industry"])
    starter_q_md = "\n".join(f"**{i+1}.** {q}" for i, q in enumerate(questions[:3]))

    # Trial end date (14 days after signup)
    trial_end = ""
    if created_at:
        try:
            import datetime
            created = datetime.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            trial_end = (created + datetime.timedelta(days=14)).strftime("%d/%m/%Y")
        except Exception:
            pass

    pilot_end = ""
    pilot_grace_end = ""
    pilot_expires_at = str(org.get("pilot_expires_at") or "")
    if pilot_expires_at:
        try:
            import datetime

            pilot_dt = datetime.datetime.fromisoformat(pilot_expires_at.replace("Z", "+00:00"))
            pilot_end = pilot_dt.strftime("%d/%m/%Y")
            pilot_grace_end = (pilot_dt + datetime.timedelta(days=7)).strftime("%d/%m/%Y")
        except Exception:
            pass

    return {
        "org_name": str(org.get("org_name") or org_id),
        "industry_label": _INDUSTRY_LABEL.get(industry, industry),
        "app_url": app_url,
        "pricing_url": pricing_url,
        "support_email": str(settings.SUPPORT_EMAIL or "brian.nguyen@thegeng.com"),
        "support_phone": str(settings.SUPPORT_PHONE or "+84 347 670 303"),
        "sender_address": str(settings.SUPPORT_ADDRESS or "ORCA AI · Hồ Chí Minh, Việt Nam"),
        "unsubscribe_url": _make_unsubscribe_url(user_id, org_id),
        "starter_questions": starter_q_md,
        "days_used": str(days_used),
        "trial_end_date": trial_end,
        "pilot_end_date": pilot_end,
        "pilot_grace_end_date": pilot_grace_end,
    }


_TIER_LABELS = {
    "starter": "ORCA Starter",
    "growth": "ORCA Growth",
    "business": "ORCA Business",
}

_TIER_FEATURE_LABELS = {
    "chat": "Chat hỏi đáp dữ liệu",
    "1_template": "1 template ngành",
    "data_import": "Nhập dữ liệu Excel",
    "all_templates": "Tất cả template ngành",
    "kpi_editor": "Tùy chỉnh KPI",
    "personas": "Personas điều hành",
    "priority_support": "Hỗ trợ ưu tiên",
    "audit_export": "Xuất audit log",
    "tenant_isolation_dedicated": "Cô lập dữ liệu riêng",
}


def _fmt_int(value: Any) -> str:
    try:
        return f"{int(value):,}".replace(",", ".")
    except Exception:
        return str(value or "—")


def send_subscription_welcome(
    *,
    org: dict[str, Any],
    user_id: str,
    user_email: str,
    tier: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send the post-activation subscription detail email (transactional)."""
    from activation import TIER_FEATURES, TIER_SEAT_LIMITS
    from billing import pricing_catalog

    tier_norm = str(tier or "").strip().lower()
    plan = next((p for p in pricing_catalog() if str(p.get("slug")) == tier_norm), {}) or {}
    features = TIER_FEATURES.get(tier_norm, [])
    features_list = ", ".join(_TIER_FEATURE_LABELS.get(f, f) for f in features) or "—"

    context = {
        "org_name": str(org.get("org_name") or org.get("org_id") or "Workspace"),
        "tier_label": _TIER_LABELS.get(tier_norm, f"ORCA {tier_norm.capitalize()}"),
        "monthly_query_limit": _fmt_int(plan.get("monthly_query_limit")),
        "seat_limit": _fmt_int(plan.get("seat_limit") or TIER_SEAT_LIMITS.get(tier_norm)),
        "rag_doc_limit": _fmt_int(plan.get("rag_doc_limit")),
        "features_list": features_list,
        "app_url": str(settings.APP_BASE_URL or "https://app.orca.ai"),
        "support_email": str(settings.SUPPORT_EMAIL or "brian.nguyen@thegeng.com"),
        "support_phone": str(settings.SUPPORT_PHONE or "+84 347 670 303"),
        "sender_address": str(settings.SUPPORT_ADDRESS or "ORCA AI · Hồ Chí Minh, Việt Nam"),
    }

    tmpl = _load_template("subscription_welcome")
    subject = _render(tmpl.get("subject", "Kích hoạt thành công — ORCA"), context)
    body_html = _markdown_to_html(_render(tmpl.get("body", ""), context))

    if dry_run or not str(settings.RESEND_API_KEY or "").strip():
        result: dict[str, Any] = {"id": "dry-run-subscription_welcome", "dry_run": True}
    else:
        result = _send_email(to=user_email, subject=subject, html=body_html)

    if not dry_run:
        _audit_send(
            org_id=str(org.get("org_id") or "default"),
            user_id=user_id,
            template_id="subscription_welcome",
            to_email=user_email,
            resend_id=str(result.get("id") or ""),
        )
    return result


def send_lifecycle_email(
    *,
    template_id: str,
    org: dict[str, Any],
    user_id: str,
    user_email: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send one lifecycle email and audit-log it. Returns send result."""
    tmpl = _load_template(template_id)
    context = _build_context(org, user_id, user_email, template_id)
    subject = _render(tmpl.get("subject", f"ORCA AI — {template_id}"), context)
    body_md = _render(tmpl.get("body", ""), context)
    body_html = _markdown_to_html(body_md)

    if dry_run or not str(settings.RESEND_API_KEY or "").strip():
        result: dict[str, Any] = {"id": f"dry-run-{template_id}", "dry_run": True}
    else:
        result = _send_email(to=user_email, subject=subject, html=body_html)

    org_id = str(org.get("org_id") or "default")
    resend_id = str(result.get("id") or "")
    if not dry_run:
        _audit_send(
            org_id=org_id,
            user_id=user_id,
            template_id=template_id,
            to_email=user_email,
            resend_id=resend_id,
        )
    return result
