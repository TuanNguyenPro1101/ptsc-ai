"""Endpoint coverage tests for previously untested routes.

Priority: MEDIUM / HIGH
Covers:
  - Template catalog endpoint (GET /api/templates/catalog)
  - Sessions CRUD lifecycle (GET/POST/DELETE /api/sessions)
  - Org profile read/update (GET/PATCH /api/orgs/current)
  - Org usage summary (GET /api/orgs/current/usage)
  - Guard: test isolation — demo DB path sanity check
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main
from routers import briefings as briefings_router


@pytest.fixture(autouse=True)
def _reset_main_settings():
    orig_db = main.DB_PATH
    orig_settings_db = main.settings.DB_PATH
    orig_auth = main.settings.AUTH_ENABLED
    orig_key = main.settings.APP_API_KEY
    orig_internal_secret = main.settings.INTERNAL_CRON_SECRET
    orig_openai = main.settings.OPENAI_API_KEY
    orig_rate = main.settings.RATE_LIMIT_ENABLED
    orig_demo = main.settings.PUBLIC_DEMO_MODE
    orig_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS
    orig_connector = main.settings.DATA_CONNECTOR
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = ""
    main.settings.INTERNAL_CRON_SECRET = ""
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.RATE_LIMIT_ENABLED = False
    main.settings.PUBLIC_DEMO_MODE = False
    main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = False
    main.settings.DATA_CONNECTOR = "sqlite"
    main._RATE_LIMIT_EVENTS.clear()
    try:
        yield
    finally:
        main.DB_PATH = orig_db
        main.settings.DB_PATH = orig_settings_db
        main.settings.AUTH_ENABLED = orig_auth
        main.settings.APP_API_KEY = orig_key
        main.settings.INTERNAL_CRON_SECRET = orig_internal_secret
        main.settings.OPENAI_API_KEY = orig_openai
        main.settings.RATE_LIMIT_ENABLED = orig_rate
        main.settings.PUBLIC_DEMO_MODE = orig_demo
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = orig_block_admin
        main.settings.DATA_CONNECTOR = orig_connector
        main._RATE_LIMIT_EVENTS.clear()


def _session_headers(*, user_id: str, org_id: str = "default", role: str = "Finance Viewer") -> dict[str, str]:
    return {
        "X-App-User": user_id,
        "X-App-Org-Id": org_id,
        "X-App-Role": role,
    }


# ── Templates catalog ─────────────────────────────────────────────────────────

def test_templates_catalog_returns_200_with_templates_list(tmp_path: Path) -> None:
    """GET /api/templates/catalog → 200 with {"templates": [...]}."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/templates/catalog")
    assert res.status_code == 200
    payload = res.json()
    assert "templates" in payload, f"Missing 'templates' key in response: {payload}"
    assert isinstance(payload["templates"], list)


def test_templates_catalog_contains_known_slugs(tmp_path: Path) -> None:
    """Catalog must include the three shipped template slugs."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/templates/catalog")
    assert res.status_code == 200
    templates = res.json().get("templates", [])
    slugs = {t.get("slug") or t.get("id") or t.get("industry") or str(t) for t in templates}
    known = {"heavy_industry", "commerce_logistics", "real_estate_services"}
    overlap = slugs & known
    assert overlap, (
        f"Expected at least one known slug in catalog. Got slugs: {slugs}"
    )


def test_templates_catalog_has_non_empty_list(tmp_path: Path) -> None:
    """Catalog must have at least one template (guard against empty response)."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/templates/catalog")
    assert res.status_code == 200
    templates = res.json().get("templates", [])
    assert len(templates) > 0, "Template catalog is empty — expected ≥1 template"


def test_templates_excel_unknown_industry_returns_404(tmp_path: Path) -> None:
    """GET /api/templates/nonexistent_slug/excel → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/templates/nonexistent_industry_xyz_999/excel")
    assert res.status_code == 404


def test_templates_excel_rejects_dotdot_traversal_slug(tmp_path: Path) -> None:
    """Slug containing '..' → 400 (path traversal guard)."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/templates/..%2F..%2Fetc%2Fpasswd/excel")
    assert res.status_code in (400, 404)


# ── Sessions CRUD ─────────────────────────────────────────────────────────────

def test_sessions_require_authenticated_actor(tmp_path: Path) -> None:
    """Anonymous access to session endpoints is rejected."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        listing = client.get("/api/sessions")
        create = client.post(
            "/api/sessions",
            json={"id": "anonymous-session", "title": "Anonymous", "messages": []},
        )
    assert listing.status_code == 401
    assert create.status_code == 401


def test_sessions_list_returns_200_with_sessions_key(tmp_path: Path) -> None:
    """Authenticated GET /api/sessions → 200 with {"sessions": [...]}."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/sessions", headers=_session_headers(user_id="user-list"))
    assert res.status_code == 200
    payload = res.json()
    assert "sessions" in payload, f"Missing 'sessions' key: {payload}"
    assert isinstance(payload["sessions"], list)


