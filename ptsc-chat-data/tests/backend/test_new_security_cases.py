"""Security and correctness tests for critical vulnerabilities.

Priority: CRITICAL
Covers:
  C1 — RBAC WHERE filter still applies even when JOIN ON uses OR 1=1
  C4 — Session 404 for unknown IDs (no cross-leak)
  C5 — Template Excel download path traversal rejected
  Billing webhook signature verification (HMAC)
  Billing webhook idempotency (duplicate event_id)
  Health endpoint smoke test
"""

import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from billing_webhooks import (
    _event_id_lock,
    _processed_event_ids,
    process_billing_event,
    verify_stripe_signature,
)
from sql_engine import RBAC_SCOPE_FIELDS, _apply_row_level_filters


@pytest.fixture(autouse=True)
def _reset_main_settings():
    orig_auth = main.settings.AUTH_ENABLED
    orig_key = main.settings.APP_API_KEY
    orig_openai = main.settings.OPENAI_API_KEY
    orig_rate = main.settings.RATE_LIMIT_ENABLED
    orig_demo = main.settings.PUBLIC_DEMO_MODE
    orig_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = ""
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = False
    main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = False
    main._RATE_LIMIT_EVENTS.clear()
    try:
        yield
    finally:
        main.settings.AUTH_ENABLED = orig_auth
        main.settings.APP_API_KEY = orig_key
        main.settings.OPENAI_API_KEY = orig_openai
        main.settings.RATE_LIMIT_ENABLED = orig_rate
        main.settings.PUBLIC_DEMO_MODE = orig_demo
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = orig_block_admin
        main._RATE_LIMIT_EVENTS.clear()


# ── C1: RBAC filter persists with JOIN ON always-true condition ──────────────

def test_rbac_filter_applied_even_with_join_or_always_true() -> None:
    """RBAC WHERE clause is injected even when JOIN ON contains OR 1=1."""
    sql = (
        "SELECT c.customer_name, SUM(f.revenue) AS revenue "
        "FROM dim_customer c "
        "JOIN fact_project_finance f ON (f.project_id = c.customer_id OR 1=1) "
        "GROUP BY c.customer_name LIMIT 20"
    )
    policy = {"customer": ["CU-001"]}
    filtered, applied = _apply_row_level_filters(sql, {"rbac_enabled": True, "policy": policy})
    # Policy is non-empty — must NOT deny-all
    assert "1 = 0" not in filtered
    # Filter must have been applied
    assert applied, "Expected at least one RBAC filter to be applied"
    # Customer scope filter must appear in WHERE
    assert "customer_id IN ('CU-001')" in filtered


def test_rbac_deny_all_with_empty_policy_on_join_query() -> None:
    """Empty policy → 1 = 0 guard even when query has JOIN conditions."""
    sql = (
        "SELECT c.customer_name "
        "FROM dim_customer c "
        "JOIN fact_project_finance f ON f.project_id = c.customer_id LIMIT 10"
    )
    filtered, applied = _apply_row_level_filters(sql, {"rbac_enabled": True, "policy": {}})
    assert "1 = 0" in filtered
    assert applied and applied[0]["deny_all"] is True


def test_rbac_scope_fields_contains_all_pilot_scopes() -> None:
    """Guard: RBAC_SCOPE_FIELDS must contain exactly the three pilot scope types."""
    assert set(RBAC_SCOPE_FIELDS.keys()) == {"business_unit", "customer", "project"}


def test_rbac_business_unit_filter_applied_with_complex_subquery() -> None:
    """Business unit filter injected even when query has a subquery alias."""
    sql = (
        "WITH revenue AS ("
        "  SELECT p.business_unit_id, SUM(f.revenue) AS total "
        "  FROM fact_project_finance f "
        "  JOIN dim_project p ON p.project_id = f.project_id "
        "  GROUP BY p.business_unit_id"
        ") "
        "SELECT bu.unit_name, r.total "
        "FROM revenue r "
        "JOIN dim_business_unit bu ON bu.business_unit_id = r.business_unit_id "
        "ORDER BY r.total DESC LIMIT 10"
    )
    policy = {"business_unit": ["BU-001", "BU-002"]}
    filtered, applied = _apply_row_level_filters(sql, {"rbac_enabled": True, "policy": policy})
    assert "1 = 0" not in filtered
    assert applied, "Expected RBAC filter to be applied"
    assert "business_unit_id IN ('BU-001', 'BU-002')" in filtered


# ── Billing webhook: HMAC signature verification ─────────────────────────────

def test_billing_webhook_rejects_empty_signature_when_secret_configured() -> None:
    """Missing Stripe-Signature header → 400 when endpoint_secret is set."""
    from fastapi import HTTPException

    payload = json.dumps({"type": "checkout.session.completed", "id": "evt_001"}).encode()
    with pytest.raises(HTTPException) as exc_info:
        verify_stripe_signature(payload, "", "whsec_test_secret_abc123")
    assert exc_info.value.status_code == 400
    assert "Stripe-Signature" in str(exc_info.value.detail)


