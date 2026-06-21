from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from append_import import SourceFileProfile, _counts_template, _initial_preview_payload, _row_to_dict, _table_summary, _workspace_connection
from data_batch_store import create_data_batch, mark_data_batch_committed, update_batch_status
from data_uploader import _date, _number, _text
from data_version import record_version_event


@dataclass(frozen=True)
class DimsUpsertResult:
    db_path: str
    source_path: str
    batch_id: str
    tables: dict[str, int]
    warnings: list[str]
    template: str
    dropped_rows: list[dict[str, Any]]
    dropped_total: int
    row_counts: dict[str, dict[str, int]]
    skipped_tables: list[dict[str, Any]]


_DIMS_UPSERT_INSERT_ORDER = (
    "dim_machine",
    "dim_product",
    "dim_customer",
    "dim_bom",
)

_DIMS_UPSERT_KEYS = {
    "dim_machine": ("machine_code",),
    "dim_product": ("sku",),
    "dim_customer": ("customer_code",),
    "dim_bom": ("sku", "component_sku"),
}

_DIMS_UPSERT_COMPARE_COLUMNS = {
    "dim_machine": (
        "machine_name",
        "machine_type",
        "production_line",
        "capacity_per_hour",
        "maintenance_cycle_days",
        "commissioned_date",
    ),
    "dim_product": (
        "product_name",
        "category",
        "unit_cost",
        "unit_price",
        "unit_of_measure",
        "standard_cycle_min",
    ),
    "dim_customer": (
        "customer_name",
        "industry",
        "channel",
        "region",
        "credit_limit",
    ),
    "dim_bom": (
        "qty_per_unit",
        "unit_cost",
    ),
}

_DIMS_UPSERT_FACTS_REJECTED_REASON = "dims_upsert_facts_rejected"


def _initial_dims_upsert_payload(*, file_name: str, file_size_bytes: int, template: str, plan: str) -> dict[str, Any]:
    payload = _initial_preview_payload(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        template=template,
        plan=plan,
    )
    payload.pop("append_preview", None)
    payload["dims_upsert_preview"] = {
        "mode": "dims_upsert",
        "row_counts": {},
        "unresolved_keys": [],
        "can_commit": False,
    }
    return payload


def _placeholders(count: int, *, is_postgres: bool) -> str:
    token = "%s" if is_postgres else "?"
    return ", ".join(token for _ in range(max(count, 0)))


def _table_exists(conn: Any, table_name: str, *, is_postgres: bool) -> bool:
    if is_postgres:
        row = conn.execute("SELECT to_regclass(%s) AS table_name", (table_name,)).fetchone()
        return bool((_row_to_dict(row)).get("table_name"))
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return bool(row)


def _load_existing_rows(
    conn: Any,
    *,
    table_name: str,
    key_columns: tuple[str, ...],
    compare_columns: tuple[str, ...],
    is_postgres: bool,
) -> dict[tuple[Any, ...], dict[str, Any]]:
    if not _table_exists(conn, table_name, is_postgres=is_postgres):
        return {}
    select_columns = list(dict.fromkeys([*key_columns, *compare_columns]))
    rows = conn.execute(f"SELECT {', '.join(select_columns)} FROM {table_name}").fetchall()
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        payload = _row_to_dict(row)
        key = tuple(payload.get(column) for column in key_columns)
        if not any(item not in {None, ""} for item in key):
            continue
        out[key] = {column: payload.get(column) for column in compare_columns}
    return out


def _load_existing_product_skus(conn: Any, *, is_postgres: bool) -> set[str]:
    if not _table_exists(conn, "dim_product", is_postgres=is_postgres):
        return set()
    rows = conn.execute("SELECT sku FROM dim_product").fetchall()
    return {str(_row_to_dict(row).get("sku") or "").strip() for row in rows if str(_row_to_dict(row).get("sku") or "").strip()}


