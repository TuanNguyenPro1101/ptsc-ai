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


_COLUMN_CONSTRAINT_KEYWORDS = {
    "PRIMARY", "NOT", "NULL", "REFERENCES", "UNIQUE", "CHECK", "DEFAULT",
    "CONSTRAINT", "COLLATE", "GENERATED",
}


def _split_top_level_csv(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    quote = ""
    for ch in text:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in {"'", '"'}:
            quote = ch
            current.append(ch)
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            part = "".join(current).strip()
            if part:
                parts.append(part)
            current = []
            continue
        current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _postgres_column_type(definition_tail: str) -> str:
    tokens = definition_tail.strip().split()
    collected: list[str] = []
    for token in tokens:
        if token.upper() in _COLUMN_CONSTRAINT_KEYWORDS:
            break
        collected.append(token)
    raw = " ".join(collected).strip() or "TEXT"
    raw = re.sub(r"\bREAL\b", "DOUBLE PRECISION", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\bDATETIME\b", "TIMESTAMPTZ", raw, flags=re.IGNORECASE)
    return raw


def _template_columns(industry: str) -> dict[str, dict[str, str]]:
    ddl_path = _schema_sql_path(industry)
    ddl = ddl_path.read_text(encoding="utf-8")
    result: dict[str, dict[str, str]] = {}
    for statement in _split_sql(ddl):
        match = re.match(
            r"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*$",
            statement,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not match:
            continue
        table = match.group(1)
        body = match.group(2)
        columns: dict[str, str] = {}
        for item in _split_top_level_csv(body):
            stripped = item.strip()
            constraint_keyword = re.split(r"[\s(]", stripped, maxsplit=1)[0].upper()
            if constraint_keyword in {"PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT"}:
                continue
            first = stripped.split(None, 1)
            if len(first) < 2:
                continue
            name, tail = first
            columns[name.strip('"')] = _postgres_column_type(tail)
        result[table] = columns
    return result


def _converge_template_columns(conn, schema_name: str, industry: str) -> None:
    table_columns = _template_columns(industry)
    for table_name, columns in table_columns.items():
        exists = conn.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            LIMIT 1
            """,
            (schema_name, table_name),
        ).fetchone()
        if not exists:
            continue
        existing_cols = {
            str(r["column_name"])
            for r in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s
                """,
                (schema_name, table_name),
            ).fetchall()
        }
        for column_name, column_type in columns.items():
            if column_name in existing_cols:
                continue
            conn.execute(
                f"ALTER TABLE {_quote_ident(schema_name)}.{_quote_ident(table_name)} "
                f"ADD COLUMN {_quote_ident(column_name)} {column_type}"
            )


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
        statements = _split_sql(schema_ddl)
        table_statements = [
            statement
            for statement in statements
            if re.match(r"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+", statement, flags=re.IGNORECASE)
        ]
        other_statements = [statement for statement in statements if statement not in table_statements]
        for statement in table_statements:
            conn.execute(statement)
        # Existing tenant tables are not changed by CREATE TABLE IF NOT EXISTS.
        # Converge missing columns before indexes/constraints that may reference them.
        _converge_template_columns(conn, schema, industry)
        for statement in other_statements:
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
                                'ALTER TABLE %I.fact_sales_order ADD COLUMN IF NOT EXISTS actual_ship_date TEXT',
                                r.schema_name
                            );
                            -- Normalize a drifted actual_ship_date: this patch historically
                            -- added it as DATE, but schema.sql defines it TEXT (ISO 8601 string,
                            -- like promised_date/order_date). The type mismatch breaks OTD
                            -- comparisons on Postgres ("operator does not exist: date <= text")
                            -- whenever an uncast `actual_ship_date <= promised_date` is emitted.
                            -- Convert back to TEXT so both date columns share a type. Idempotent:
                            -- only fires while the column is still DATE.
                            IF EXISTS (
                                SELECT 1 FROM information_schema.columns
                                WHERE table_schema = r.schema_name
                                  AND table_name   = 'fact_sales_order'
                                  AND column_name  = 'actual_ship_date'
                                  AND data_type    = 'date'
                            ) THEN
                                EXECUTE format(
                                    'ALTER TABLE %I.fact_sales_order ALTER COLUMN actual_ship_date TYPE TEXT USING actual_ship_date::text',
                                    r.schema_name
                                );
                            END IF;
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
            org_rows = conn.execute(
                "SELECT org_id, COALESCE(NULLIF(industry, ''), 'heavy_industry') AS industry FROM public.orgs"
            ).fetchall()
            schema_industries: dict[str, str] = {}
            for row in org_rows:
                org_id = str(row["org_id"] or "").strip()
                industry = str(row["industry"] or "heavy_industry").strip() or "heavy_industry"
                schema_industries["public" if org_id == "default" else f"org_{org_id}"] = industry

            for schema_name, industry in sorted(schema_industries.items()):
                try:
                    _converge_template_columns(conn, schema_name, industry)
                except Exception:
                    continue
            conn.commit()
        log.info("apply_postgres_tenant_patches: completed")
    except Exception as exc:
        log.warning("apply_postgres_tenant_patches: non-fatal error — %s", exc)


def _split_sql(ddl: str) -> list[str]:
    """Split a DDL string into individual statements on semicolons."""
    no_block_comments = re.sub(r"/\*.*?\*/", "", ddl, flags=re.DOTALL)
    no_line_comments = re.sub(r"--[^\n]*", "", no_block_comments)
    return [s.strip() for s in no_line_comments.split(";") if s.strip()]
