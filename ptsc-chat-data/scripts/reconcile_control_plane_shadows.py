"""Report or reconcile tenant-schema shadow copies of control-plane tables.

Dry-run is the default: inspect every ``org_*`` schema and compare shadow rows
against the canonical ``public`` control-plane tables. ``--apply`` copies rows
that are present only in the shadow (by primary key), keeps ``public`` on PK
conflict, resets owned sequences when needed, and renames the tenant shadow to
``<table>_shadow_bak`` instead of dropping it.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


TABLES_IN_ORDER = (
    "artifacts",
    "artifact_content",
    "artifact_evidence",
    "artifact_lineage",
    "documents",
    "document_chunks",
    "audit_log",
    "feedback",
    "pilot_user_policy",
    "demo_ip_usage",
    "briefing_schedule",
    "briefing_run",
    "briefing_delivery",
    "org_memory",
    "org_memory_seed_state",
    "user_memory",
    "import_mapping_plans",
    "org_feature_settings",
    "chat_sessions",
)

SCOPE_COLUMNS = {
    "artifacts": "tenant_id",
    "documents": "tenant_id",
    "document_chunks": "tenant_id",
    "audit_log": "tenant_id",
    "feedback": "tenant_id",
    "org_memory": "tenant_id",
    "org_memory_seed_state": "tenant_id",
    "briefing_schedule": "org_id",
    "briefing_run": "org_id",
    "user_memory": "org_id",
    "import_mapping_plans": "org_id",
    "org_feature_settings": "org_id",
    "chat_sessions": "org_id",
}


@dataclass(frozen=True)
class TableStats:
    schema_name: str
    table_name: str
    shadow_exists: bool
    backup_exists: bool
    primary_key: tuple[str, ...]
    scope_column: str | None
    shadow_total: int
    public_total: int
    grouped_counts: list[dict[str, Any]]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", "").strip(),
        help="Postgres URL. Defaults to DATABASE_URL.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Copy missing shadow rows into public and rename the tenant shadow to *_shadow_bak.",
    )
    return parser.parse_args()


def _connect(database_url: str):
    if not database_url.startswith("postgres"):
        raise SystemExit("DATABASE_URL/--database-url must be a Postgres URL.")
    return psycopg.connect(database_url, row_factory=dict_row)


def _list_tenant_schemas(conn) -> list[str]:
    rows = conn.execute(
        r"""
        SELECT nspname
        FROM pg_namespace
        WHERE nspname LIKE 'org\_%' ESCAPE '\'
        ORDER BY nspname
        """
    ).fetchall()
    return [str(row["nspname"]) for row in rows]


def _table_exists(conn, schema_name: str, table_name: str) -> bool:
    row = conn.execute(
        "SELECT to_regclass(%s) AS regclass",
        (f'{schema_name}.{table_name}',),
    ).fetchone()
    return bool(row and row["regclass"])


def _quoted_table(schema_name: str, table_name: str):
    return sql.SQL("{}.{}").format(sql.Identifier(schema_name), sql.Identifier(table_name))


def _columns(conn, schema_name: str, table_name: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
        """,
        (schema_name, table_name),
    ).fetchall()
    return [str(row["column_name"]) for row in rows]


def _primary_key(conn, schema_name: str, table_name: str) -> tuple[str, ...]:
    rows = conn.execute(
        """
        SELECT a.attname AS column_name
        FROM pg_index i
        JOIN pg_class c ON c.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY(i.indkey)
        WHERE i.indisprimary
          AND n.nspname = %s
          AND c.relname = %s
        ORDER BY array_position(i.indkey, a.attnum)
        """,
        (schema_name, table_name),
    ).fetchall()
    return tuple(str(row["column_name"]) for row in rows)


def _count_rows(conn, schema_name: str, table_name: str) -> int:
    row = conn.execute(
        sql.SQL("SELECT COUNT(*) AS total FROM {}").format(_quoted_table(schema_name, table_name))
    ).fetchone()
    return int(row["total"] or 0)


def _grouped_counts(conn, schema_name: str, table_name: str, scope_column: str | None) -> list[dict[str, Any]]:
    if not scope_column or scope_column not in _columns(conn, schema_name, table_name):
        return []
    rows = conn.execute(
        sql.SQL(
            """
            SELECT {scope} AS scope_value, COUNT(*) AS total
            FROM {table}
            GROUP BY {scope}
            ORDER BY {scope}
            """
        ).format(
            scope=sql.Identifier(scope_column),
            table=_quoted_table(schema_name, table_name),
        )
    ).fetchall()
    return [{"scope_value": row["scope_value"], "total": int(row["total"] or 0)} for row in rows]