def _rows_equal(left: dict[str, Any], right: dict[str, Any], columns: tuple[str, ...]) -> bool:
    return all(left.get(column) == right.get(column) for column in columns)


def _normalize_dim_row(
    *,
    table_name: str,
    row: dict[str, Any],
    known_product_skus: set[str],
) -> tuple[dict[str, Any] | None, str | None]:
    if table_name == "dim_machine":
        machine_code = _text(row, "machine_code")
        if not machine_code:
            return None, "machine_code=<missing>"
        return {
            "machine_code": machine_code,
            "machine_name": _text(row, "machine_name"),
            "machine_type": _text(row, "machine_type") or None,
            "production_line": _text(row, "production_line"),
            "capacity_per_hour": _number(row, "capacity_per_hour", 0.0),
            "maintenance_cycle_days": int(_number(row, "maintenance_cycle_days", 0.0)) or None,
            "commissioned_date": _date(row, "commissioned_date", "") or None,
        }, None
    if table_name == "dim_product":
        sku = _text(row, "sku")[:14]
        if not sku:
            return None, "sku=<missing>"
        return {
            "sku": sku,
            "product_name": _text(row, "product_name"),
            "category": _text(row, "category"),
            "unit_cost": _number(row, "unit_cost", 0.0),
            "unit_price": _number(row, "unit_price", 0.0),
            "unit_of_measure": _text(row, "unit_of_measure", "piece"),
            "standard_cycle_min": _number(row, "standard_cycle_min", 0.0) or None,
        }, None
    if table_name == "dim_customer":
        customer_code = _text(row, "customer_code")
        if not customer_code:
            return None, "customer_code=<missing>"
        return {
            "customer_code": customer_code,
            "customer_name": _text(row, "customer_name"),
            "industry": _text(row, "industry") or None,
            "channel": _text(row, "channel") or None,
            "region": _text(row, "region") or None,
            "credit_limit": _number(row, "credit_limit", 0.0) or None,
        }, None
    if table_name == "dim_bom":
        sku = _text(row, "sku")[:14]
        component_sku = _text(row, "component_sku")[:14]
        if not sku or not component_sku:
            return None, f"bom_key={sku or '<missing>'}/{component_sku or '<missing>'}"
        if sku not in known_product_skus:
            return None, f"sku={sku}"
        if component_sku not in known_product_skus:
            return None, f"component_sku={component_sku}"
        return {
            "sku": sku,
            "component_sku": component_sku,
            "qty_per_unit": _number(row, "qty_per_unit", 1.0),
            "unit_cost": _number(row, "unit_cost", 0.0),
        }, None
    return None, "unsupported_table"


def _upsert_rows_for_table(
    conn: Any,
    table_name: str,
    rows: list[dict[str, Any]],
    *,
    is_postgres: bool,
) -> int:
    if not rows:
        return 0
    columns = list(rows[0].keys())
    key_columns = list(_DIMS_UPSERT_KEYS[table_name])
    update_columns = [column for column in columns if column not in key_columns]
    placeholders = _placeholders(len(columns), is_postgres=is_postgres)
    assignments = ", ".join(f"{column} = EXCLUDED.{column}" for column in update_columns)
    sql = (
        f"INSERT INTO {table_name} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT ({', '.join(key_columns)}) DO UPDATE SET {assignments}"
    )
    for row in rows:
        conn.execute(sql, tuple(row.get(column) for column in columns))
    return len(rows)


