"""ORCA MCP Gateway — HTTP transport for external agent tool calls.

Feature-flagged: only mounted when MCP_GATEWAY_ENABLED=true.
Mount point: app.mount("/mcp/v1", mcp_app)

Protocol:
  GET  /mcp/v1/tools         → list available tools (MCP tool discovery)
  POST /mcp/v1/call          → invoke a tool (MCP tool call)
  GET  /mcp/v1/health        → liveness probe

Auth: Bearer JWT issued by scripts/issue_mcp_token.py.
JWT payload: {"org_id": str, "agent_id": str, "scopes": list[str], "exp": int}
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from config import settings
from mcp.registry import all_mcp_tool_schemas, get_capability

mcp_app = FastAPI(title="ORCA MCP Gateway", docs_url=None, redoc_url=None)

_TOOL_HANDLERS = {
    "orca.query": "mcp.tools.query",
    "orca.rag.search": "mcp.tools.rag_search",
    "orca.semantic.lookup": "mcp.tools.semantic_lookup",
}

# PII field names to scrub from rows before returning to external agents (NĐ13/P3).
_PII_FIELDS = frozenset({
    "customer_name", "khach_hang", "ten_khach_hang",
    "user_name", "email", "phone", "so_dien_thoai",
    "contact_name", "nguoi_lien_he",
})


def _verify_jwt(token: str) -> dict[str, Any]:
    """Verify MCP JWT; return payload or raise HTTPException 401."""
    try:
        import jwt as pyjwt
    except ImportError:
        raise HTTPException(status_code=500, detail="PyJWT not installed")
    secret = str(settings.AUTH_JWT_SECRET or "").strip()
    if not secret:
        raise HTTPException(status_code=500, detail="AUTH_JWT_SECRET not configured")
    try:
        return pyjwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "org_id"]})
    except pyjwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="MCP token expired")
    except pyjwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid MCP token: {exc}")


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("Authorization") or request.headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    return auth[7:].strip()


def _check_scope(payload: dict[str, Any], tool_name: str) -> None:
    scopes: list[str] = payload.get("scopes") or []
    if tool_name not in scopes and "*" not in scopes:
        raise HTTPException(status_code=403, detail=f"Token scope does not include '{tool_name}'")


def _mask_pii_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace PII field values with '[REDACTED]' in each row."""
    masked = []
    for row in rows:
        masked.append({
            k: "[REDACTED]" if str(k).lower() in _PII_FIELDS else v
            for k, v in row.items()
        })
    return masked


def _write_audit(*, org_id: str, agent_id: str, tool_name: str, success: bool) -> None:
    try:
        from operational_store import OperationalStore
        from observability import utcnow_iso
        store = OperationalStore(str(settings.DB_PATH))
        store.append_audit_log({
            "tenant_id": org_id,
            "user_id": agent_id,
            "action": tool_name,
            "source": "mcp_gateway",
            "created_at": utcnow_iso(),
        })
    except Exception:
        pass


class ToolCallRequest(BaseModel):
    tool: str
    input: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@mcp_app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "gateway": "mcp/v1"}


@mcp_app.get("/tools")
async def list_tools(request: Request) -> dict[str, Any]:
    """Return available tool schemas (MCP tool discovery)."""
    _verify_jwt(_extract_bearer(request))
    return {"tools": all_mcp_tool_schemas()}


@mcp_app.post("/call")
async def tool_call(request: Request, body: ToolCallRequest) -> JSONResponse:
    """Invoke an ORCA tool via MCP.

    Pipeline:
      1. Verify JWT → extract org_id + agent_id + scopes
      2. Check capability exists
      3. Check scope
      4. Dispatch to tool handler
      5. Mask PII in rows
      6. Write audit log
      7. Return MCP-formatted response
    """
    token = _extract_bearer(request)
    payload = _verify_jwt(token)
    org_id: str = str(payload.get("org_id") or "").strip()
    agent_id: str = str(payload.get("agent_id") or "unknown").strip()
    tool_name = str(body.tool or "").strip()

    if not get_capability(tool_name):
        raise HTTPException(status_code=404, detail=f"Unknown tool: '{tool_name}'")

    _check_scope(payload, tool_name)

    handler_module = _TOOL_HANDLERS.get(tool_name)
    if not handler_module:
        raise HTTPException(status_code=501, detail=f"Tool '{tool_name}' has no handler")

    import importlib
    mod = importlib.import_module(handler_module)
    db_path = str(settings.DB_PATH)

    try:
        result: dict[str, Any] = await mod.handle(body.input, org_id=org_id, db_path=db_path)
    except Exception as exc:
        _write_audit(org_id=org_id, agent_id=agent_id, tool_name=tool_name, success=False)
        raise HTTPException(status_code=500, detail=f"Tool execution error: {exc}") from exc

    if "rows" in result:
        result["rows"] = _mask_pii_rows(result["rows"])

    _write_audit(org_id=org_id, agent_id=agent_id, tool_name=tool_name, success=True)

    return JSONResponse(content={"result": result, "tool": tool_name, "org_id": org_id})
