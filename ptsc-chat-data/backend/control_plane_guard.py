"""Structural + runtime guard against control-plane tables in tenant schemas.

Background (ADR-019): control-plane tables live ONLY in ``public``, tenant-scoped
by a ``tenant_id``/``org_id`` column. A pooled connection carrying
``search_path = org_<tenant>, public`` plus an *unqualified* ``CREATE TABLE`` used
to create a same-named "shadow" inside the tenant schema, silently splitting data
between ``public`` and ``org_<tenant>`` (the #5 / #11–16 bug class).

The store-level fix (``acquire_public`` + ``public.``-qualified SQL) closes the
code path. This module is the defense-in-depth around it, both driven by the
single ``control_plane_tables.CONTROL_PLANE_TABLES`` registry:

- ``install_control_plane_shadow_guard()`` — a Postgres **DDL event trigger** that
  makes creating a control-plane table inside any ``org_*`` schema *structurally
  impossible* (it raises, rolling back the CREATE), for ANY code path, forever.
  Tenant business tables (``dim_*`` / ``fact_*``) are unaffected.
- ``warn_control_plane_shadows()`` — fail-loud runtime detector: logs + Sentry if a
  control-plane shadow is ever found in a tenant schema (e.g. one created before
  the trigger was installed). Never silent.

Both run at startup (next to ``rls_guard.enforce_public_rls``). Idempotent ·
fail-open (never block startup) · no-op on SQLite.
"""

from __future__ import annotations

import logging

from config import settings
from control_plane_tables import CONTROL_PLANE_TABLES

logger = logging.getLogger(__name__)

_EVENT_TRIGGER_NAME = "orca_block_control_plane_shadow_trg"
_EVENT_TRIGGER_FN = "public.orca_block_control_plane_shadow"


def _postgres_enabled() -> bool:
    return bool(_control_plane_database_urls())


def _control_plane_database_urls() -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for raw in (
        settings.DATABASE_URL,
        settings.LEARNING_DATABASE_URL,
    ):
        url = str(raw or "").strip()
        if not url.startswith("postgres"):
            continue
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


def _cp_array_literal() -> str:
    # Names come from our own constant (no injection surface); quote defensively.
    return "ARRAY[" + ", ".join("'" + t.replace("'", "''") + "'" for t in CONTROL_PLANE_TABLES) + "]::text[]"


def _trigger_function_sql() -> str:
    return f"""
CREATE OR REPLACE FUNCTION {_EVENT_TRIGGER_FN}()
RETURNS event_trigger
LANGUAGE plpgsql
AS $fn$
DECLARE
  obj record;
  cp_tables text[] := {_cp_array_literal()};
BEGIN
  FOR obj IN SELECT * FROM pg_event_trigger_ddl_commands() LOOP
    -- Block only a control-plane table NAME created inside an org_<tenant> schema.
    -- public.* CREATEs and tenant business tables (dim_*/fact_*) are untouched.
    IF obj.command_tag = 'CREATE TABLE'
       AND obj.schema_name LIKE 'org\\_%' ESCAPE '\\'
       AND substring(obj.object_identity from '[^.]+$') = ANY(cp_tables)
    THEN
      RAISE EXCEPTION
        'ORCA ADR-019: control-plane table % must not be created in tenant schema % (use public + acquire_public)',
        obj.object_identity, obj.schema_name;
    END IF;
  END LOOP;
END;
$fn$;
"""


def _install_trigger_sql() -> str:
    return f"""
DROP EVENT TRIGGER IF EXISTS {_EVENT_TRIGGER_NAME};
CREATE EVENT TRIGGER {_EVENT_TRIGGER_NAME}
  ON ddl_command_end
  WHEN TAG IN ('CREATE TABLE')
  EXECUTE FUNCTION {_EVENT_TRIGGER_FN}();
"""


def detect_control_plane_shadows(conn) -> list[tuple[str, str]]:
    """Return (schema, table) pairs where a control-plane table exists inside a
    tenant ``org_*`` schema. Read-only. Caller provides a connection."""
    rows = conn.execute(
        r"""
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_schema LIKE 'org\_%%' ESCAPE '\'
          AND table_name = ANY(%s)
        ORDER BY table_schema, table_name
        """,
        (list(CONTROL_PLANE_TABLES),),
    ).fetchall()
    return [(str(r["table_schema"]), str(r["table_name"])) for r in rows]


def install_control_plane_shadow_guard() -> None:
    """Install the DDL event trigger that blocks control-plane shadows. Idempotent,
    fail-open. Registry-driven so the trigger's table list never drifts."""
    if not getattr(settings, "ENABLE_CONTROL_PLANE_SHADOW_GUARD", True):
        return
    if not _postgres_enabled():
        return
    from postgres_pool import acquire

    installed = 0
    for database_url in _control_plane_database_urls():
        try:
            with acquire(database_url, org_id="default") as conn:
                conn.execute(_trigger_function_sql())
                conn.execute(_install_trigger_sql())
            installed += 1
        except Exception:
            logger.warning("control_plane_guard: trigger install failed (fail-open)", exc_info=True)
    if installed:
        logger.info(
            "control_plane_guard: shadow-blocking event trigger installed on %d database(s) (%d tables)",
            installed,
            len(CONTROL_PLANE_TABLES),
        )


def warn_control_plane_shadows() -> None:
    """Fail-loud (log + Sentry) if any control-plane shadow exists in a tenant
    schema. Observability only — never blocks startup."""
    if not _postgres_enabled():
        return
    from postgres_pool import acquire

    all_shadows: list[tuple[str, str]] = []
    for database_url in _control_plane_database_urls():
        try:
            with acquire(database_url, org_id="default") as conn:
                conn.execute("SET search_path TO public")
                all_shadows.extend(detect_control_plane_shadows(conn))
        except Exception:
            logger.warning("control_plane_guard: shadow detection failed (fail-open)", exc_info=True)
    if not all_shadows:
        return
    labels = ",".join(f"{schema}.{table}" for schema, table in all_shadows)
    logger.warning("control_plane_shadow: %d shadow table(s) in tenant schemas: %s", len(all_shadows), labels)
    try:
        import sentry_sdk

        sentry_sdk.capture_event(
            {
                "level": "error",
                "message": f"control_plane_shadow count={len(all_shadows)} tables={labels}",
                "tags": {"alert_class": "control_plane_shadow"},
            }
        )
    except Exception:
        pass
