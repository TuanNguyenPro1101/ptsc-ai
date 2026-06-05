"""Multi-tenant schema provisioning.

Each tenant gets its own Postgres schema named `org_{org_id}`. All FNA/data
tables live inside that schema so tenants are fully isolated at the SQL level.

Typical usage:
    provision_tenant("acme")     # creates schema org_acme + all tables
    drop_tenant("acme")          # drops schema org_acme CASCADE (use with care)

The schema is created idempotently — calling provision_tenant twice is safe.

Note: This module requires psycopg (Postgres). SQLite-only deployments do not
use it; the demo path (DATA_CONNECTOR=sqlite) ignores tenant isolation.
"""
from __future__ import annotations

import re
from pathlib import Path

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
_ORG_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,63}$")


def _schema_sql_path(industry: str) -> Path:
    """Return path to schema.sql for the given industry template slug."""
    path = _TEMPLATES_DIR / industry / "schema.sql"
    if not path.exists():
        raise ValueError(f"Unknown industry template '{industry}': {path} not found")
    return path


def _safe_org_id(org_id: str) -> str:
    """Validate and return org_id; raise ValueError if invalid."""
    if not _ORG_ID_RE.match(org_id):
        raise ValueError(
            f"org_id '{org_id}' is invalid. Must match [a-zA-Z0-9_-]{{1,63}}."
        )
    return org_id


def _schema_name(org_id: str) -> str:
    return f"org_{_safe_org_id(org_id)}"


def _quote_ident(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def provision_tenant(org_id: str, industry: str = "heavy_industry", database_url: str | None = None) -> None:
    """Create the Postgres schema and all tables for a new tenant.

    Creates schema `org_{org_id}` if it doesn't exist, then runs the
    schema DDL for the given industry template.

    In SQLite mode (DATA_CONNECTOR=sqlite) this is a no-op — the demo path
    uses a single shared DB file and does not support per-tenant schemas.

    Args:
        org_id: Tenant identifier (alphanumeric + underscores/hyphens, max 63 chars).
        industry: Industry template slug (e.g. "heavy_industry", "commerce_logistics").
        database_url: Postgres connection string. Defaults to settings.DATABASE_URL.
    """
    import logging
    from config import settings

    _safe_org_id(org_id)  # validate even in SQLite mode

    if str(getattr(settings, "DATA_CONNECTOR", "") or "").strip().lower() == "sqlite":
        logging.getLogger(__name__).warning(
            "provision_tenant('%s') skipped — SQLite mode does not support per-tenant schemas.",
            org_id,
        )
        return

    from postgres_pool import get_pool

    url = database_url or settings.DATABASE_URL
    if not url:
        raise RuntimeError("provision_tenant requires a Postgres DATABASE_URL")

    # "default" org uses public schema (matches acquire() which skips redirect for "default")
    if org_id == "default":
        schema = "public"
        quoted_schema = "public"
    else:
        schema = _schema_name(org_id)
        quoted_schema = _quote_ident(schema)
    pool = get_pool(url)

    # Load schema DDL — strip SQLite-specific constructs
    schema_ddl = _schema_sql_path(industry).read_text(encoding="utf-8")
    # PostgreSQL uses SERIAL/BIGSERIAL instead of AUTOINCREMENT
    schema_ddl = schema_ddl.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
    schema_ddl = schema_ddl.replace("REAL", "DOUBLE PRECISION")

    with pool.connection() as conn:
        if schema != "public":
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {quoted_schema}")
        conn.execute(f"SET search_path TO {quoted_schema}, public")
        # Run each statement individually (executescript is SQLite-only)
        for statement in _split_sql(schema_ddl):
            if statement.strip():
                conn.execute(statement)

        # Register in orgs table (idempotent)
        conn.execute(
            """
            INSERT INTO public.orgs (org_id, org_name, industry)
            VALUES (%s, %s, %s)
            ON CONFLICT (org_id) DO NOTHING
            """,
            (org_id, org_id, industry),
        )
        conn.commit()


def drop_tenant(org_id: str, database_url: str | None = None) -> None:
    """Drop the Postgres schema and all objects for a tenant.

    WARNING: This is destructive and irreversible. All tenant data is deleted.
    Intended for cleanup in tests and development only.

    Args:
        org_id: Tenant identifier.
        database_url: Postgres connection string. Defaults to settings.DATABASE_URL.
    """
    import logging
    from config import settings

    _safe_org_id(org_id)

    if str(getattr(settings, "DATA_CONNECTOR", "") or "").strip().lower() == "sqlite":
        logging.getLogger(__name__).warning(
            "drop_tenant('%s') skipped — SQLite mode does not support per-tenant schemas.",
            org_id,
        )
        return

    from postgres_pool import get_pool

    url = database_url or settings.DATABASE_URL
    if not url:
        raise RuntimeError("drop_tenant requires a Postgres DATABASE_URL")

    schema = _schema_name(org_id)
    quoted_schema = _quote_ident(schema)
    pool = get_pool(url)

    with pool.connection() as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
        conn.execute("DELETE FROM public.orgs WHERE org_id = %s", (org_id,))
        conn.commit()


def reset_tenant_schema(org_id: str, industry: str = "heavy_industry", database_url: str | None = None) -> None:
    """Drop and recreate only the tenant data schema, preserving public org rows.

    This supports template switching in "fresh" mode: uploaded tenant data is
    removed, while org profile, members, billing refs, and feedback remain in
    public tables.
    """
    import logging
    from config import settings

    _safe_org_id(org_id)

    if str(getattr(settings, "DATA_CONNECTOR", "") or "").strip().lower() == "sqlite":
        logging.getLogger(__name__).warning(
            "reset_tenant_schema('%s') skipped — SQLite mode does not support per-tenant schemas.",
            org_id,
        )
        return

    from postgres_pool import get_pool

    url = database_url or settings.DATABASE_URL
    if not url:
        raise RuntimeError("reset_tenant_schema requires a Postgres DATABASE_URL")

    schema = _schema_name(org_id)
    quoted_schema = _quote_ident(schema)
    pool = get_pool(url)
    with pool.connection() as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {quoted_schema} CASCADE")
        conn.commit()

    provision_tenant(org_id, industry=industry, database_url=url)


def tenant_exists(org_id: str, database_url: str | None = None) -> bool:
    """Return True if the tenant schema exists in Postgres.

    Always returns False in SQLite mode (no per-tenant schemas).
    """
    from config import settings

    _safe_org_id(org_id)

    if str(getattr(settings, "DATA_CONNECTOR", "") or "").strip().lower() == "sqlite":
        return False

    from postgres_pool import get_pool

    url = database_url or settings.DATABASE_URL
    if not url:
        return False

    schema = _schema_name(org_id)
    pool = get_pool(url)

    with pool.connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = %s",
            (schema,),
        ).fetchone()
        return row is not None


