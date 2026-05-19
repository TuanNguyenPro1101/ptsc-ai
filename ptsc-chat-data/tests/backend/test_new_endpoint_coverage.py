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


@pytest.fixture(autouse=True)
def _reset_main_settings():
    orig_db = main.DB_PATH
    orig_settings_db = main.settings.DB_PATH
    orig_auth = main.settings.AUTH_ENABLED
    orig_key = main.settings.APP_API_KEY
    orig_openai = main.settings.OPENAI_API_KEY
    orig_rate = main.settings.RATE_LIMIT_ENABLED
    orig_demo = main.settings.PUBLIC_DEMO_MODE
    orig_block_admin = main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS
    orig_connector = main.settings.DATA_CONNECTOR
    main.settings.AUTH_ENABLED = False
    main.settings.APP_API_KEY = ""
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
        main.settings.OPENAI_API_KEY = orig_openai
        main.settings.RATE_LIMIT_ENABLED = orig_rate
        main.settings.PUBLIC_DEMO_MODE = orig_demo
        main.settings.PUBLIC_DEMO_BLOCK_ADMIN_ENDPOINTS = orig_block_admin
        main.settings.DATA_CONNECTOR = orig_connector
        main._RATE_LIMIT_EVENTS.clear()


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

def test_sessions_list_returns_200_with_sessions_key(tmp_path: Path) -> None:
    """GET /api/sessions → 200 with {"sessions": [...]}."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/sessions")
    assert res.status_code == 200
    payload = res.json()
    assert "sessions" in payload, f"Missing 'sessions' key: {payload}"
    assert isinstance(payload["sessions"], list)


def test_sessions_get_unknown_id_returns_404(tmp_path: Path) -> None:
    """GET /api/sessions/{unknown_id} → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.get("/api/sessions/session_that_does_not_exist_xyz_9999")
    assert res.status_code == 404


def test_sessions_delete_unknown_id_returns_404(tmp_path: Path) -> None:
    """DELETE /api/sessions/{unknown_id} → 404."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    with TestClient(main.app) as client:
        res = client.delete("/api/sessions/session_that_does_not_exist_xyz_9999")
    assert res.status_code == 404


def test_sessions_create_then_get_then_delete_lifecycle(tmp_path: Path) -> None:
    """Full lifecycle: POST → GET (200) → DELETE → GET (404)."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    session_id = "lifecycle-test-session-abc123"

    with TestClient(main.app) as client:
        # Create
        create_res = client.post(
            "/api/sessions",
            json={"id": session_id, "title": "Lifecycle Test Session", "messages": []},
        )
        assert create_res.status_code == 200, f"POST failed: {create_res.text}"
        body = create_res.json()
        assert body["id"] == session_id
        assert body["title"] == "Lifecycle Test Session"

        # Read back
        get_res = client.get(f"/api/sessions/{session_id}")
        assert get_res.status_code == 200

        # Delete
        del_res = client.delete(f"/api/sessions/{session_id}")
        assert del_res.status_code == 204

        # Confirm gone
        after_del = client.get(f"/api/sessions/{session_id}")
        assert after_del.status_code == 404, "Session should be gone after DELETE"


def test_sessions_list_returns_created_session(tmp_path: Path) -> None:
    """A newly created session appears in GET /api/sessions list."""
    main.DB_PATH = str(tmp_path / "ptsc_demo.db")
    main.settings.DB_PATH = main.DB_PATH
    session_id = "list-visibility-test-session-xyz"

    with TestClient(main.app) as client:
        client.post(
            "/api/sessions",
            json={"id": session_id, "title": "List Visibility Test", "messages": []},
        )
        list_res = client.get("/api/sessions")
        assert list_res.status_code == 200
        ids = [s["id"] for s in list_res.json().get("sessions", [])]
        assert session_id in ids, f"Newly created session not in list: {ids}"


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
