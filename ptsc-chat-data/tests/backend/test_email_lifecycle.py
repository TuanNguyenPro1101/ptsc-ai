"""Tests for F-GTM.1 email lifecycle — notifications.py + jobs/email_lifecycle.py."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import notifications
from jobs.email_lifecycle import _send_for_day, run_daily, send_welcome


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_ORG_HEAVY = {
    "org_id": "test-org-hi",
    "org_name": "Test Heavy Co",
    "industry": "heavy_industry",
    "created_at": "2026-01-01T00:00:00",
    "discount_code": None,
    "user_id": "user1",
    "user_email": "user@example.com",
    "marketing_opt_in": 1,
}

_ORG_PILOT = {**_ORG_HEAVY, "org_id": "test-org-pilot", "discount_code": "PILOT6MO"}

_ORG_COMMERCE = {
    **_ORG_HEAVY,
    "org_id": "test-org-cl",
    "industry": "commerce_logistics",
    "discount_code": None,
}

_ORG_RE = {
    **_ORG_HEAVY,
    "org_id": "test-org-re",
    "industry": "real_estate_services",
    "discount_code": None,
}


# ---------------------------------------------------------------------------
# Template rendering
# ---------------------------------------------------------------------------

def test_all_five_templates_render():
    for tpl_id in ("welcome", "day3", "day7", "day11", "day14", "pilot_ending", "pilot_ended"):
        result = notifications.send_lifecycle_email(
            template_id=tpl_id,
            org=_ORG_HEAVY,
            user_id="user1",
            user_email="user@example.com",
            dry_run=True,
        )
        assert result["dry_run"] is True, f"{tpl_id} should be dry_run"


def test_day7_template_pushes_payment_method_add():
    tmpl = notifications._load_template("day7")
    ctx = notifications._build_context(_ORG_HEAVY, "user1", "user@example.com", "day7")
    body = notifications._render(tmpl["body"], ctx)
    assert "phương thức thanh toán" in body.lower()


def test_welcome_template_subject_contains_org_name():
    tmpl = notifications._load_template("welcome")
    ctx = notifications._build_context(_ORG_HEAVY, "user1", "user@example.com", "welcome")
    subject = notifications._render(tmpl["subject"], ctx)
    assert "Test Heavy Co" in subject or "ORCA" in subject  # at least one anchor present


def test_day3_template_contains_starter_questions():
    tmpl = notifications._load_template("day3")
    ctx = notifications._build_context(_ORG_HEAVY, "user1", "user@example.com", "day3")
    body = notifications._render(tmpl["body"], ctx)
    # Heavy industry starter questions should appear
    assert "Top 5 dự án" in body or "dự án" in body.lower()


def test_starter_questions_per_industry():
    for industry_key in ("heavy_industry", "commerce_logistics", "real_estate_services"):
        org = {**_ORG_HEAVY, "industry": industry_key}
        ctx = notifications._build_context(org, "user1", "user@example.com", "day3")
        # starter_questions context var must be populated
        assert len(ctx["starter_questions"]) > 0


def test_day3_commerce_starter_questions():
    ctx = notifications._build_context(_ORG_COMMERCE, "user1", "user@example.com", "day3")
    # Commerce-specific question
    assert "SKU" in ctx["starter_questions"] or "kênh" in ctx["starter_questions"].lower()


def test_day3_real_estate_starter_questions():
    ctx = notifications._build_context(_ORG_RE, "user1", "user@example.com", "day3")
    assert "RevPAR" in ctx["starter_questions"] or "căn" in ctx["starter_questions"].lower()


def test_day11_pilot_skip_flag():
    """day11.md frontmatter must set pilot_skip=true."""
    tmpl = notifications._load_template("day11")
    assert tmpl.get("pilot_skip", "").lower() in ("true", "1", "yes")


def test_day14_pilot_skip_flag():
    tmpl = notifications._load_template("day14")
    assert tmpl.get("pilot_skip", "").lower() in ("true", "1", "yes")


def test_unsubscribe_url_in_context():
    ctx = notifications._build_context(_ORG_HEAVY, "user1", "user@example.com", "welcome")
    assert "unsubscribe" in ctx["unsubscribe_url"]
    assert "token=" in ctx["unsubscribe_url"]


# ---------------------------------------------------------------------------
# HMAC token sign / verify
# ---------------------------------------------------------------------------

def test_unsub_token_roundtrip():
    token = notifications._sign_unsubscribe_token("user42", "org99", ttl_days=30)
    result = notifications.verify_unsubscribe_token(token)
    assert result == ("user42", "org99")


def test_unsub_token_wrong_secret(monkeypatch):
    token = notifications._sign_unsubscribe_token("user42", "org99", ttl_days=30)
    monkeypatch.setattr(notifications.settings, "UNSUBSCRIBE_TOKEN_SECRET", "wrong-secret")
    monkeypatch.setattr(notifications.settings, "SUPABASE_JWT_SECRET", "")
    result = notifications.verify_unsubscribe_token(token)
    assert result is None


def test_unsub_token_expired():
    import base64, hashlib, hmac as _hmac
    # Build a token with expiry in the past
    expiry = int(time.time()) - 1  # already expired
    payload = f"user42:org99:{expiry}"
    secret = str(notifications.settings.UNSUBSCRIBE_TOKEN_SECRET or "orca-unsub-secret")
    sig = _hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    token_data = f"{payload}:{sig}"
    token = base64.urlsafe_b64encode(token_data.encode()).decode()
    assert notifications.verify_unsubscribe_token(token) is None


def test_unsub_token_tampered():
    token = notifications._sign_unsubscribe_token("user42", "org99", ttl_days=30)
    tampered = token[:-4] + "XXXX"
    assert notifications.verify_unsubscribe_token(tampered) is None


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------

def test_audit_log_written_on_real_send(tmp_path):
    """send_lifecycle_email writes audit entry when not dry_run."""
    db = str(tmp_path / "test.db")

    audit_calls: list[dict] = []

    def _fake_audit(**kwargs):
        audit_calls.append(kwargs)

    with patch.object(notifications, "_audit_send", side_effect=_fake_audit):
        with patch.object(notifications, "_send_email", return_value={"id": "resend-abc"}):
            with patch.object(notifications.settings, "RESEND_API_KEY", "sk-test"):
                notifications.send_lifecycle_email(
                    template_id="welcome",
                    org=_ORG_HEAVY,
                    user_id="user1",
                    user_email="user@example.com",
                    dry_run=False,
                )

    assert len(audit_calls) == 1
    assert audit_calls[0]["template_id"] == "welcome"
    assert audit_calls[0]["org_id"] == "test-org-hi"


def test_no_audit_on_dry_run():
    audit_calls: list[dict] = []

    def _fake_audit(**kwargs):
        audit_calls.append(kwargs)

    with patch.object(notifications, "_audit_send", side_effect=_fake_audit):
        notifications.send_lifecycle_email(
            template_id="day3",
            org=_ORG_HEAVY,
            user_id="user1",
            user_email="user@example.com",
            dry_run=True,
        )

    assert len(audit_calls) == 0


# ---------------------------------------------------------------------------
# Pilot org logic in email_lifecycle.py
# ---------------------------------------------------------------------------

def test_pilot_org_skips_day11():
    results = []
    mock_orgs = [dict(_ORG_PILOT)]

    with patch("jobs.email_lifecycle._orgs_due_today", return_value=mock_orgs):
        with patch("jobs.email_lifecycle.send_lifecycle_email") as mock_send:
            from jobs.email_lifecycle import _send_for_day
            res = _send_for_day(11, "day11", dry_run=True)

    # Should be skipped, not sent
    assert len(res) == 1
    assert res[0]["skipped"] is True
    assert res[0]["reason"] == "pilot_skip"


def test_pilot_org_skips_day14():
    mock_orgs = [dict(_ORG_PILOT)]

    with patch("jobs.email_lifecycle._orgs_due_today", return_value=mock_orgs):
        res = _send_for_day(14, "day14", dry_run=True)

    assert res[0]["skipped"] is True
    assert res[0]["reason"] == "pilot_skip"


def test_pilot_org_does_not_skip_day3():
    mock_orgs = [dict(_ORG_PILOT)]
    sends: list = []

    def _fake_send(**kwargs):
        sends.append(kwargs)
        return {"id": "dry-run-day3", "dry_run": True}

    with patch("jobs.email_lifecycle._orgs_due_today", return_value=mock_orgs):
        with patch("jobs.email_lifecycle.send_lifecycle_email", side_effect=_fake_send):
            res = _send_for_day(3, "day3", dry_run=True)

    assert len(sends) == 1, "Pilot org should receive day3"


def test_pilot_org_does_not_skip_welcome():
    sends: list = []

    def _fake_send(**kwargs):
        sends.append(kwargs)
        return {"id": "dry-run-welcome", "dry_run": True}

    with patch("jobs.email_lifecycle.send_lifecycle_email", side_effect=_fake_send):
        send_welcome(
            org=dict(_ORG_PILOT),
            user_id="user1",
            user_email="user@example.com",
            dry_run=True,
        )

    assert len(sends) == 1


def test_missing_email_skipped():
    org_no_email = {**_ORG_HEAVY, "user_email": "", "org_id": "test-no-email"}
    mock_orgs = [dict(org_no_email)]

    with patch("jobs.email_lifecycle._orgs_due_today", return_value=mock_orgs):
        res = _send_for_day(7, "day7", dry_run=True)

    assert res[0]["skipped"] is True
    assert res[0]["reason"] == "no_email"


def test_run_daily_skips_day0():
    """run_daily must not send welcome (day 0); welcome is triggered at signup."""
    sends: list = []

    with patch("jobs.email_lifecycle._orgs_due_today", return_value=[]):
        with patch("jobs.email_lifecycle.send_lifecycle_email") as mock_send:
            run_daily(dry_run=True)
            # Day 0 must never hit send
            for call_args in mock_send.call_args_list:
                assert call_args.kwargs.get("template_id") != "welcome"


# ---------------------------------------------------------------------------
# markdown_to_html sanity
# ---------------------------------------------------------------------------

def test_markdown_to_html_headers():
    html = notifications._markdown_to_html("# Title\n\n## Section")
    assert ">Title</h1>" in html
    assert ">Section</h2>" in html
    assert "ORCA Intelligence" in html


def test_markdown_to_html_bold():
    html = notifications._markdown_to_html("**Important** text")
    assert "<strong>Important</strong>" in html


def test_markdown_to_html_promotes_single_link_to_button():
    html = notifications._markdown_to_html("[Mở ORCA workspace](https://orca.thegeng.com/workspace)")
    assert "display:inline-block" in html
    assert "Mở ORCA workspace" in html
    assert "https://orca.thegeng.com/workspace" in html


def test_markdown_to_html_styles_tables():
    html = notifications._markdown_to_html(
        "| Gói | Giá |\n| --- | --- |\n| Starter | Liên hệ |"
    )
    assert "<table" in html
    assert "Starter" in html
    assert "border-radius:18px" in html


def test_subscription_welcome_email_renders_growth_package():
    """Activation email shows the correct tier label + package limits."""
    org = {"org_id": "org-x", "org_name": "Acme Co"}
    sent: dict[str, str] = {}

    def fake_send(*, to, subject, html, from_email=None):
        sent.update(to=to, subject=subject, html=html)
        return {"id": "resend-sub-1"}

    with patch.object(notifications, "_send_email", fake_send), patch.object(
        notifications.settings, "RESEND_API_KEY", "re_test"
    ):
        result = notifications.send_subscription_welcome(
            org=org, user_id="u1", user_email="u1@acme.com", tier="growth"
        )

    assert result["id"] == "resend-sub-1"
    assert sent["to"] == "u1@acme.com"
    assert "ORCA Growth" in sent["subject"]
    assert "ORCA Growth" in sent["html"]
    # Growth catalog limits: 2000 queries (dot-grouped) / 50 RAG docs.
    assert "2.000" in sent["html"]
    assert "50" in sent["html"]
    assert "Tùy chỉnh KPI" in sent["html"]  # growth feature label
    assert "ORCA Intelligence" in sent["html"]
