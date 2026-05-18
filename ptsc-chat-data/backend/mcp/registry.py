"""MCP capability registry loader.

Reads templates/_shared/capabilities.yml and returns an in-memory dict keyed
by capability name. Matches ADR-014 (hybrid YAML + in-memory, runtime enforcement
deferred to Year 2).
"""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

_CAPABILITIES_PATH = Path(__file__).resolve().parents[2] / "templates" / "_shared" / "capabilities.yml"


@functools.lru_cache(maxsize=1)
def load_capabilities() -> dict[str, dict[str, Any]]:
    """Return dict keyed by capability name from capabilities.yml.

    Returns {} if the file is missing or pyyaml is not installed.
    """
    try:
        import yaml
    except ImportError:
        return {}
    if not _CAPABILITIES_PATH.exists():
        return {}
    try:
        data = yaml.safe_load(_CAPABILITIES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    result: dict[str, dict[str, Any]] = {}
    for cap in (data or {}).get("capabilities", []):
        name = str(cap.get("name") or "").strip()
        if name:
            result[name] = dict(cap)
    return result


def get_capability(name: str) -> dict[str, Any] | None:
    return load_capabilities().get(name)


def list_capabilities() -> list[dict[str, Any]]:
    return list(load_capabilities().values())


def mcp_tool_schema(name: str) -> dict[str, Any] | None:
    """Return MCP-formatted tool schema for a capability, or None if unknown."""
    cap = get_capability(name)
    if not cap:
        return None
    return {
        "name": name,
        "description": str(cap.get("description") or "").strip(),
        "inputSchema": cap.get("input_schema") or {"type": "object", "properties": {}, "required": []},
    }


def all_mcp_tool_schemas() -> list[dict[str, Any]]:
    return [schema for name in load_capabilities() if (schema := mcp_tool_schema(name))]
