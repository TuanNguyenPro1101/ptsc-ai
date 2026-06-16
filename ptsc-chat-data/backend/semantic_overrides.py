"""C4.1 — versioned tenant semantic override storage.

Each save inserts a new version row; old versions beyond MAX_VERSIONS are pruned.
The latest version is used at query time (highest precedence in metric merge).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from config import settings
from observability import utcnow_iso

MAX_VERSIONS = 10


def _legacy_store_enabled() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() != "postgres"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_yaml_or_json(text: str) -> dict[str, Any]:
    if not text:
        return {}
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text) or {}
    except Exception:
        pass
    try:
        return json.loads(text)
    except Exception:
        return {}


def load_latest_override(org_id: str) -> dict[str, Any]:
    """Return the latest semantic override for org_id (empty dict if none)."""
    if not _legacy_store_enabled():
        return {}
    safe_org = str(org_id or "").strip() or "default"
    try:
        conn = _connect()
        try:
            row = conn.execute(
                """
                SELECT override_yaml FROM tenant_semantic_overrides
                WHERE org_id = ?
                ORDER BY version DESC
                LIMIT 1
                """,
                (safe_org,),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return {}
    return _parse_yaml_or_json(row[0]) if row else {}


def save_semantic_override(
    org_id: str,
    template: str,
    override_yaml: str,
    *,
    updated_by: str = "",
) -> int:
    """Insert a new version row; prune to MAX_VERSIONS. Returns new version."""
    if not _legacy_store_enabled():
        raise RuntimeError("legacy semantic override store retired; use org_memory instead")
    safe_org = str(org_id or "").strip() or "default"
    safe_template = str(template or "").strip() or "heavy_industry"
    now = utcnow_iso()

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM tenant_semantic_overrides WHERE org_id = ?",
            (safe_org,),
        ).fetchone()
        next_version = (row[0] if row else 0) + 1

        conn.execute(
            """
            INSERT INTO tenant_semantic_overrides
                (org_id, template, version, override_yaml, updated_at, updated_by)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (safe_org, safe_template, next_version, override_yaml, now, updated_by),
        )
        # Prune: delete versions older than the last MAX_VERSIONS
        conn.execute(
            """
            DELETE FROM tenant_semantic_overrides
            WHERE org_id = ?
              AND version <= (
                  SELECT MAX(version) - ? FROM tenant_semantic_overrides WHERE org_id = ?
              )
            """,
            (safe_org, MAX_VERSIONS, safe_org),
        )
        conn.commit()
    finally:
        conn.close()

    # C4.3: bump orgs.semantic_version for cross-process cache key invalidation
    try:
        conn2 = sqlite3.connect(settings.DB_PATH)
        try:
            conn2.execute(
                "UPDATE orgs SET semantic_version = semantic_version + 1 WHERE org_id = ?",
                (safe_org,),
            )
            conn2.commit()
        finally:
            conn2.close()
    except Exception:
        pass

    # Invalidate in-process org cache (semantic_version is part of org row)
    try:
        from org_store import org_cache_invalidate
        org_cache_invalidate(safe_org)
    except Exception:
        pass

    # Invalidate in-process LRU caches (C4.3)
    try:
        from cache import bump_org_cache_version
        bump_org_cache_version(safe_org)
    except Exception:
        pass

    return next_version


def list_override_versions(org_id: str) -> list[dict[str, Any]]:
    """Return version history (newest first), excluding override_yaml blob."""
    if not _legacy_store_enabled():
        return []
    safe_org = str(org_id or "").strip() or "default"
    try:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT version, template, updated_at, updated_by
                FROM tenant_semantic_overrides
                WHERE org_id = ?
                ORDER BY version DESC
                """,
                (safe_org,),
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return []
    return [dict(r) for r in rows]


def get_override_at_version(org_id: str, version: int) -> dict[str, Any] | None:
    """Return the parsed override at a specific version (for rollback preview)."""
    if not _legacy_store_enabled():
        return None
    safe_org = str(org_id or "").strip() or "default"
    try:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT override_yaml FROM tenant_semantic_overrides WHERE org_id = ? AND version = ?",
                (safe_org, int(version)),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    return _parse_yaml_or_json(row[0]) if row else None
