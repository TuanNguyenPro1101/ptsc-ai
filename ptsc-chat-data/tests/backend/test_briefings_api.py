from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import shutil
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import briefing_engine
import main
from sqlite_migrations import run_migrations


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


def _patch_settings(tmp_path: Path) -> tuple[dict[str, object], str]:
    db_path = str(tmp_path / "briefings.db")
    shutil.copyfile(Path(__file__).resolve().parents[2] / "ptsc_demo.db", db_path)
    originals: dict[str, object] = {
        "DB_PATH": main.DB_PATH,
        "settings_DB_PATH": main.settings.DB_PATH,
        "OPENAI_API_KEY": main.settings.OPENAI_API_KEY,
        "AUTH_MODE": main.settings.AUTH_MODE,
        "AUTH_ENABLED": main.settings.AUTH_ENABLED,
        "AUTH_JWT_SECRET": main.settings.AUTH_JWT_SECRET,
        "AUTH_JWT_ISSUER": main.settings.AUTH_JWT_ISSUER,
        "AUTH_JWT_AUDIENCE": main.settings.AUTH_JWT_AUDIENCE,
        "SUPABASE_URL": main.settings.SUPABASE_URL,
        "DATA_CONNECTOR": main.settings.DATA_CONNECTOR,
        "OPERATIONS_STORE": main.settings.OPERATIONS_STORE,
        "RBAC_ENABLED": main.settings.RBAC_ENABLED,
        "EMAIL_BRIEFINGS_ENABLED": main.settings.EMAIL_BRIEFINGS_ENABLED,
        "RESEND_API_KEY": main.settings.RESEND_API_KEY,
    }
    main.DB_PATH = db_path
    main.settings.DB_PATH = db_path
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.AUTH_MODE = "jwt"
    main.settings.AUTH_ENABLED = True
    main.settings.AUTH_JWT_SECRET = "super-secret"
    main.settings.AUTH_JWT_ISSUER = "https://example.supabase.co/auth/v1"
    main.settings.AUTH_JWT_AUDIENCE = "authenticated"
    main.settings.SUPABASE_URL = ""
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"
    main.settings.RBAC_ENABLED = False
    main.settings.EMAIL_BRIEFINGS_ENABLED = True
    main.settings.RESEND_API_KEY = "sk-resend-test"
    run_migrations(db_path)
    return originals, db_path


def _restore_settings(originals: dict[str, object]) -> None:
    main.DB_PATH = str(originals["DB_PATH"])
    main.settings.DB_PATH = str(originals["settings_DB_PATH"])
    main.settings.OPENAI_API_KEY = str(originals["OPENAI_API_KEY"])
    main.settings.AUTH_MODE = str(originals["AUTH_MODE"])
    main.settings.AUTH_ENABLED = bool(originals["AUTH_ENABLED"])
    main.settings.AUTH_JWT_SECRET = str(originals["AUTH_JWT_SECRET"])
    main.settings.AUTH_JWT_ISSUER = str(originals["AUTH_JWT_ISSUER"])
    main.settings.AUTH_JWT_AUDIENCE = str(originals["AUTH_JWT_AUDIENCE"])
    main.settings.SUPABASE_URL = str(originals["SUPABASE_URL"])
    main.settings.DATA_CONNECTOR = str(originals["DATA_CONNECTOR"])
    main.settings.OPERATIONS_STORE = str(originals["OPERATIONS_STORE"])
    main.settings.RBAC_ENABLED = bool(originals["RBAC_ENABLED"])
    main.settings.EMAIL_BRIEFINGS_ENABLED = bool(originals["EMAIL_BRIEFINGS_ENABLED"])
    main.settings.RESEND_API_KEY = str(originals["RESEND_API_KEY"])


