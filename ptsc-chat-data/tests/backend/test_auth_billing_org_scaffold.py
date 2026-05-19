import base64
import hashlib
import hmac
import json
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


def test_auth_status_accepts_hybrid_bearer_token(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / "auth_status.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""  # force HS256 path, not JWKS

    token = _hs256_token(
        "super-secret",
        {
            "sub": "user-123",
            "email": "orchid@example.com",
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "user_metadata": {"role": "admin", "department": "Finance"},
            "app_metadata": {"org_id": "orchid-holdings"},
        },
    )

    try:
        with TestClient(main.app) as client:
            response = client.get(
                "/api/auth/status",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload["authenticated"] is True
            assert payload["source"] == "jwt"
            assert payload["user_id"] == "orchid@example.com"
            assert payload["org_id"] == "orchid-holdings"
            assert payload["department"] == "Finance"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


def test_post_signup_creates_org_and_member_in_sqlite(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    main.DB_PATH = str(tmp_path / "signup.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            admin_headers = {
                "X-App-Key": "local-secret",
                "X-App-Org-Id": "acme-epc",
                "X-App-User": "alice@example.com",
                "X-App-Role": "admin",
            }
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "alice@example.com",
                    "email": "alice@example.com",
                    "org_name": "Acme EPC",
                    "org_id": "acme-epc",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200
            assert create_res.json()["org_id"] == "acme-epc"

            org_res = client.get(
                "/api/orgs/current",
                headers=admin_headers,
            )
            assert org_res.status_code == 200
            assert org_res.json()["org_name"] == "Acme EPC"

            members_res = client.get(
                "/api/orgs/current/members",
                headers=admin_headers,
            )
            assert members_res.status_code == 200
            members = members_res.json()
            assert len(members) == 1
            assert members[0]["user_id"] == "alice@example.com"
            assert members[0]["role"] == "admin"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_billing_catalog_exposes_default_plan_matrix(tmp_path) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY

    main.DB_PATH = str(tmp_path / "billing.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"

    try:
        with TestClient(main.app) as client:
            response = client.get("/api/billing/catalog")
            assert response.status_code == 200
            payload = response.json()
            assert payload["trial_days"] == 14
            assert len(payload["catalog"]) == 3
            assert payload["catalog"][0]["slug"] == "starter"
            assert len(payload["catalog"][0]["prices"]) == 2  # USD only (monthly + yearly); VND deferred
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