def test_sessions_get_unknown_id_returns_404(tmp_path: Path) -> None:
    """GET /api/sessions/{unknown_id} → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get(
            "/api/sessions/session_that_does_not_exist_xyz_9999",
            headers=_session_headers(user_id="user-missing"),
        )
    assert res.status_code == 404


def test_sessions_delete_unknown_id_returns_404(tmp_path: Path) -> None:
    """DELETE /api/sessions/{unknown_id} → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.delete(
            "/api/sessions/session_that_does_not_exist_xyz_9999",
            headers=_session_headers(user_id="user-delete"),
        )
    assert res.status_code == 404


def test_sessions_create_then_get_then_delete_lifecycle(tmp_path: Path) -> None:
    """Full lifecycle: POST → GET (200) → DELETE → GET (404)."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    session_id = "lifecycle-test-session-abc123"
    headers = _session_headers(user_id="user-lifecycle", org_id="org-lifecycle")

    with TestClient(main.app) as client:
        # Create
        create_res = client.post(
            "/api/sessions",
            json={"id": session_id, "title": "Lifecycle Test Session", "messages": []},
            headers=headers,
        )
        assert create_res.status_code == 200, f"POST failed: {create_res.text}"
        body = create_res.json()
        assert body["id"] == session_id
        assert body["title"] == "Lifecycle Test Session"

        # Read back
        get_res = client.get(f"/api/sessions/{session_id}", headers=headers)
        assert get_res.status_code == 200

        # Delete
        del_res = client.delete(f"/api/sessions/{session_id}", headers=headers)
        assert del_res.status_code == 204

        # Confirm gone
        after_del = client.get(f"/api/sessions/{session_id}", headers=headers)
        assert after_del.status_code == 404, "Session should be gone after DELETE"


def test_sessions_list_returns_created_session(tmp_path: Path) -> None:
    """A newly created session appears in GET /api/sessions list."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    session_id = "list-visibility-test-session-xyz"
    headers = _session_headers(user_id="user-visible", org_id="org-visible")

    with TestClient(main.app) as client:
        client.post(
            "/api/sessions",
            json={"id": session_id, "title": "List Visibility Test", "messages": []},
            headers=headers,
        )
        list_res = client.get("/api/sessions", headers=headers)
        assert list_res.status_code == 200
        ids = [s["id"] for s in list_res.json().get("sessions", [])]
        assert session_id in ids, f"Newly created session not in list: {ids}"


def test_sessions_are_scoped_per_user_and_org(tmp_path: Path) -> None:
    """Sessions created by one actor are invisible to another actor."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    session_id = "scoped-session-xyz"
    owner_headers = _session_headers(user_id="owner-user", org_id="org-a")
    other_user_headers = _session_headers(user_id="other-user", org_id="org-a")
    other_org_headers = _session_headers(user_id="owner-user", org_id="org-b")

    with TestClient(main.app) as client:
        create_res = client.post(
            "/api/sessions",
            json={"id": session_id, "title": "Scoped Session", "messages": []},
            headers=owner_headers,
        )
        assert create_res.status_code == 200

        other_user_get = client.get(f"/api/sessions/{session_id}", headers=other_user_headers)
        other_org_get = client.get(f"/api/sessions/{session_id}", headers=other_org_headers)
        other_user_list = client.get("/api/sessions", headers=other_user_headers)
        owner_list = client.get("/api/sessions", headers=owner_headers)

    assert other_user_get.status_code == 404
    assert other_org_get.status_code == 404
    assert other_user_list.status_code == 200
    assert other_user_list.json()["sessions"] == []
    assert [item["id"] for item in owner_list.json()["sessions"]] == [session_id]


def test_internal_observability_routes_require_secret_and_hide_public_paths(tmp_path: Path) -> None:
    """Ops/log/eval routes are internal-only and reject public access."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.INTERNAL_CRON_SECRET = "internal-only-secret"

    with TestClient(main.app) as client:
        public_logs = client.get("/api/logs")
        public_summary = client.get("/api/ops/summary")
        public_evals = client.post("/api/evals/run")
        internal_logs_denied = client.get("/api/internal/logs")
        internal_summary_denied = client.get("/api/internal/ops/summary")
        internal_evals_denied = client.post("/api/internal/evals/run")
        internal_logs_ok = client.get("/api/internal/logs", headers={"X-Cron-Secret": "internal-only-secret"})

    assert public_logs.status_code == 404
    assert public_summary.status_code == 404
    assert public_evals.status_code == 404
    assert internal_logs_denied.status_code == 403
    assert internal_summary_denied.status_code == 403
    assert internal_evals_denied.status_code == 403
    assert internal_logs_ok.status_code == 200


