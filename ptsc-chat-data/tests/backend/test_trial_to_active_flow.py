"""Tests for Task D — trial role, RBAC gating, and trial expiry."""
from __future__ import annotations

import hashlib
import hmac
import json
import base64
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from activation import TIER_SEAT_LIMITS, generate_key
from sqlite_migrations import run_migrations


# ─── Helpers (copy of pattern in test_activation.py) ─────────────────────────

def _b64url(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _hs256_token(secret: str, payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    encoded_header = _b64url(header)
    encoded_payload = _b64url(payload)
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    encoded_sig = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{encoded_header}.{encoded_payload}.{encoded_sig}"


def _auth_headers(*, secret: str, org_id: str, email: str, role: str) -> dict[str, str]:
    token = _hs256_token(
        secret,
        {
            "sub": email,
            "email": email,
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "email_verified": True,
            "user_metadata": {"role": role},
            "app_metadata": {"org_id": org_id},
        },
    )
    return {"Authorization": f"Bearer {token}"}


def _patch_settings(tmp_path: Path) -> tuple[dict, str]:
    db_path = str(tmp_path / "test_trial.db")
    originals = {
        "DB_PATH": main.DB_PATH,
        "settings_DB_PATH": main.settings.DB_PATH,
        "OPENAI_API_KEY": main.settings.OPENAI_API_KEY,
        "APP_API_KEY": main.settings.APP_API_KEY,
        "DATA_CONNECTOR": main.settings.DATA_CONNECTOR,
        "AUTH_MODE": main.settings.AUTH_MODE,
        "AUTH_ENABLED": main.settings.AUTH_ENABLED,
        "AUTH_JWT_SECRET": main.settings.AUTH_JWT_SECRET,
        "AUTH_JWT_ISSUER": main.settings.AUTH_JWT_ISSUER,
        "AUTH_JWT_AUDIENCE": main.settings.AUTH_JWT_AUDIENCE,
        "SUPABASE_URL": main.settings.SUPABASE_URL,
    }
    main.DB_PATH = db_path
    main.settings.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AUTH_MODE = "jwt"
    main.settings.AUTH_ENABLED = True
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    return originals, db_path


def _restore_settings(originals: dict) -> None:
    main.DB_PATH = originals["DB_PATH"]
    main.settings.DB_PATH = originals["settings_DB_PATH"]
    main.settings.OPENAI_API_KEY = originals["OPENAI_API_KEY"]
    main.settings.APP_API_KEY = originals["APP_API_KEY"]
    main.settings.DATA_CONNECTOR = originals["DATA_CONNECTOR"]
    main.settings.AUTH_MODE = originals["AUTH_MODE"]
    main.settings.AUTH_ENABLED = originals["AUTH_ENABLED"]
    main.settings.AUTH_JWT_SECRET = originals["AUTH_JWT_SECRET"]
    main.settings.AUTH_JWT_ISSUER = originals["AUTH_JWT_ISSUER"]
    main.settings.AUTH_JWT_AUDIENCE = originals["AUTH_JWT_AUDIENCE"]
    main.settings.SUPABASE_URL = originals["SUPABASE_URL"]


def _seed_trial_org(db_path: str, *, org_id: str, user_id: str, user_email: str,
                    created_days_ago: int = 0) -> None:
    conn = sqlite3.connect(db_path)
    try:
        created_at = f"datetime('now', '-{created_days_ago} days')"
        conn.execute(
            f"""INSERT OR IGNORE INTO orgs
                (org_id, org_name, industry, plan, billing_status, created_at, updated_at)
                VALUES (?,?,?,?,?,{created_at},{created_at})""",
            (org_id, "Trial Org", "heavy_industry", "trial", "trialing"),
        )
        conn.execute(
            """INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at)
               VALUES (?,?,?,?,datetime('now'))""",
            (org_id, user_id, user_email, "trial"),
        )
        conn.commit()
    finally:
        conn.close()


# ─── Tests ────────────────────────────────────────────────────────────────────

class TestTrialRoleRBAC:
    """Trial users cannot access admin-only endpoints."""

    def test_trial_user_gets_402_on_members_list(self, tmp_path: Path) -> None:
        originals, db_path = _patch_settings(tmp_path)
        try:
            run_migrations(db_path)
            _seed_trial_org(db_path, org_id="org_t1", user_id="u1",
                            user_email="trial@test.com")
            headers = _auth_headers(
                secret="super-secret",
                org_id="org_t1",
                email="trial@test.com",
                role="trial",
            )
            client = TestClient(main.app, raise_server_exceptions=False)
            resp = client.get("/api/orgs/current/members", headers=headers)
            # trial role should be blocked with 402
            assert resp.status_code == 402, resp.text
            assert "Activation required" in resp.text
        finally:
            _restore_settings(originals)

    def test_trial_user_can_reach_activate_endpoint(self, tmp_path: Path) -> None:
        """Trial users MUST be able to call POST /api/orgs/current/activate."""
        originals, db_path = _patch_settings(tmp_path)
        try:
            run_migrations(db_path)
            # Seed org with a valid unredeemed key
            key = generate_key("growth")
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO orgs (org_id, org_name, industry, plan, billing_status, created_at, updated_at) VALUES (?,?,?,?,?,datetime('now'),datetime('now'))",
                    ("org_act", "Act Org", "heavy_industry", "trial", "trialing"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?,?,?,?,datetime('now'))",
                    ("org_act", "u_act", "act@test.com", "trial"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO activation_keys (key, tier, seat_limit, issued_to_email, issued_by, issued_at) VALUES (?,?,?,?,?,datetime('now'))",
                    (key, "growth", 10, "act@test.com", "brian"),
                )
                conn.commit()
            finally:
                conn.close()

            headers = _auth_headers(
                secret="super-secret",
                org_id="org_act",
                email="act@test.com",
                role="trial",
            )
            client = TestClient(main.app, raise_server_exceptions=False)
            resp = client.post(
                "/api/orgs/current/activate",
                json={"key": key},
                headers=headers,
            )
            # Should succeed (200)
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["tier"] == "growth"
        finally:
            _restore_settings(originals)

    def test_admin_role_is_not_blocked_by_402(self, tmp_path: Path) -> None:
        """Existing admin users are NOT affected by trial-role gate."""
        originals, db_path = _patch_settings(tmp_path)
        try:
            run_migrations(db_path)
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO orgs (org_id, org_name, industry, plan, billing_status, created_at, updated_at) VALUES (?,?,?,?,?,datetime('now'),datetime('now'))",
                    ("org_adm", "Admin Org", "heavy_industry", "trial", "trialing"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?,?,?,?,datetime('now'))",
                    ("org_adm", "u_adm", "admin@test.com", "admin"),
                )
                conn.commit()
            finally:
                conn.close()

            headers = _auth_headers(
                secret="super-secret",
                org_id="org_adm",
                email="admin@test.com",
                role="admin",
            )
            client = TestClient(main.app, raise_server_exceptions=False)
            resp = client.get("/api/orgs/current/members", headers=headers)
            # Should not be 402
            assert resp.status_code != 402, resp.text
        finally:
            _restore_settings(originals)


class TestTrialExpiry:
    """Trial expires after 14 days without activation key."""

    def test_trial_expired_org_query_blocked(self, tmp_path: Path) -> None:
        """org with plan=trial, no activation_key, created 15 days ago → 402."""
        originals, db_path = _patch_settings(tmp_path)
        try:
            run_migrations(db_path)
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    """INSERT OR IGNORE INTO orgs
                       (org_id, org_name, industry, plan, billing_status, created_at, updated_at)
                       VALUES (?,?,?,?,?,datetime('now','-15 days'),datetime('now','-15 days'))""",
                    ("org_exp", "Exp Org", "heavy_industry", "trial", "trialing"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?,?,?,?,datetime('now'))",
                    ("org_exp", "u_exp", "expired@test.com", "admin"),
                )
                conn.commit()
            finally:
                conn.close()

            headers = _auth_headers(
                secret="super-secret",
                org_id="org_exp",
                email="expired@test.com",
                role="admin",
            )
            client = TestClient(main.app, raise_server_exceptions=False)
            resp = client.post(
                "/api/query",
                json={"question": "hello", "session_id": "s1"},
                headers=headers,
            )
            assert resp.status_code == 402, resp.text
            assert "expired" in resp.text.lower() or "activate" in resp.text.lower()
        finally:
            _restore_settings(originals)

    def test_trial_within_14_days_not_blocked(self, tmp_path: Path) -> None:
        """org with plan=trial, no key, created 5 days ago → query NOT blocked by expiry."""
        originals, db_path = _patch_settings(tmp_path)
        try:
            run_migrations(db_path)
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    """INSERT OR IGNORE INTO orgs
                       (org_id, org_name, industry, plan, billing_status, created_at, updated_at)
                       VALUES (?,?,?,?,?,datetime('now','-5 days'),datetime('now','-5 days'))""",
                    ("org_new", "New Org", "heavy_industry", "trial", "trialing"),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?,?,?,?,datetime('now'))",
                    ("org_new", "u_new", "new@test.com", "admin"),
                )
                conn.commit()
            finally:
                conn.close()

            headers = _auth_headers(
                secret="super-secret",
                org_id="org_new",
                email="new@test.com",
                role="admin",
            )
            client = TestClient(main.app, raise_server_exceptions=False)
            resp = client.post(
                "/api/query",
                json={"question": "hello", "session_id": "s1"},
                headers=headers,
            )
            # Should NOT be blocked with trial-expired 402
            assert resp.status_code != 402 or "expired" not in resp.text.lower(), resp.text
        finally:
            _restore_settings(originals)