def _evaluate_dims_upsert(
    *,
    conn: Any,
    is_postgres: bool,
    template: str,
    tables: dict[str, list[dict[str, Any]]],
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
) -> dict[str, Any]:
    if template != "mechanical_manufacturing":
        raise ValueError("dims_upsert hiện chỉ hỗ trợ mechanical_manufacturing.")

    upsert_skipped = list(skipped_tables)
    eligible_tables = [table_name for table_name in _DIMS_UPSERT_INSERT_ORDER if table_name in committable_tables]
    for table_name in sorted(committable_tables - set(_DIMS_UPSERT_INSERT_ORDER)):
        upsert_skipped.append({"table": table_name, "reason": _DIMS_UPSERT_FACTS_REJECTED_REASON, "missing_columns": []})

    known_product_skus = _load_existing_product_skus(conn, is_postgres=is_postgres)
    normalized_rows: dict[str, list[dict[str, Any]]] = {}
    row_counts: dict[str, dict[str, int]] = {}
    unresolved_keys: list[dict[str, Any]] = []

    for table_name in eligible_tables:
        counts = _counts_template()
        row_counts[table_name] = counts
        key_columns = _DIMS_UPSERT_KEYS[table_name]
        compare_columns = _DIMS_UPSERT_COMPARE_COLUMNS[table_name]
        existing_rows = _load_existing_rows(
            conn,
            table_name=table_name,
            key_columns=key_columns,
            compare_columns=compare_columns,
            is_postgres=is_postgres,
        )
        seen_keys: set[tuple[Any, ...]] = set()
        accepted: list[dict[str, Any]] = []
        for row in tables.get(table_name, []):
            normalized, reject_sample = _normalize_dim_row(
                table_name=table_name,
                row=row,
                known_product_skus=known_product_skus,
            )
            if normalized is None:
                counts["reject"] += 1
                unresolved_keys.append({"table": table_name, "sample": reject_sample or "unknown"})
                continue
            key = tuple(normalized.get(column) for column in key_columns)
            if key in seen_keys:
                counts["dup"] += 1
                continue
            seen_keys.add(key)
            existing = existing_rows.get(key)
            if existing is None:
                counts["insert"] += 1
            elif _rows_equal(existing, normalized, compare_columns):
                counts["unchanged"] += 1
            else:
                counts["update"] += 1
            accepted.append(normalized)
            if table_name == "dim_product":
                known_product_skus.add(str(normalized.get("sku") or "").strip())
        normalized_rows[table_name] = accepted

    totals = _counts_template()
    for counts in row_counts.values():
        for key, value in counts.items():
            totals[key] += int(value or 0)
    return {
        "eligible_tables": eligible_tables,
        "normalized_rows": normalized_rows,
        "row_counts": row_counts,
        "unresolved_keys": unresolved_keys[:10],
        "skipped_tables": upsert_skipped,
        "totals": totals,
    }


def build_dims_upsert_preview(
    *,
    tables: dict[str, list[dict[str, Any]]],
    template: str,
    org_id: str,
    plan: str,
    file_name: str,
    file_size_bytes: int,
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
    sqlite_db_path: str | Path | None,
    database_url: str = "",
) -> dict[str, Any]:
    payload = _initial_dims_upsert_payload(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        template=template,
        plan=plan,
    )

    if template != "mechanical_manufacturing":
        payload["supported"] = False
        payload["errors"].append(
            {
                "sheet": "dims_upsert",
                "row": None,
                "column": None,
                "code": "dims_upsert_template_unsupported",
                "severity": "block",
                "message_vi": "dims_upsert hiện chỉ mở cho template mechanical_manufacturing.",
                "fix_vi": "Dùng replace mode cho template này hoặc chuyển workspace sang mechanical_manufacturing.",
            }
        )
        payload["notes"].append("dims_upsert hiện chỉ hỗ trợ mechanical_manufacturing.")
        return payload

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            evaluated = _evaluate_dims_upsert(
                conn=conn,
                is_postgres=is_postgres,
                template=template,
                tables=tables,
                committable_tables=committable_tables,
                skipped_tables=skipped_tables,
            )
    except Exception as exc:
        payload["supported"] = False
        payload["errors"].append(
            {
                "sheet": "dims_upsert",
                "row": None,
                "column": None,
                "code": "dims_upsert_workspace_unavailable",
                "severity": "block",
                "message_vi": f"Không mở được workspace dataset hiện có để dims_upsert: {exc}",
                "fix_vi": "Đảm bảo workspace đã có dataset active trước khi dùng dims_upsert mode.",
            }
        )
        return payload

    payload["table_summaries"] = [
        _table_summary(table_name, len(tables.get(table_name, [])), tables.get(table_name, []))
        for table_name in evaluated["eligible_tables"]
    ]
    payload["predicted_dropped_rows"] = {
        table_name: counts["reject"]
        for table_name, counts in evaluated["row_counts"].items()
        if counts["reject"] > 0
    }
    payload["dims_upsert_preview"]["row_counts"] = evaluated["row_counts"]
    payload["dims_upsert_preview"]["unresolved_keys"] = evaluated["unresolved_keys"]
    payload["dims_upsert_preview"]["can_commit"] = bool(evaluated["totals"]["insert"] + evaluated["totals"]["update"])
    payload["dims_upsert_skipped_tables"] = evaluated["skipped_tables"]
    totals = evaluated["totals"]
    payload["notes"].append(
        f"Dims-upsert preview: {totals['insert']} insert, {totals['update']} update, {totals['unchanged']} unchanged, {totals['dup']} dup, {totals['reject']} reject."
    )
    if evaluated["unresolved_keys"]:
        samples = ", ".join(f"{item['table']}[{item['sample']}]" for item in evaluated["unresolved_keys"][:3])
        payload["notes"].append(f"Rows bị reject do key/FK chưa resolve: {samples}.")
    return payload