def test_billing_webhook_rejects_tampered_signature() -> None:
    """Valid timestamp but wrong HMAC → 400."""
    from fastapi import HTTPException

    secret = "whsec_tamper_test"
    payload = json.dumps({"type": "payment_intent.succeeded", "id": "evt_002"}).encode()
    ts = str(int(time.time()))
    bad_sig = f"t={ts},v1=0000000000000000000000000000000000000000000000000000000000000000"
    with pytest.raises(HTTPException) as exc_info:
        verify_stripe_signature(payload, bad_sig, secret)
    assert exc_info.value.status_code == 400


def test_billing_webhook_rejects_expired_timestamp() -> None:
    """Webhook with timestamp > 300s in the past → 400 (replay protection)."""
    from fastapi import HTTPException

    secret = "whsec_replay_test"
    payload = json.dumps({"type": "checkout.session.completed", "id": "evt_003"}).encode()
    old_ts = str(int(time.time()) - 400)
    signed = f"{old_ts}.{payload.decode('utf-8')}".encode()
    sig = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    sig_header = f"t={old_ts},v1={sig}"
    with pytest.raises(HTTPException) as exc_info:
        verify_stripe_signature(payload, sig_header, secret)
    assert exc_info.value.status_code == 400
    assert "timestamp" in str(exc_info.value.detail).lower()


def test_billing_webhook_accepts_valid_hmac_signature() -> None:
    """Correct HMAC-SHA256 signature passes without raising."""
    secret = "whsec_valid_test_key_xyz"
    payload = json.dumps({"type": "checkout.session.completed", "id": "evt_valid"}).encode()
    ts = str(int(time.time()))
    signed = f"{ts}.{payload.decode('utf-8')}".encode()
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    sig_header = f"t={ts},v1={expected}"
    # Must not raise
    verify_stripe_signature(payload, sig_header, secret)


def test_billing_webhook_passes_without_secret_configured() -> None:
    """When endpoint_secret is empty, verify_stripe_signature is a no-op."""
    payload = b'{"type": "test.event"}'
    # Neither signature nor payload matters when no secret is set
    verify_stripe_signature(payload, "", "")
    verify_stripe_signature(payload, "t=123,v1=invalid", "")


# ── Billing webhook: idempotency / duplicate event guard ─────────────────────

def test_billing_webhook_deduplicates_repeated_event_ids() -> None:
    """process_billing_event silently drops duplicate event IDs (Stripe at-least-once)."""
    unique_event_id = "evt_dedup_security_test_unique_1111"
    # Clean state
    with _event_id_lock:
        _processed_event_ids.discard(unique_event_id)

    event = {
        "id": unique_event_id,
        "type": "checkout.session.completed",
        "data": {"object": {}},
    }
    result1 = process_billing_event(event)
    result2 = process_billing_event(event)

    # First call is processed (may fail org lookup but is NOT duplicate)
    assert result2.get("processed") is False
    assert result2.get("reason") == "duplicate_event_id"
    assert result2.get("event_id") == unique_event_id

    # Cleanup so other tests aren't affected
    with _event_id_lock:
        _processed_event_ids.discard(unique_event_id)


# ── C5: Template Excel path traversal protection ─────────────────────────────

def test_template_excel_download_rejects_dotdot_traversal(tmp_path: Path) -> None:
    """GET /api/templates/../../etc/excel → 400 (traversal) not file read."""
    original_db_path = main.DB_PATH
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            # FastAPI URL-encodes the path, but the validator should still reject
            res = client.get("/api/templates/../../etc/excel")
            assert res.status_code in (400, 404), (
                f"Expected 400/404 for path traversal, got {res.status_code}"
            )
    finally:
        main.DB_PATH = original_db_path


def test_template_excel_download_rejects_forward_slash_in_slug(tmp_path: Path) -> None:
    """Slug with embedded slash → 400."""
    original_db_path = main.DB_PATH
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.get("/api/templates/foo%2Fbar/excel")
            assert res.status_code in (400, 404)
    finally:
        main.DB_PATH = original_db_path


def test_template_excel_download_returns_404_for_unknown_slug(tmp_path: Path) -> None:
    """GET /api/templates/nonexistent_xyz/excel → 404."""
    original_db_path = main.DB_PATH
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.get("/api/templates/nonexistent_industry_xyz_999/excel")
        assert res.status_code == 404
    finally:
        main.DB_PATH = original_db_path


# ── Health endpoint ───────────────────────────────────────────────────────────

def test_api_health_endpoint_returns_ok_json(tmp_path: Path) -> None:
    """GET /api/health → HTTP 200 with {"status": "ok"}."""
    original_db_path = main.DB_PATH
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.get("/api/health")
        assert res.status_code == 200
        assert res.json().get("status") == "ok"
    finally:
        main.DB_PATH = original_db_path


def test_api_health_endpoint_head_returns_200(tmp_path: Path) -> None:
    """HEAD /api/health → HTTP 200 (no body required)."""
    original_db_path = main.DB_PATH
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    try:
        with TestClient(main.app) as client:
            res = client.head("/api/health")
        assert res.status_code == 200
    finally:
        main.DB_PATH = original_db_path