def apply_postgres_tenant_patches(database_url: str | None = None) -> None:
    """Apply per-tenant schema patches that cannot be expressed in static init scripts.

    Called once at startup (main.py) when DATA_CONNECTOR=postgres. Each patch is
    idempotent — safe to run on every deploy.

    Current patches:
      P001: fact_production_run.product_id DROP NOT NULL (all schemas, mech partial import).
      P002: add fact_sales_order.actual_ship_date + fact_production_run.defect_reason.
    """
    import logging
    from config import settings

    if str(getattr(settings, "DATA_CONNECTOR", "") or "").strip().lower() == "sqlite":
        return

    from postgres_pool import get_pool

    url = database_url or settings.DATABASE_URL
    if not url:
        return

    log = logging.getLogger(__name__)
    pool = get_pool(url)
    try:
        with pool.connection() as conn:
            # P001: fact_production_run.product_id nullable for mechanical partial import
            conn.execute("""
                DO $$
                DECLARE
                    r RECORD;
                BEGIN
                    FOR r IN
                        SELECT schema_name
                        FROM information_schema.schemata
                        WHERE schema_name = 'public' OR schema_name LIKE 'org_%'
                        ORDER BY schema_name
                    LOOP
                        IF EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_schema = r.schema_name
                              AND table_name   = 'fact_production_run'
                              AND column_name  = 'product_id'
                              AND is_nullable  = 'NO'
                        ) THEN
                            EXECUTE format(
                                'ALTER TABLE %I.fact_production_run ALTER COLUMN product_id DROP NOT NULL',
                                r.schema_name
                            );
                        END IF;
                    END LOOP;
                END;
                $$
            """)
            conn.execute("""
                DO $$
                DECLARE
                    r RECORD;
                BEGIN
                    FOR r IN
                        SELECT schema_name
                        FROM information_schema.schemata
                        WHERE schema_name = 'public' OR schema_name LIKE 'org_%'
                        ORDER BY schema_name
                    LOOP
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = r.schema_name
                              AND table_name   = 'fact_sales_order'
                        ) THEN
                            EXECUTE format(
                                'ALTER TABLE %I.fact_sales_order ADD COLUMN IF NOT EXISTS actual_ship_date DATE',
                                r.schema_name
                            );
                        END IF;

                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = r.schema_name
                              AND table_name   = 'fact_production_run'
                        ) THEN
                            EXECUTE format(
                                'ALTER TABLE %I.fact_production_run ADD COLUMN IF NOT EXISTS defect_reason TEXT',
                                r.schema_name
                            );
                        END IF;
                    END LOOP;
                END;
                $$
            """)
            conn.commit()
        log.info("apply_postgres_tenant_patches: completed")
    except Exception as exc:
        log.warning("apply_postgres_tenant_patches: non-fatal error — %s", exc)


def _split_sql(ddl: str) -> list[str]:
    """Split a DDL string into individual statements on semicolons."""
    no_block_comments = re.sub(r"/\*.*?\*/", "", ddl, flags=re.DOTALL)
    no_line_comments = re.sub(r"--[^\n]*", "", no_block_comments)
    return [s.strip() for s in no_line_comments.split(";") if s.strip()]
