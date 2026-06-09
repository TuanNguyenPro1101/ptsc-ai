import base64
import hashlib
import hmac
import json
import sqlite3
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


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


def _principal_headers(*, secret: str, email: str, email_verified: bool) -> dict[str, str]:
    token = _hs256_token(
        secret,
        {
            "sub": email,
            "email": email,
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "email_verified": email_verified,
            "user_metadata": {"role": "admin"},
        },
    )
    return {"Authorization": f"Bearer {token}"}


def _count_rows(db_path: str, table_name: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])
    finally:
        conn.close()


def test_verified_principal_auto_provisions_first_admin_org(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    monkeypatch.setattr("routers.auth.secrets.token_hex", lambda _n: "cafebabecafebabe")

    main.DB_PATH = str(tmp_path / "first_admin.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/auth/post-signup",
                headers=_principal_headers(secret="super-secret", email="first-admin@example.com", email_verified=True),
            )

        assert res.status_code == 200
        payload = res.json()
        assert payload["org_id"] == "org_cafebabecafebabe"
        assert payload["role"] == "trial"  # Task D: new signups get trial role
        assert payload["plan"] == "trial"
        assert payload["trial_started_at"]
        assert payload["industry"] == "heavy_industry"  # Task D: default industry
        assert _count_rows(main.DB_PATH, "orgs") == 1
        assert _count_rows(main.DB_PATH, "org_members") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_verified_post_signup_is_idempotent_for_existing_membership(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    monkeypatch.setattr("routers.auth.secrets.token_hex", lambda _n: "cafebabecafebabe")

    main.DB_PATH = str(tmp_path / "first_admin_idempotent.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    headers = _principal_headers(secret="super-secret", email="first-admin@example.com", email_verified=True)

    try:
        with TestClient(main.app) as client:
            first = client.post("/api/auth/post-signup", headers=headers)
            second = client.post("/api/auth/post-signup", headers=headers)

        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["org_id"] == second.json()["org_id"]
        assert _count_rows(main.DB_PATH, "orgs") == 1
        assert _count_rows(main.DB_PATH, "org_members") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_unverified_principal_does_not_auto_provision_org(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / "first_admin_unverified.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/auth/post-signup",
                headers=_principal_headers(secret="super-secret", email="first-admin@example.com", email_verified=False),
            )

        assert res.status_code == 403
        assert res.json()["detail"] == "Email not verified"
        assert _count_rows(main.DB_PATH, "orgs") == 0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def _oauth_principal_headers(*, secret: str, email: str) -> dict[str, str]:
    # Mirrors a real Supabase Google-OAuth access token: email_verified lives
    # ONLY inside user_metadata, never at the top level. Regression guard for
    # the 403 "Email not verified" that blocked all OAuth signups in prod.
    token = _hs256_token(
        secret,
        {
            "sub": email,
            "email": email,
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "app_metadata": {"provider": "google", "providers": ["email", "google"]},
            "user_metadata": {"email": email, "email_verified": True, "full_name": "Tuan Ngoc"},
        },
    )
    return {"Authorization": f"Bearer {token}"}


def test_oauth_principal_with_metadata_verification_auto_provisions(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    monkeypatch.setattr("routers.auth.secrets.token_hex", lambda _n: "cafebabecafebabe")

    main.DB_PATH = str(tmp_path / "first_admin_oauth.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/auth/post-signup",
                headers=_oauth_principal_headers(secret="super-secret", email="gmail-user@example.com"),
            )

        assert res.status_code == 200, res.text
        payload = res.json()
        assert payload["role"] == "trial"
        assert payload["plan"] == "trial"
        assert payload["industry"] == "heavy_industry"
        assert _count_rows(main.DB_PATH, "orgs") == 1
        assert _count_rows(main.DB_PATH, "org_members") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_legacy_api_key_post_signup_flow_still_works(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE

    main.DB_PATH = str(tmp_path / "first_admin_legacy.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "legacy@example.com",
                    "email": "legacy@example.com",
                    "org_id": "legacy-org",
                    "org_name": "Legacy Org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )

        assert res.status_code == 200
        assert res.json()["org_id"] == "legacy-org"
        assert res.json()["role"] == "admin"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store


def test_auto_provisioning_writes_audit_log(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    monkeypatch.setattr("routers.auth.secrets.token_hex", lambda _n: "cafebabecafebabe")

    main.DB_PATH = str(tmp_path / "first_admin_audit.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    try:
        with TestClient(main.app) as client:
            res = client.post(
                "/api/auth/post-signup",
                headers=_principal_headers(secret="super-secret", email="first-admin@example.com", email_verified=True),
            )

        assert res.status_code == 200
        conn = sqlite3.connect(main.DB_PATH)
        try:
            row = conn.execute(
                "SELECT tenant_id, user_id, action, source FROM audit_log WHERE action = 'org.auto_provisioned'"
            ).fetchone()
        finally:
            conn.close()
        assert row == ("org_cafebabecafebabe", "first-admin@example.com", "org.auto_provisioned", "post_signup")
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