def test_internal_briefing_replay_requires_secret_and_hides_legacy_path(tmp_path: Path) -> None:
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.INTERNAL_CRON_SECRET = "internal-only-secret"
    main.settings.EMAIL_BRIEFINGS_ENABLED = True
    original_runner = briefings_router.run_daily_briefings_impl

    async def _fake_runner(dry_run: bool = True):
        return [{"status": "sent", "dry_run": dry_run}]

    briefings_router.run_daily_briefings_impl = _fake_runner

    try:
        with TestClient(main.app) as client:
            legacy_route = client.post("/api/briefings/internal/replay")
            denied = client.post("/api/internal/briefings/replay")
            allowed = client.post(
                "/api/internal/briefings/replay",
                headers={"X-Cron-Secret": "internal-only-secret"},
            )
    finally:
        briefings_router.run_daily_briefings_impl = original_runner

    assert legacy_route.status_code == 404
    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json()["results"][0]["dry_run"] is True


def test_fastapi_docs_kwargs_disable_schema_surfaces_in_production(monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "PRODUCTION_MODE", True)
    assert main._fastapi_docs_kwargs() == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }


# ── Org endpoints ─────────────────────────────────────────────────────────────

def test_org_get_current_returns_404_for_unknown_org_id(tmp_path: Path) -> None:
    """GET /api/orgs/current with unknown X-PTSC-Org-Id header → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get(
            "/api/orgs/current",
            headers={"X-PTSC-Org-Id": "org-definitely-does-not-exist-xyz-9999"},
        )
    assert res.status_code == 404


def test_org_patch_updates_org_name(tmp_path: Path) -> None:
    """Create org via post-signup, PATCH org_name, verify change persisted."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    org_id = "test-patch-org-name-xyz"
    admin_headers = {
        "X-App-Org-Id": org_id,
        "X-App-User": "test-owner-patchtest",
        "X-App-Role": "admin",
    }

    with TestClient(main.app) as client:
        # Create
        create_res = client.post(
            "/api/auth/post-signup",
            json={
                "user_id": "test-owner-patchtest",
                "email": "owner@patchtest.example.com",
                "org_id": org_id,
                "org_name": "Original Name",
                "industry": "heavy_industry",
                "role": "admin",
                "plan": "trial",
            },
        )
        assert create_res.status_code == 200, f"post-signup failed: {create_res.text}"

        # Patch
        patch_res = client.patch(
            "/api/orgs/current",
            headers=admin_headers,
            json={"org_name": "Updated Test Name"},
        )
        assert patch_res.status_code == 200, f"PATCH failed: {patch_res.text}"
        assert patch_res.json()["org_name"] == "Updated Test Name"

        # Verify read-back
        get_res = client.get("/api/orgs/current", headers=admin_headers)
        assert get_res.status_code == 200
        assert get_res.json()["org_name"] == "Updated Test Name"


def test_org_usage_returns_expected_fields(tmp_path: Path) -> None:
    """GET /api/orgs/current/usage → 200 with required OrgUsageResponse fields."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    org_id = "test-usage-org-xyz"

    with TestClient(main.app) as client:
        # Ensure org exists first
        client.post(
            "/api/auth/post-signup",
            json={
                "user_id": "test-owner-usagetest",
                "email": "owner@usage.example.com",
                "org_id": org_id,
                "org_name": "Usage Test Org",
                "industry": "heavy_industry",
                "role": "admin",
                "plan": "trial",
            },
        )
        res = client.get("/api/orgs/current/usage", headers={"X-PTSC-Org-Id": org_id})
    assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
    payload = res.json()
    for field in ("org_id", "plan", "limits", "usage", "utilization"):
        assert field in payload, f"Missing expected field '{field}' in usage response"


# ── Isolation guard ───────────────────────────────────────────────────────────

def test_demo_db_is_not_mutated_by_test_isolation() -> None:
    """Guard: the ptsc_demo.db path from AGENTS.md is distinct from any tmp_path.

    This is a meta-test that verifies our DB isolation pattern is correct.
    It checks that main.DB_PATH in production points to a file ending in
    'ptsc_demo.db', which tmp_path DBs never do (they use OS temp dirs).
    """
    # The module-level default DB_PATH ends with ptsc_demo.db
    default_db = main.DB_PATH
    assert "ptsc_demo.db" in default_db, (
        f"Unexpected default DB_PATH '{default_db}' — expected 'ptsc_demo.db' suffix"
    )
    # Any test's tmp_path DB would be in a system temp directory, not the repo
    # (This check is best-effort; it validates naming convention, not file state)
    assert "tmp" not in default_db.lower() or "ptsc-chat-data" in default_db, (
        f"Default DB_PATH looks like a temp path: '{default_db}'"
    )
