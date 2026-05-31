"""Tests for F-MCP.1 MCP Gateway — registry, auth, dispatch, PII masking."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest


# ---------------------------------------------------------------------------
# Registry tests
# ---------------------------------------------------------------------------

def test_load_capabilities_returns_expected_entries():
    from mcp.registry import load_capabilities
    load_capabilities.cache_clear()
    caps = load_capabilities()
    assert len(caps) == 8


def test_load_capabilities_contains_expected_tools():
    from mcp.registry import load_capabilities
    load_capabilities.cache_clear()
    caps = load_capabilities()
    assert "orca.query" in caps
    assert "orca.rag.search" in caps
    assert "orca.semantic.lookup" in caps
    assert "orca.data.import" in caps
    assert "orca.data.schema_import" in caps
    assert "orca.data.quality" in caps
    assert "orca.web_company_fusion" in caps
    assert "orca.org.export" in caps


def test_get_capability_returns_dict():
    from mcp.registry import get_capability
    cap = get_capability("orca.query")
    assert cap is not None
    assert cap["name"] == "orca.query"
    assert "permissions" in cap
    assert "input_schema" in cap


def test_get_capability_unknown_returns_none():
    from mcp.registry import get_capability
    assert get_capability("orca.nonexistent") is None


def test_mcp_tool_schema_format():
    from mcp.registry import mcp_tool_schema
    schema = mcp_tool_schema("orca.query")
    assert schema is not None
    assert schema["name"] == "orca.query"
    assert "description" in schema
    assert "inputSchema" in schema
    assert schema["inputSchema"]["type"] == "object"


def test_all_mcp_tool_schemas_count():
    from mcp.registry import all_mcp_tool_schemas
    schemas = all_mcp_tool_schemas()
    assert len(schemas) == 8


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def _make_jwt(org_id: str, agent_id: str, scopes: list[str], secret: str = "test-secret", ttl: int = 3600) -> str:
    import jwt as pyjwt
    now = int(time.time())
    return pyjwt.encode(
        {"org_id": org_id, "agent_id": agent_id, "scopes": scopes, "iat": now, "exp": now + ttl},
        secret, algorithm="HS256"
    )


# ---------------------------------------------------------------------------
# Gateway endpoint tests via TestClient
# ---------------------------------------------------------------------------

@pytest.fixture
def mcp_client(monkeypatch):
    from fastapi.testclient import TestClient
    from mcp.registry import load_capabilities
    from mcp import gateway as gw_mod

    load_capabilities.cache_clear()
    monkeypatch.setattr(gw_mod.settings, "AUTH_JWT_SECRET", "test-secret")
    monkeypatch.setattr(gw_mod.settings, "DB_PATH", ":memory:")
    client = TestClient(gw_mod.mcp_app, raise_server_exceptions=False)
    return client


def test_health_endpoint(mcp_client):
    r = mcp_client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_tools_endpoint_requires_auth(mcp_client):
    r = mcp_client.get("/tools")
    assert r.status_code == 401


def test_tools_endpoint_returns_schemas(mcp_client):
    token = _make_jwt("org1", "agent1", ["orca.query"])
    r = mcp_client.get("/tools", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    data = r.json()
    assert "tools" in data
    assert len(data["tools"]) == 8


def test_call_requires_bearer(mcp_client):
    r = mcp_client.post("/call", json={"tool": "orca.query", "input": {"question": "test"}})
    assert r.status_code == 401


def test_call_rejects_wrong_scope(mcp_client, monkeypatch):
    token = _make_jwt("org1", "agent1", ["orca.semantic.lookup"])
    r = mcp_client.post(
        "/call",
        headers={"Authorization": f"Bearer {token}"},
        json={"tool": "orca.query", "input": {"question": "test"}},
    )
    assert r.status_code == 403
    assert "scope" in r.json()["detail"].lower()


def test_call_rejects_unknown_tool(mcp_client):
    token = _make_jwt("org1", "agent1", ["orca.nonexistent"])
    r = mcp_client.post(
        "/call",
        headers={"Authorization": f"Bearer {token}"},
        json={"tool": "orca.nonexistent", "input": {}},
    )
    assert r.status_code == 404


def test_call_rejects_expired_token(mcp_client):
    token = _make_jwt("org1", "agent1", ["orca.query"], ttl=-1)
    r = mcp_client.post(
        "/call",
        headers={"Authorization": f"Bearer {token}"},
        json={"tool": "orca.query", "input": {"question": "test"}},
    )
    assert r.status_code == 401
    assert "expired" in r.json()["detail"].lower()


def test_call_wildcard_scope_allowed(mcp_client, monkeypatch):
    from mcp import gateway as gw_mod

    async def _fake_handle(input_data, *, org_id, db_path):
        return {"sql": "SELECT 1", "rows": [], "columns": [], "tables_used": []}

    with patch.dict(gw_mod._TOOL_HANDLERS, {"orca.query": "mcp.tools.query"}):
        import mcp.tools.query as qt
        with patch.object(qt, "handle", side_effect=_fake_handle):
            token = _make_jwt("org1", "agent1", ["*"])
            r = mcp_client.post(
                "/call",
                headers={"Authorization": f"Bearer {token}"},
                json={"tool": "orca.query", "input": {"question": "test"}},
            )
    assert r.status_code == 200
    assert r.json()["tool"] == "orca.query"


def test_call_dispatches_semantic_lookup(mcp_client, monkeypatch):
    from mcp import gateway as gw_mod
    import mcp.tools.semantic_lookup as sl

    async def _fake_handle(input_data, *, org_id, db_path):
        return {"metrics": [{"name": "revenue_recognized"}], "count": 1}

    with patch.object(sl, "handle", side_effect=_fake_handle):
        token = _make_jwt("org1", "agent1", ["orca.semantic.lookup"])
        r = mcp_client.post(
            "/call",
            headers={"Authorization": f"Bearer {token}"},
            json={"tool": "orca.semantic.lookup", "input": {"metric_name": "revenue"}},
        )
    assert r.status_code == 200
    result = r.json()["result"]
    assert result["count"] == 1


# ---------------------------------------------------------------------------
# PII masking
# ---------------------------------------------------------------------------

def test_pii_masking_scrubs_known_fields():
    from mcp.gateway import _mask_pii_rows
    rows = [
        {"revenue": 1000, "customer_name": "Nguyen Van A", "project": "EPC-001"},
        {"revenue": 2000, "email": "user@example.com", "project": "EPC-002"},
    ]
    masked = _mask_pii_rows(rows)
    assert masked[0]["customer_name"] == "[REDACTED]"
    assert masked[1]["email"] == "[REDACTED]"
    assert masked[0]["revenue"] == 1000
    assert masked[0]["project"] == "EPC-001"


def test_pii_masking_leaves_non_pii_intact():
    from mcp.gateway import _mask_pii_rows
    rows = [{"revenue": 500, "project_id": "P001", "cost": 300}]
    masked = _mask_pii_rows(rows)
    assert masked[0] == {"revenue": 500, "project_id": "P001", "cost": 300}


# ---------------------------------------------------------------------------
# Tool handlers (unit)
# ---------------------------------------------------------------------------

def test_semantic_lookup_handler_filters_by_name():
    import asyncio
    from mcp.tools.semantic_lookup import handle
    from mcp.registry import load_capabilities
    load_capabilities.cache_clear()

    result = asyncio.run(handle({"metric_name": "revenue"}, org_id="default", db_path=":memory:"))
    assert "metrics" in result
    for m in result["metrics"]:
        name_or_label = str(m.get("name") or "") + str(m.get("label") or "")
        assert "revenue" in name_or_label.lower() or any(
            "revenue" in str(a).lower() for a in (m.get("aliases") or [])
        )


def test_semantic_lookup_handler_no_filter_returns_all():
    import asyncio
    from mcp.tools.semantic_lookup import handle
    result = asyncio.run(handle({}, org_id="default", db_path=":memory:"))
    assert result["count"] > 0


def test_rag_search_handler_disabled_returns_error():
    import asyncio
    from mcp.tools.rag_search import handle
    from config import settings as cfg
    original = cfg.ENABLE_RAG
    cfg.ENABLE_RAG = False
    try:
        result = asyncio.run(handle({"query": "test"}, org_id="default", db_path=":memory:"))
        assert "error" in result
    finally:
        cfg.ENABLE_RAG = original