def commit_dims_upsert(
    *,
    source_files: list[SourceFileProfile],
    tables: dict[str, list[dict[str, Any]]],
    template: str,
    org_id: str,
    sqlite_db_path: str | Path | None,
    database_url: str = "",
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
) -> DimsUpsertResult:
    if template != "mechanical_manufacturing":
        raise ValueError("dims_upsert hiện chỉ hỗ trợ mechanical_manufacturing.")

    batch = create_data_batch(
        org_id=org_id,
        template=template,
        mode="dims_upsert",
        target_tables=sorted(table_name for table_name in committable_tables if table_name in _DIMS_UPSERT_INSERT_ORDER),
        row_counts={},
        status="staged",
    )
    batch_id = str(batch["batch_id"])

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            try:
                if is_postgres:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(org_id),))
                else:
                    conn.execute("PRAGMA foreign_keys = ON")

                evaluated = _evaluate_dims_upsert(
                    conn=conn,
                    is_postgres=is_postgres,
                    template=template,
                    tables=tables,
                    committable_tables=committable_tables,
                    skipped_tables=skipped_tables,
                )
                if not (evaluated["totals"]["insert"] + evaluated["totals"]["update"]):
                    raise ValueError("Dims-upsert không có thay đổi insert/update để commit.")

                loaded: dict[str, int] = {}
                for table_name in _DIMS_UPSERT_INSERT_ORDER:
                    changed = _upsert_rows_for_table(
                        conn,
                        table_name,
                        evaluated["normalized_rows"].get(table_name, []),
                        is_postgres=is_postgres,
                    )
                    if changed:
                        loaded[table_name] = changed
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
    except Exception:
        update_batch_status(batch_id, org_id=org_id, status="rolled_back")
        raise

    row_counts_payload = {
        "tables": evaluated["row_counts"],
        "totals": evaluated["totals"],
    }
    mark_data_batch_committed(batch_id, org_id=org_id, row_counts=row_counts_payload)
    record_version_event(org_id, "commit", batch_id)
    return DimsUpsertResult(
        db_path=str(sqlite_db_path or f"postgresql://tenant-schema/org_{org_id}"),
        source_path=";".join(item.path or item.file_name for item in source_files),
        batch_id=batch_id,
        tables=loaded,
        warnings=[],
        template=template,
        dropped_rows=[],
        dropped_total=int(evaluated["totals"]["reject"] or 0),
        row_counts=evaluated["row_counts"],
        skipped_tables=evaluated["skipped_tables"],
    )
