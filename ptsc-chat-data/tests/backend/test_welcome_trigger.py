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


def _audit_count(db_path: str, action: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action = ?",
            (action,),
        ).fetchone()
        return int((row or [0])[0] or 0)
    finally:
        conn.close()


def _welcome_sent_at(db_path: str, org_id: str, user_id: str) -> str | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT welcome_email_sent_at FROM org_members WHERE org_id = ? AND user_id = ?",
            (org_id, user_id),
        ).fetchone()
        return str((row or [None])[0] or "") or None
    finally:
        conn.close()


def test_verified_auth_status_sends_welcome_once_and_audits(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / "welcome_once.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    token = _hs256_token(
        "super-secret",
        {
            "sub": "welcome-user",
            "email": "welcome@example.com",
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "email_verified": True,
            "app_metadata": {"org_id": "welcome-org"},
        },
    )

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "welcome@example.com",
                    "email": "welcome@example.com",
                    "org_name": "Welcome Org",
                    "org_id": "welcome-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            status_res = client.get(
                "/api/auth/status",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert status_res.status_code == 200
            assert status_res.json()["authenticated"] is True
            assert _audit_count(main.DB_PATH, "email.welcome") == 1
            assert _welcome_sent_at(main.DB_PATH, "welcome-org", "welcome@example.com")
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_verified_auth_status_second_hit_does_not_send_twice(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / "welcome_twice.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    token = _hs256_token(
        "super-secret",
        {
            "sub": "welcome-user",
            "email": "welcome@example.com",
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "email_verified": True,
            "app_metadata": {"org_id": "welcome-org"},
        },
    )

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "welcome@example.com",
                    "email": "welcome@example.com",
                    "org_name": "Welcome Org",
                    "org_id": "welcome-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            first = client.get("/api/auth/status", headers={"Authorization": f"Bearer {token}"})
            second = client.get("/api/auth/status", headers={"Authorization": f"Bearer {token}"})
            assert first.status_code == 200
            assert second.status_code == 200
            assert _audit_count(main.DB_PATH, "email.welcome") == 1
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_unverified_auth_status_does_not_send_welcome(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / "welcome_unverified.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    token = _hs256_token(
        "super-secret",
        {
            "sub": "welcome-user",
            "email": "welcome@example.com",
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "email_verified": False,
            "app_metadata": {"org_id": "welcome-org"},
        },
    )

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "welcome@example.com",
                    "email": "welcome@example.com",
                    "org_name": "Welcome Org",
                    "org_id": "welcome-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            status_res = client.get(
                "/api/auth/status",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert status_res.status_code == 200
            assert _audit_count(main.DB_PATH, "email.welcome") == 0
            assert _welcome_sent_at(main.DB_PATH, "welcome-org", "welcome@example.com") is None
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_header_auth_status_does_not_send_welcome_without_jwt_claims(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_ops_store = main.settings.OPERATIONS_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED

    main.DB_PATH = str(tmp_path / "welcome_header_mode.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.AUTH_MODE = "header"
    main.settings.AUTH_ENABLED = False

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "welcome@example.com",
                    "email": "welcome@example.com",
                    "org_name": "Welcome Org",
                    "org_id": "welcome-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            status_res = client.get(
                "/api/auth/status",
                headers={"X-App-User": "welcome@example.com", "X-App-Org-Id": "welcome-org"},
            )
            assert status_res.status_code == 200
            assert _audit_count(main.DB_PATH, "email.welcome") == 0
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_ops_store
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
