import base64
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
from agents import data_quality as data_quality_agent
from org_store import add_org_member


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
            "user_metadata": {"role": role},
            "app_metadata": {"org_id": org_id},
        },
    )
    return {"Authorization": f"Bearer {token}"}


def _create_org(client: TestClient, *, org_id: str) -> None:
    response = client.post(
        "/api/auth/post-signup",
        headers={"X-App-Key": "local-secret"},
        json={
            "user_id": "owner@example.com",
            "email": "owner@example.com",
            "org_name": "DQ Org",
            "org_id": org_id,
            "industry": "heavy_industry",
            "role": "admin",
            "plan": "trial",
        },
    )
    assert response.status_code == 200


def _add_member(*, org_id: str, email: str, role: str) -> None:
    add_org_member(
        org_id=org_id,
        user_id=email,
        user_email=email,
        role=role,
        invited_by="owner@example.com",
    )


@pytest.mark.parametrize("role,email", [("admin", "owner@example.com"), ("analyst", "analyst@example.com")])
def test_data_quality_run_allows_admin_and_analyst(role: str, email: str, tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / f"dq-{role}.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    def fake_run_and_create_artifact(**kwargs):
        return {
            "id": "art_dq_123",
            "type": "data_health",
            "status": "saved",
            "tenant_id": kwargs["tenant_id"],
            "title": "Data Health Report — heavy_industry",
        }

    monkeypatch.setattr(data_quality_agent, "run_and_create_artifact", fake_run_and_create_artifact)

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dq-org")
            if role == "analyst":
                _add_member(org_id="dq-org", email=email, role="analyst")

            response = client.post(
                "/api/agents/data-quality/run",
                headers=_auth_headers(secret="super-secret", org_id="dq-org", email=email, role=role),
            )

            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["type"] == "data_health"
            assert payload["tenant_id"] == "dq-org"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url


@pytest.mark.parametrize(
    "role,email,expected_status,expected_detail",
    [
        ("viewer", "viewer@example.com", 403, "Admin or analyst role required"),
        ("trial", "trial@example.com", 402, "Activation required"),
    ],
)
def test_data_quality_run_blocks_viewer_and_trial(
    role: str,
    email: str,
    expected_status: int,
    expected_detail: str,
    tmp_path,
) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_app_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL

    main.DB_PATH = str(tmp_path / f"dq-block-{role}.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""

    try:
        with TestClient(main.app) as client:
            _create_org(client, org_id="dq-org")
            if role == "viewer":
                _add_member(org_id="dq-org", email=email, role="viewer")

            response = client.post(
                "/api/agents/data-quality/run",
                headers=_auth_headers(secret="super-secret", org_id="dq-org", email=email, role=role),
            )

            assert response.status_code == expected_status
            assert response.json()["detail"] == expected_detail
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_app_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
