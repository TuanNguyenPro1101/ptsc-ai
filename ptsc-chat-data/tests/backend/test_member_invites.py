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


def _principal_headers(*, secret: str, email: str, org_id: str = "default", role: str = "viewer") -> dict[str, str]:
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


def _invite_row(db_path: str, email: str) -> tuple[str | None, str | None]:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT invite_token, invited_at FROM org_members WHERE user_id = ?",
            (email,),
        ).fetchone()
        assert row is not None
        return row[0], row[1]
    finally:
        conn.close()


def _audit_actions(db_path: str) -> list[tuple[str, str, str]]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT action, source, user_id FROM audit_log WHERE action IN ('member.invited', 'member.joined') ORDER BY id ASC"
        ).fetchall()
        return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]
    finally:
        conn.close()


def _member_rows(db_path: str, email_or_user_id: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT org_id, user_id, user_email, role, invite_token
            FROM org_members
            WHERE user_id = ? OR user_email = ?
            ORDER BY org_id
            """,
            (email_or_user_id, email_or_user_id),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def test_invite_endpoint_precreates_member_and_post_signup_claims_it(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_operations_store = main.settings.OPERATIONS_STORE
    original_learning_store = main.settings.LEARNING_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL
    original_service_role_key = main.settings.SUPABASE_SERVICE_ROLE_KEY

    delivered: list[dict[str, str]] = []
    monkeypatch.setattr(
        "routers.orgs._send_supabase_email_invite",
        lambda **kwargs: delivered.append(kwargs),
    )

    main.DB_PATH = str(tmp_path / "member_invites.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    # Required: .env may have OPERATIONS_STORE=postgres which leaks into BaseSettings;
    # this test queries the SQLite audit_log directly, so audit writes must stay local.
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.LEARNING_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    main.settings.SUPABASE_SERVICE_ROLE_KEY = ""

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Invite Org",
                    "org_id": "invite-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            invite_res = client.post(
                "/api/orgs/current/members/invite",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "invite-org",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "owner@example.com",
                },
                json={"email": "invitee@example.com", "role": "viewer"},
            )
            assert invite_res.status_code == 200
            invite_payload = invite_res.json()
            assert invite_payload["invite_id"].startswith("invite_")
            assert invite_payload["invited_at"]
            assert invite_payload["expires_at"]
            assert delivered and delivered[0]["email"] == "invitee@example.com"

            invite_token, invited_at = _invite_row(main.DB_PATH, "invitee@example.com")
            assert invite_token
            assert invited_at

            signup_res = client.post(
                "/api/auth/post-signup",
                headers=_principal_headers(secret="super-secret", email="invitee@example.com", org_id="wrong-org"),
            )
            assert signup_res.status_code == 200
            signup_payload = signup_res.json()
            assert signup_payload["org_id"] == "invite-org"
            assert signup_payload["role"] == "viewer"
            assert signup_payload["is_pre_invited"] is True

            claimed_token, _claimed_invited_at = _invite_row(main.DB_PATH, "invitee@example.com")
            assert claimed_token is None

            current_org = client.get(
                "/api/orgs/current",
                headers=_principal_headers(secret="super-secret", email="invitee@example.com", org_id="another-org"),
            )
            assert current_org.status_code == 200
            current_payload = current_org.json()
            assert current_payload["org_id"] == "invite-org"
            assert current_payload["role"] == "viewer"

            actions = _audit_actions(main.DB_PATH)
            assert actions == [
                ("member.invited", "members_invite", "owner@example.com"),
                ("member.joined", "post_signup", "invitee@example.com"),
            ]
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_expired_invite_blocks_claim_and_requires_resend(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL
    original_service_role_key = main.settings.SUPABASE_SERVICE_ROLE_KEY

    monkeypatch.setattr("routers.orgs._send_supabase_email_invite", lambda **_kwargs: None)

    main.DB_PATH = str(tmp_path / "member_invites_expired.db")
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
    main.settings.SUPABASE_SERVICE_ROLE_KEY = ""

    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "Invite Org",
                    "org_id": "invite-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert create_res.status_code == 200

            invite_res = client.post(
                "/api/orgs/current/members/invite",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "invite-org",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "owner@example.com",
                },
                json={"email": "late@example.com", "role": "viewer"},
            )
            assert invite_res.status_code == 200

        conn = sqlite3.connect(main.DB_PATH)
        try:
            conn.execute(
                "UPDATE org_members SET invited_at = ? WHERE user_id = ?",
                ("2026-05-01T00:00:00Z", "late@example.com"),
            )
            conn.commit()
        finally:
            conn.close()

        with TestClient(main.app) as client:
            signup_res = client.post(
                "/api/auth/post-signup",
                headers=_principal_headers(secret="super-secret", email="late@example.com", org_id="wrong-org"),
            )

        assert signup_res.status_code == 400
        assert signup_res.json()["detail"] == "Invite expired, ask admin to resend"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
        main.settings.SUPABASE_SERVICE_ROLE_KEY = original_service_role_key


def test_invite_endpoint_blocks_cross_org_membership(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR

    monkeypatch.setattr("routers.orgs._send_supabase_email_invite", lambda **_kwargs: None)

    main.DB_PATH = str(tmp_path / "member_invites_conflict.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"

    try:
        with TestClient(main.app) as client:
            first_org = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com",
                    "email": "owner@example.com",
                    "org_name": "First Org",
                    "org_id": "first-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert first_org.status_code == 200

            second_org = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "second-owner@example.com",
                    "email": "second-owner@example.com",
                    "org_name": "Second Org",
                    "org_id": "second-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "trial",
                },
            )
            assert second_org.status_code == 200

            add_org_member(
                org_id="first-org",
                user_id="shared@example.com",
                user_email="shared@example.com",
                role="viewer",
                invited_by="owner@example.com",
            )

            invite_res = client.post(
                "/api/orgs/current/members/invite",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "second-org",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "second-owner@example.com",
                },
                json={"email": "shared@example.com", "role": "viewer"},
            )
            assert invite_res.status_code == 409
            assert invite_res.json()["detail"] == "User already belongs to another organization"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector


def test_existing_trial_user_can_accept_cross_org_invite_by_email(tmp_path, monkeypatch) -> None:
    original_db_path = main.DB_PATH
    original_settings_db_path = main.settings.DB_PATH
    original_api_key = main.settings.OPENAI_API_KEY
    original_ptsc_key = main.settings.APP_API_KEY
    original_connector = main.settings.DATA_CONNECTOR
    original_operations_store = main.settings.OPERATIONS_STORE
    original_learning_store = main.settings.LEARNING_STORE
    original_auth_mode = main.settings.AUTH_MODE
    original_auth_enabled = main.settings.AUTH_ENABLED
    original_secret = main.settings.AUTH_JWT_SECRET
    original_issuer = main.settings.AUTH_JWT_ISSUER
    original_audience = main.settings.AUTH_JWT_AUDIENCE
    original_supabase_url = main.settings.SUPABASE_URL
    original_service_role_key = main.settings.SUPABASE_SERVICE_ROLE_KEY

    monkeypatch.setattr("routers.orgs._send_supabase_email_invite", lambda **_kwargs: None)

    main.DB_PATH = str(tmp_path / "member_invites_cross_org_accept.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.LEARNING_STORE = "sqlite"
    main.settings.AUTH_MODE = "hybrid"
    main.settings.AUTH_ENABLED = False
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    main.settings.SUPABASE_SERVICE_ROLE_KEY = ""

    try:
        with TestClient(main.app) as client:
            trial_org = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial-user-uuid",
                    "email": "shared@example.com",
                    "org_name": "Trial Org",
                    "org_id": "trial-org",
                    "industry": "heavy_industry",
                    "role": "trial",
                    "plan": "trial",
                },
            )
            assert trial_org.status_code == 200
            paid_org = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "admin@example.com",
                    "email": "admin@example.com",
                    "org_name": "Paid Org",
                    "org_id": "paid-org",
                    "industry": "heavy_industry",
                    "role": "admin",
                    "plan": "growth",
                },
            )
            assert paid_org.status_code == 200

            invite_res = client.post(
                "/api/orgs/current/members/invite",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": "paid-org",
                    "X-PTSC-Role": "Admin",
                    "X-PTSC-User": "admin@example.com",
                },
                json={"email": "shared@example.com", "role": "viewer"},
            )
            assert invite_res.status_code == 200

            auth_headers = _principal_headers(
                secret="super-secret",
                email="shared@example.com",
                org_id="trial-org",
                role="trial",
            )
            token = auth_headers["Authorization"].split(" ", 1)[1]
            token_payload = token.split(".")[1]
            decoded = json.loads(base64.urlsafe_b64decode(token_payload + "=" * (-len(token_payload) % 4)))
            decoded["sub"] = "trial-user-uuid"
            auth_headers = {"Authorization": f"Bearer {_hs256_token('super-secret', decoded)}"}

            pending_res = client.get("/api/invites/pending", headers=auth_headers)
            assert pending_res.status_code == 200
            pending = pending_res.json()
            assert [item["org_id"] for item in pending] == ["paid-org"]

            accept_res = client.post("/api/invites/pending/accept", headers=auth_headers, json={"org_id": "paid-org"})
            assert accept_res.status_code == 200
            assert accept_res.json()["org_id"] == "paid-org"
            assert accept_res.json()["role"] == "viewer"

            rows = _member_rows(main.DB_PATH, "shared@example.com") + _member_rows(main.DB_PATH, "trial-user-uuid")
            assert not any(row["org_id"] == "trial-org" for row in rows)
            paid_rows = [row for row in rows if row["org_id"] == "paid-org"]
            assert len(paid_rows) == 1
            assert paid_rows[0]["user_id"] == "shared@example.com"
            assert paid_rows[0]["user_email"] == "shared@example.com"
            assert paid_rows[0]["invite_token"] is None

            current_org = client.get("/api/orgs/current", headers=auth_headers)
            assert current_org.status_code == 200
            assert current_org.json()["org_id"] == "paid-org"
    finally:
        main.DB_PATH = original_db_path
        main.settings.DB_PATH = original_settings_db_path
        main.settings.OPENAI_API_KEY = original_api_key
        main.settings.APP_API_KEY = original_ptsc_key
        main.settings.DATA_CONNECTOR = original_connector
        main.settings.OPERATIONS_STORE = original_operations_store
        main.settings.LEARNING_STORE = original_learning_store
        main.settings.AUTH_MODE = original_auth_mode
        main.settings.AUTH_ENABLED = original_auth_enabled
        main.settings.AUTH_JWT_SECRET = original_secret
        main.settings.AUTH_JWT_ISSUER = original_issuer
        main.settings.AUTH_JWT_AUDIENCE = original_audience
        main.settings.SUPABASE_URL = original_supabase_url
        main.settings.SUPABASE_SERVICE_ROLE_KEY = original_service_role_key
