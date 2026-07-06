"""Tests for activation key model — backend module + endpoint."""
from __future__ import annotations

import sqlite3
import sys
import time
import base64
import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from activation import generate_key, TIER_SEAT_LIMITS, TIER_FEATURES
from sqlite_migrations import run_migrations


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _b64url(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _hs256_token(secret: str, payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    encoded_header = _b64url(header)
    encoded_payload = _b64url(payload)
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return f"{encoded_header}.{encoded_payload}.{encoded_signature}"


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
    """Patch main settings for test isolation. Returns (originals, db_path)."""
    db_path = str(tmp_path / "test_act.db")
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


def _seed_org_and_key(db_path: str, *, org_id: str, user_id: str, user_email: str,
                       key: str, tier: str, issued_to_email: str | None = None) -> None:
    """Insert minimal org + trial member + activation key into test DB."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("INSERT OR IGNORE INTO orgs (org_id, org_name, industry, plan, billing_status, created_at, updated_at) VALUES (?,?,?,?,?,datetime('now'),datetime('now'))",
                     (org_id, "Test Org", "heavy_industry", "trial", "trialing"))
        conn.execute("INSERT OR IGNORE INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?,?,?,?,datetime('now'))",
                     (org_id, user_id, user_email, "trial"))
        seat_limit = TIER_SEAT_LIMITS[tier]
        conn.execute(
            "INSERT OR IGNORE INTO activation_keys (key, tier, seat_limit, issued_to_email, issued_by, issued_at) VALUES (?,?,?,?,?,datetime('now'))",
            (key, tier, seat_limit, issued_to_email, "brian"),
        )
        conn.commit()
    finally:
        conn.close()


# ─── Unit tests: generate_key ─────────────────────────────────────────────────

def test_generate_key_format_starter() -> None:
    key = generate_key("starter")
    assert key.startswith("ORCA-STARTER-")
    suffix = key.split("-", 2)[2]
    assert len(suffix) == 8
    import re
    assert re.match(r"^[A-HJ-NP-Z2-9]{8}$", suffix)


def test_generate_key_format_growth() -> None:
    key = generate_key("growth")
    assert key.startswith("ORCA-GROWTH-")


def test_generate_key_format_business() -> None:
    key = generate_key("business")
    assert key.startswith("ORCA-BUSINESS-")


def test_generate_key_all_tiers_unique() -> None:
    keys = {generate_key("growth") for _ in range(20)}
    assert len(keys) == 20  # all unique (probability of collision ~= 0)


def test_tier_seat_limits() -> None:
    assert TIER_SEAT_LIMITS == {"starter": 3, "growth": 10, "business": 30}


def test_tier_features_starter_subset_of_growth() -> None:
    for feat in TIER_FEATURES["starter"]:
        assert feat in TIER_FEATURES["growth"]
    for feat in TIER_FEATURES["growth"]:
        assert feat in TIER_FEATURES["business"]


def test_tier_features_include_briefing_ladder() -> None:
    assert "briefing_daily" in TIER_FEATURES["starter"]
    assert "briefing_recipients" in TIER_FEATURES["growth"]
    assert "briefing_multi" in TIER_FEATURES["business"]


# ─── Endpoint tests: POST /api/orgs/current/activate ─────────────────────────

def test_activate_happy_path_trial_to_admin(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-act-test"
        user_id = "user-trial@example.com"
        key = generate_key("growth")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_id, user_email=user_id,
                          key=key, tier="growth")

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_id, role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["tier"] == "growth"
        assert data["seat_limit"] == 10
        assert data["plan"] == "active"
        assert "all_templates" in data["features"]

        # Verify DB state
        conn = sqlite3.connect(db_path)
        try:
            org_row = conn.execute("SELECT tier, seat_limit, plan, activated_at FROM orgs WHERE org_id=?", (org_id,)).fetchone()
            assert org_row[0] == "growth"
            assert org_row[1] == 10
            assert org_row[2] == "active"
            assert org_row[3] is not None

            member_row = conn.execute("SELECT role FROM org_members WHERE org_id=? AND user_id=?", (org_id, user_id)).fetchone()
            assert member_row[0] == "admin"

            key_row = conn.execute("SELECT redeemed_at, redeemed_by_org_id FROM activation_keys WHERE key=?", (key,)).fetchone()
            assert key_row[0] is not None
            assert key_row[1] == org_id
        finally:
            conn.close()
    finally:
        _restore_settings(originals)


def test_activate_replay_same_key_returns_409(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-replay"
        user_id = "user@example.com"
        key = generate_key("starter")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_id, user_email=user_id, key=key, tier="starter")

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_id, role="trial")
        with TestClient(main.app) as client:
            r1 = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
            assert r1.status_code == 200, r1.text
            r2 = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
        assert r2.status_code == 409
        assert "already been redeemed" in r2.json()["detail"].lower() or "already" in r2.json()["detail"].lower()
    finally:
        _restore_settings(originals)


def test_activate_invalid_key_format_returns_400(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        headers = _auth_headers(secret="super-secret", org_id="org-fmt", email="u@e.com", role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": "INVALID-KEY"}, headers=headers)
        assert resp.status_code == 400
    finally:
        _restore_settings(originals)


def test_activate_unknown_key_returns_404(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        _seed_org_and_key(db_path, org_id="org-miss", user_id="u@e.com", user_email="u@e.com",
                          key=generate_key("growth"), tier="growth")
        headers = _auth_headers(secret="super-secret", org_id="org-miss", email="u@e.com", role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": "ORCA-GROWTH-AAAAAAAA"}, headers=headers)
        assert resp.status_code == 404
    finally:
        _restore_settings(originals)


def test_activate_email_mismatch_returns_403(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-mismatch"
        user_id = "attacker@example.com"
        key = generate_key("business")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_id, user_email=user_id,
                          key=key, tier="business", issued_to_email="correct@company.com")

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_id, role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
        assert resp.status_code == 403
    finally:
        _restore_settings(originals)


def test_activate_email_match_succeeds(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-match"
        user_email = "correct@company.com"
        key = generate_key("starter")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_email, user_email=user_email,
                          key=key, tier="starter", issued_to_email=user_email)

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_email, role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
        assert resp.status_code == 200
    finally:
        _restore_settings(originals)


def test_activate_key_is_source_of_truth_for_tier(tmp_path: Path) -> None:
    """Key tier drives activation regardless of org's prior state."""
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-tier-sot"
        user_id = "u@e.com"
        key = generate_key("business")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_id, user_email=user_id,
                          key=key, tier="business")

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_id, role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "business"
        assert data["seat_limit"] == 30
    finally:
        _restore_settings(originals)


def test_activate_resets_dataset_state_and_bumps_org_cache(tmp_path: Path, monkeypatch) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        org_id = "org-activate-cache"
        user_id = "cache@example.com"
        key = generate_key("growth")
        _seed_org_and_key(db_path, org_id=org_id, user_id=user_id, user_email=user_id, key=key, tier="growth")

        import routers.orgs as orgs_router

        reset_calls: list[str] = []
        bump_calls: list[str] = []

        def fake_reset_org_dataset_state(*, org_id: str):
            reset_calls.append(org_id)
            return {"org_id": org_id}

        monkeypatch.setattr(orgs_router, "reset_org_dataset_state", fake_reset_org_dataset_state)
        monkeypatch.setattr(orgs_router, "bump_org_cache_version", lambda safe_org_id: bump_calls.append(safe_org_id))

        headers = _auth_headers(secret="super-secret", org_id=org_id, email=user_id, role="trial")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key}, headers=headers)

        assert resp.status_code == 200, resp.text
        assert reset_calls == [org_id]
        assert bump_calls == [org_id]
    finally:
        _restore_settings(originals)


def test_activate_unauthenticated_returns_4xx(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        run_migrations(db_path)
        key = generate_key("growth")
        with TestClient(main.app) as client:
            resp = client.post("/api/orgs/current/activate", json={"key": key})
        assert resp.status_code in (401, 403, 422)
    finally:
        _restore_settings(originals)