def _collect_table_stats(conn, schema_name: str, table_name: str) -> TableStats:
    shadow_exists = _table_exists(conn, schema_name, table_name)
    backup_exists = _table_exists(conn, schema_name, f"{table_name}_shadow_bak")
    scope_column = SCOPE_COLUMNS.get(table_name)
    primary_key = _primary_key(conn, "public", table_name) if _table_exists(conn, "public", table_name) else ()
    shadow_total = _count_rows(conn, schema_name, table_name) if shadow_exists else 0
    public_total = _count_rows(conn, "public", table_name) if _table_exists(conn, "public", table_name) else 0

    grouped_counts: list[dict[str, Any]] = []
    if scope_column:
        public_groups = {
            str(item["scope_value"]): int(item["total"])
            for item in _grouped_counts(conn, "public", table_name, scope_column)
        }
        shadow_groups = {
            str(item["scope_value"]): int(item["total"])
            for item in _grouped_counts(conn, schema_name, table_name, scope_column)
        }
        keys = sorted(set(public_groups) | set(shadow_groups))
        grouped_counts = [
            {
                "scope_value": key,
                "shadow_total": shadow_groups.get(key, 0),
                "public_total": public_groups.get(key, 0),
            }
            for key in keys
        ]

    return TableStats(
        schema_name=schema_name,
        table_name=table_name,
        shadow_exists=shadow_exists,
        backup_exists=backup_exists,
        primary_key=primary_key,
        scope_column=scope_column,
        shadow_total=shadow_total,
        public_total=public_total,
        grouped_counts=grouped_counts,
    )


def _copy_missing_rows(conn, schema_name: str, table_name: str) -> int:
    columns = _columns(conn, "public", table_name)
    pk = _primary_key(conn, "public", table_name)
    if not columns or not pk:
        print(f"[SKIP] {schema_name}.{table_name}: missing public columns or PK metadata")
        return 0

    select_columns = sql.SQL(", ").join(sql.Identifier(column) for column in columns)
    predicates = sql.SQL(" AND ").join(
        sql.SQL("p.{col} IS NOT DISTINCT FROM s.{col}").format(col=sql.Identifier(column))
        for column in pk
    )
    statement = sql.SQL(
        """
        INSERT INTO {public_table} ({columns})
        SELECT {columns}
        FROM {shadow_table} AS s
        WHERE NOT EXISTS (
            SELECT 1
            FROM {public_table} AS p
            WHERE {predicates}
        )
        """
    ).format(
        public_table=_quoted_table("public", table_name),
        shadow_table=_quoted_table(schema_name, table_name),
        columns=select_columns,
        predicates=predicates,
    )
    cursor = conn.execute(statement)
    return int(cursor.rowcount or 0)


def _reset_owned_sequence(conn, table_name: str, primary_key: tuple[str, ...]) -> None:
    if len(primary_key) != 1:
        return
    column = primary_key[0]
    row = conn.execute(
        "SELECT pg_get_serial_sequence(%s, %s) AS seq_name",
        (f"public.{table_name}", column),
    ).fetchone()
    seq_name = str(row["seq_name"] or "").strip() if row else ""
    if not seq_name:
        return
    conn.execute(
        """
        SELECT setval(
            %s,
            COALESCE((SELECT MAX({column}) FROM {table}), 1),
            COALESCE((SELECT MAX({column}) FROM {table}), 0) > 0
        )
        """.format(column=column, table=f"public.{table_name}"),
        (seq_name,),
    )


def _rename_shadow_to_backup(conn, schema_name: str, table_name: str) -> None:
    backup_name = f"{table_name}_shadow_bak"
    if _table_exists(conn, schema_name, backup_name):
        print(f"[WARN] {schema_name}.{table_name}: backup {backup_name} already exists; leaving shadow in place")
        return
    conn.execute(
        sql.SQL("ALTER TABLE {} RENAME TO {}").format(
            _quoted_table(schema_name, table_name),
            sql.Identifier(backup_name),
        )
    )


def _print_stats(stats: TableStats) -> None:
    status = "shadow=yes" if stats.shadow_exists else "shadow=no"
    backup = "backup=yes" if stats.backup_exists else "backup=no"
    pk_text = ",".join(stats.primary_key) if stats.primary_key else "-"
    scope_text = stats.scope_column or "-"
    print(
        f"[REPORT] schema={stats.schema_name} table={stats.table_name} "
        f"{status} {backup} pk={pk_text} scope={scope_text} "
        f"shadow_total={stats.shadow_total} public_total={stats.public_total}"
    )
    for group in stats.grouped_counts:
        print(
            "         "
            f"scope={group['scope_value']} shadow={group['shadow_total']} public={group['public_total']}"
        )


def _run_report(conn) -> None:
    for schema_name in _list_tenant_schemas(conn):
        for table_name in TABLES_IN_ORDER:
            stats = _collect_table_stats(conn, schema_name, table_name)
            if stats.shadow_exists or stats.backup_exists:
                _print_stats(stats)


def _run_apply(conn) -> None:
    for schema_name in _list_tenant_schemas(conn):
        with conn.transaction():
            print(f"[APPLY] schema={schema_name}")
            for table_name in TABLES_IN_ORDER:
                if not _table_exists(conn, schema_name, table_name):
                    continue
                if not _table_exists(conn, "public", table_name):
                    print(f"[SKIP] {schema_name}.{table_name}: public.{table_name} missing")
                    continue
                copied = _copy_missing_rows(conn, schema_name, table_name)
                _reset_owned_sequence(conn, table_name, _primary_key(conn, "public", table_name))
                print(f"        copied {copied} missing row(s) from {schema_name}.{table_name} -> public.{table_name}")
                _rename_shadow_to_backup(conn, schema_name, table_name)
                print(f"        renamed {schema_name}.{table_name} -> {table_name}_shadow_bak")


def main() -> None:
    args = _parse_args()
    with _connect(args.database_url) as conn:
        conn.execute("SET search_path TO public")
        if args.apply:
            _run_apply(conn)
        else:
            _run_report(conn)


if __name__ == "__main__":
    main()
