"""Tests for superadmin-gated endpoints: GET /api/ops/cohort, GET /api/ops/keys,
POST /api/ops/keys.

Gate: _require_superadmin in backend/routers/_deps.py checks that the
authenticated user's email is in settings.SUPERADMIN_EMAILS. These endpoints
are cross-tenant (access any org's data) so the guard is critical.

Suite is SQLite-only (default conftest fixture) — matches the main test lane.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SUPER_EMAIL = "superadmin@orca.example"
_OTHER_EMAIL = "regular@orca.example"
_AUTH_ROLE = "Admin"


def _super_headers() -> dict[str, str]:
    """Headers that authenticate as the superadmin email."""
    return {"X-App-User": _SUPER_EMAIL, "X-App-Role": _AUTH_ROLE}


def _other_headers() -> dict[str, str]:
    """Headers for a legitimately authenticated but non-superadmin user."""
    return {"X-App-User": _OTHER_EMAIL, "X-App-Role": _AUTH_ROLE}


@pytest.fixture()
def client_with_tmp_db(tmp_path):
    """TestClient backed by a fresh tmp SQLite DB; restores settings after.

    AUTH_MODE is forced to "jwt" so the middleware's principal_from_headers()
    is skipped (that path creates an AuthPrincipal without an email field,
    which makes _require_superadmin always see email="" and return 403).
    With AUTH_MODE=jwt and no Bearer token, resolve_request_principal returns
    None → the _build_access_context fallback path reads X-App-User as the
    email (since it contains "@") — exactly what _require_superadmin checks.
    """
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_superadmin = main.settings.SUPERADMIN_EMAILS
    original_auth_mode = main.settings.AUTH_MODE

    main.DB_PATH = str(tmp_path / "test_ops.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.SUPERADMIN_EMAILS = ""
    main.settings.AUTH_MODE = "jwt"

    try:
        with TestClient(main.app) as client:
            yield client
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.SUPERADMIN_EMAILS = original_superadmin
        main.settings.AUTH_MODE = original_auth_mode


# ---------------------------------------------------------------------------
# GET /api/ops/cohort
# ---------------------------------------------------------------------------

class TestCohortEndpoint:
    def test_unauthenticated_returns_401(self, client_with_tmp_db):
        """No auth headers at all → 401 Authentication required."""
        resp = client_with_tmp_db.get("/api/ops/cohort")
        assert resp.status_code == 401

    def test_empty_superadmin_list_returns_403(self, client_with_tmp_db):
        """Authenticated user but SUPERADMIN_EMAILS='' → 403."""
        main.settings.SUPERADMIN_EMAILS = ""
        resp = client_with_tmp_db.get("/api/ops/cohort", headers=_super_headers())
        assert resp.status_code == 403

    def test_email_not_in_allowlist_returns_403(self, client_with_tmp_db):
        """Authenticated but email not in the allowlist → 403."""
        main.settings.SUPERADMIN_EMAILS = "other@example.com"
        resp = client_with_tmp_db.get("/api/ops/cohort", headers=_other_headers())
        assert resp.status_code == 403

    def test_superadmin_email_returns_200_with_org_list(self, client_with_tmp_db):
        """Email in allowlist → 200 with summary + orgs keys."""
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.get("/api/ops/cohort", headers=_super_headers())
        assert resp.status_code == 200
        body = resp.json()
        assert "summary" in body
        assert "orgs" in body
        assert isinstance(body["orgs"], list)

    def test_cohort_summary_counts_are_integers(self, client_with_tmp_db):
        """Summary fields must be int/numeric — catches schema regressions."""
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.get("/api/ops/cohort", headers=_super_headers())
        assert resp.status_code == 200
        summary = resp.json()["summary"]
        assert isinstance(summary.get("total_orgs"), int)
        assert isinstance(summary.get("activated"), int)
        assert isinstance(summary.get("with_data"), int)
        assert isinstance(summary.get("total_queries"), int)


# ---------------------------------------------------------------------------
# GET /api/ops/keys
# ---------------------------------------------------------------------------

class TestListKeysEndpoint:
    def test_unauthenticated_returns_401(self, client_with_tmp_db):
        resp = client_with_tmp_db.get("/api/ops/keys")
        assert resp.status_code == 401

    def test_non_superadmin_returns_403(self, client_with_tmp_db):
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.get("/api/ops/keys", headers=_other_headers())
        assert resp.status_code == 403

    def test_superadmin_returns_200(self, client_with_tmp_db):
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.get("/api/ops/keys", headers=_super_headers())
        assert resp.status_code == 200
        body = resp.json()
        assert "keys" in body
        assert isinstance(body["keys"], list)


# ---------------------------------------------------------------------------
# POST /api/ops/keys
# ---------------------------------------------------------------------------

class TestIssueKeyEndpoint:
    def test_unauthenticated_returns_401(self, client_with_tmp_db):
        resp = client_with_tmp_db.post("/api/ops/keys", json={"tier": "starter"})
        assert resp.status_code == 401

    def test_non_superadmin_returns_403(self, client_with_tmp_db):
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.post(
            "/api/ops/keys", json={"tier": "starter"}, headers=_other_headers()
        )
        assert resp.status_code == 403

    def test_invalid_tier_returns_422(self, client_with_tmp_db):
        """Unrecognised tier value → 422 Unprocessable Entity."""
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.post(
            "/api/ops/keys", json={"tier": "enterprise"}, headers=_super_headers()
        )
        assert resp.status_code == 422

    @pytest.mark.parametrize("tier,expected_seats", [
        ("starter", 3),
        ("growth", 10),
        ("business", 30),
    ])
    def test_valid_tier_returns_key_and_correct_seat_limit(
        self, client_with_tmp_db, tier, expected_seats
    ):
        """Each valid tier returns a key string and the correct TIER_SEAT_LIMITS value."""
        main.settings.SUPERADMIN_EMAILS = _SUPER_EMAIL
        resp = client_with_tmp_db.post(
            "/api/ops/keys",
            json={"tier": tier, "email": "customer@example.com"},
            headers=_super_headers(),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body.get("key"), str) and body["key"].startswith("ORCA-")
        assert body.get("tier") == tier
        assert body.get("seat_limit") == expected_seats