def _seed_org(db_path: str, *, org_id: str, tier: str | None, admin_email: str, member_email: str = "member@example.com") -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO orgs (
                org_id, org_name, industry, plan, billing_status, created_at, updated_at,
                tier, seat_limit, activated_at
            )
            VALUES (?, 'ORCA Test', 'heavy_industry', ?, 'active', datetime('now'), datetime('now'), ?, ?, datetime('now'))
            """,
            (org_id, "active" if tier else "trial", tier, 3 if tier == "starter" else 10 if tier == "growth" else 30 if tier == "business" else None),
        )
        conn.execute(
            "INSERT INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?, ?, ?, 'admin', datetime('now'))",
            (org_id, admin_email, admin_email),
        )
        conn.execute(
            "INSERT INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES (?, ?, ?, 'viewer', datetime('now'))",
            (org_id, member_email, member_email),
        )
        conn.commit()
    finally:
        conn.close()


def _create_briefing(client: TestClient, headers: dict[str, str], payload: dict[str, object] | None = None):
    body = payload or {}
    return client.post("/api/briefings", json=body, headers=headers)


def test_trial_org_cannot_use_briefings(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-trial", tier=None, admin_email="trial-admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-trial", email="trial-admin@example.com", role="trial")
        with TestClient(main.app) as client:
            resp = client.get("/api/briefings", headers=headers)
        assert resp.status_code == 403
    finally:
        _restore_settings(originals)


def test_list_briefings_returns_actor_user_id(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-growth", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            created = _create_briefing(client, headers)
            assert created.status_code == 200, created.text
            resp = client.get("/api/briefings", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["actor_user_id"] == "admin@example.com"
    finally:
        _restore_settings(originals)


def test_member_can_only_create_self_briefing(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-starter", tier="starter", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-starter", email="member@example.com", role="viewer")
        with TestClient(main.app) as client:
            bad = _create_briefing(client, headers, {"recipients": ["admin@example.com"]})
            ok = _create_briefing(client, headers)
        assert bad.status_code == 403
        assert "themselves" in bad.json()["detail"].lower()
        assert ok.status_code == 200, ok.text
    finally:
        _restore_settings(originals)


def test_starter_admin_cannot_add_other_recipient_or_second_schedule(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-starter", tier="starter", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-starter", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            recipient_fail = _create_briefing(client, headers, {"recipients": ["member@example.com"]})
            first = _create_briefing(client, headers)
            second_fail = _create_briefing(client, headers, {"name": "Another Brief"})
        assert recipient_fail.status_code == 403
        assert "self briefings" in recipient_fail.json()["detail"].lower()
        assert first.status_code == 200, first.text
        assert second_fail.status_code == 403
        assert "one briefing per user" in second_fail.json()["detail"].lower()
    finally:
        _restore_settings(originals)


def test_growth_admin_can_add_member_recipient(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-growth", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            resp = _create_briefing(client, headers, {"recipients": ["admin@example.com", "member@example.com"]})
        assert resp.status_code == 200, resp.text
        assert resp.json()["recipients"] == ["admin@example.com", "member@example.com"]
    finally:
        _restore_settings(originals)


def test_business_user_can_create_multiple_schedules(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-business", tier="business", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-business", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            first = _create_briefing(client, headers, {"name": "Morning"})
            second = _create_briefing(client, headers, {"name": "Ops Deep Dive"})
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
    finally:
        _restore_settings(originals)


def test_external_recipient_is_rejected(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-growth", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            resp = _create_briefing(client, headers, {"recipients": ["outsider@example.com"]})
        assert resp.status_code == 403
        assert "external recipients" in resp.json()["detail"].lower()
    finally:
        _restore_settings(originals)


def test_briefing_requires_at_least_one_kpi(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        headers = _auth_headers(secret="super-secret", org_id="org-growth", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            resp = _create_briefing(client, headers, {"kpi_set": []})
        assert resp.status_code == 403
        assert "at least one kpi" in resp.json()["detail"].lower()
    finally:
        _restore_settings(originals)


def test_send_test_uses_self_email_and_records_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        monkeypatch.setattr(briefing_engine, "generate_text_sync", lambda **_: "Tổng quan ổn định và cần theo dõi sát.")
        monkeypatch.setattr(briefing_engine, "_send_email", lambda **_: {"id": "resend-briefing-test"})
        headers = _auth_headers(secret="super-secret", org_id="org-growth", email="admin@example.com", role="admin")
        with TestClient(main.app) as client:
            created = _create_briefing(client, headers)
            assert created.status_code == 200, created.text
            schedule_id = created.json()["id"]
            sent = client.post(f"/api/briefings/{schedule_id}/send-test", headers=headers)
            history = client.get("/api/briefings", headers=headers)
        assert sent.status_code == 200, sent.text
        assert sent.json()["status"] == "sent"
        delivery_rows = [row for row in history.json()["history"] if row["briefing_id"] == schedule_id]
        assert delivery_rows
        assert any(row["recipient_email"] == "admin@example.com" for row in delivery_rows)
    finally:
        _restore_settings(originals)


def test_daily_briefings_retry_same_day_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from briefing_store import BriefingStore

    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        store = BriefingStore()
        org = briefing_engine.get_org("org-growth")
        schedule = store.create_schedule(
            briefing_engine.default_schedule_payload(
                org=org,
                owner_user_id="admin@example.com",
                created_by="admin@example.com",
            )
        )

        async def _fake_build_snapshot_bundle(**_kwargs):
            return []

        monkeypatch.setattr(briefing_engine, "build_snapshot_bundle", _fake_build_snapshot_bundle)
        monkeypatch.setattr(briefing_engine, "detect_anomalies", lambda **_: [])
        monkeypatch.setattr(
            briefing_engine,
            "render_briefing_email",
            lambda **_: {"subject": "ORCA Daily Brief", "body_html": "<p>OK</p>"},
        )
        monkeypatch.setattr(briefing_engine, "append_briefing_audit", lambda **_: None)

        sent_calls: list[dict[str, object]] = []

        def _fake_send_email(**kwargs):
            sent_calls.append(kwargs)
            return {"id": f"briefing-{len(sent_calls)}"}

        monkeypatch.setattr(briefing_engine, "_send_email", _fake_send_email)

        class _FirstRunDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 7, 6, 0, 30, tzinfo=UTC)

        class _RetryRunDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 7, 6, 0, 31, tzinfo=UTC)

        monkeypatch.setattr(briefing_engine, "datetime", _FirstRunDateTime)
        first = asyncio.run(briefing_engine.run_daily_briefings_impl(dry_run=False))

        monkeypatch.setattr(briefing_engine, "datetime", _RetryRunDateTime)
        second = asyncio.run(briefing_engine.run_daily_briefings_impl(dry_run=False))

        history = store.list_history(org_id="org-growth", owner_user_id="admin@example.com")
    finally:
        _restore_settings(originals)

    assert first == [{"org_id": "org-growth", "briefing_id": schedule["id"], "status": "sent", "delivery_count": 1, "sent": 1, "failed": 0, "previewed": 0}]
    assert second == [{"org_id": "org-growth", "briefing_id": schedule["id"], "status": "skipped", "reason": "already_ran", "delivery_count": 1}]
    assert len(sent_calls) == 1
    assert len(history) == 1
    assert history[0]["scheduled_at"] == "2026-07-06T00:00:00Z"


def test_daily_briefing_allows_same_day_rerun_after_reimport(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                """
                UPDATE orgs
                SET active_import_batch_id = ?, active_imported_at = ?
                WHERE org_id = ?
                """,
                ("batch-a", "2026-07-06T00:10:00Z", "org-growth"),
            )
            conn.commit()
        finally:
            conn.close()

        store = briefing_engine.BriefingStore(db_path)
        schedule = store.create_schedule(
            {
                "org_id": "org-growth",
                "owner_user_id": "admin@example.com",
                "name": "Executive daily briefing",
                "enabled": True,
                "kpi_set": [],
                "sections": {},
                "recipients": ["admin@example.com"],
                "created_by": "admin@example.com",
            }
        )

        async def _fake_build_snapshot_bundle(**_kwargs):
            return []

        sent_calls: list[dict[str, object]] = []

        def _fake_send_email(**kwargs):
            sent_calls.append(kwargs)
            return {"id": f"briefing-{len(sent_calls)}"}

        monkeypatch.setattr(briefing_engine, "build_snapshot_bundle", _fake_build_snapshot_bundle)
        monkeypatch.setattr(briefing_engine, "detect_anomalies", lambda **_: [])
        monkeypatch.setattr(
            briefing_engine,
            "render_briefing_email",
            lambda **_: {"subject": "ORCA Daily Brief", "body_html": "<p>OK</p>"},
        )
        monkeypatch.setattr(briefing_engine, "append_briefing_audit", lambda **_: None)
        monkeypatch.setattr(briefing_engine, "_send_email", _fake_send_email)

        class _FirstRunDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 7, 6, 0, 30, tzinfo=UTC)

        class _SecondRunDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 7, 6, 0, 40, tzinfo=UTC)

        monkeypatch.setattr(briefing_engine, "datetime", _FirstRunDateTime)
        first = asyncio.run(briefing_engine.run_daily_briefings_impl(dry_run=False))

        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                """
                UPDATE orgs
                SET active_import_batch_id = ?, active_imported_at = ?
                WHERE org_id = ?
                """,
                ("batch-b", "2026-07-06T00:35:00Z", "org-growth"),
            )
            conn.commit()
        finally:
            conn.close()

        monkeypatch.setattr(briefing_engine, "datetime", _SecondRunDateTime)
        second = asyncio.run(briefing_engine.run_daily_briefings_impl(dry_run=False))
        history = store.list_history(org_id="org-growth", owner_user_id="admin@example.com")
    finally:
        _restore_settings(originals)

    assert first == [{"org_id": "org-growth", "briefing_id": schedule["id"], "status": "sent", "delivery_count": 1, "sent": 1, "failed": 0, "previewed": 0}]
    assert second == [{"org_id": "org-growth", "briefing_id": schedule["id"], "status": "sent", "delivery_count": 1, "sent": 1, "failed": 0, "previewed": 0}]
    assert len(sent_calls) == 2
    assert len(history) == 2


def test_snapshot_respects_recipient_rbac_scope(tmp_path: Path) -> None:
    originals, db_path = _patch_settings(tmp_path)
    try:
        main.settings.RBAC_ENABLED = True
        _seed_org(db_path, org_id="org-growth", tier="growth", admin_email="admin@example.com")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            business_units = conn.execute("SELECT business_unit_id FROM dim_business_unit ORDER BY business_unit_id").fetchall()
            assert len(business_units) >= 2
            allowed_bu = str(business_units[0]["business_unit_id"])
            conn.execute(
                """
                INSERT INTO pilot_user_policy (user_id, role, scope_type, scope_value, created_at)
                VALUES ('member@example.com', 'viewer', 'business_unit', ?, datetime('now'))
                """,
                (allowed_bu,),
            )
            conn.commit()
            total_row = conn.execute("SELECT SUM(f.revenue) AS total FROM fact_project_finance f").fetchone()
            scoped_row = conn.execute(
                """
                SELECT SUM(f.revenue) AS total
                FROM fact_project_finance f
                JOIN dim_project p ON p.project_id = f.project_id
                WHERE p.business_unit_id = ?
                """,
                (allowed_bu,),
            ).fetchone()
        finally:
            conn.close()

        org = briefing_engine.get_org("org-growth")
        access_context = briefing_engine.build_recipient_access_context(org_id="org-growth", recipient_user_id="member@example.com")
        snapshot = asyncio.run(
            briefing_engine.build_metric_snapshot(
                metric_name="revenue_recognized",
                org=org or {"org_id": "org-growth"},
                access_context=access_context,
            )
        )
        assert snapshot.value == int(scoped_row["total"]) if float(scoped_row["total"]).is_integer() else float(scoped_row["total"])
        assert float(snapshot.value or 0) < float(total_row["total"] or 0)
    finally:
        _restore_settings(originals)
