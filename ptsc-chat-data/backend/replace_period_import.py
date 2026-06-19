from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from append_import import (
    SourceFileProfile,
    _APPEND_COMPARE_COLUMNS,
    _counts_template,
    _initial_preview_payload,
    _load_workspace_lookup_maps,
    _resolve_mechanical_row,
    _row_to_dict,
    _table_exists,
    _table_summary,
    _workspace_connection,
    build_append_file_hash,
)
from business_keys import append_fact_key_registry
from data_batch_store import (
    create_data_batch,
    get_data_batch,
    get_latest_committed_batch,
    mark_data_batch_committed,
    read_batch_snapshots,
    update_batch_status,
    write_batch_snapshot,
)
from data_version import record_version_event


@dataclass(frozen=True)
class ReplacePeriodImportResult:
    db_path: str
    source_path: str
    batch_id: str
    tables: dict[str, int]
    warnings: list[str]
    template: str
    dropped_rows: list[dict[str, Any]]
    dropped_total: int
    row_counts: dict[str, dict[str, int]]
    delete_counts: dict[str, int]
    skipped_tables: list[dict[str, Any]]
    period_scope: dict[str, Any]


@dataclass(frozen=True)
class RollbackBatchResult:
    db_path: str
    batch_id: str
    rolled_back_batch_id: str
    restored_tables: dict[str, int]
    template: str
    notes: list[str]


class RollbackBlockedError(ValueError):
    def __init__(self, status_code: int, detail: dict[str, Any]) -> None:
        super().__init__(json.dumps(detail, ensure_ascii=False))
        self.status_code = int(status_code)
        self.detail = detail


_MECHANICAL_REPLACE_PERIOD_INSERT_ORDER = (
    "fact_production_run",
    "fact_downtime",
    "fact_inventory_on_hand",
    "fact_sales_order",
    "fact_invoice",
    "fact_ar_aging",
)

_MECHANICAL_REPLACE_PERIOD_DELETE_ORDER = (
    "fact_ar_aging",
    "fact_invoice",
    "fact_sales_order",
    "fact_inventory_on_hand",
    "fact_downtime",
    "fact_production_run",
)

_PARTITION_COLUMN_BY_TABLE = {
    "fact_production_run": "run_date",
    "fact_downtime": "incident_date",
    "fact_inventory_on_hand": "snapshot_date",
    "fact_sales_order": "order_date",
    "fact_invoice": "invoice_date",
    "fact_ar_aging": "snapshot_date",
}

_REPLACE_PERIOD_FACTS_ONLY_REASON = "replace_period_facts_only"


def _initial_replace_period_payload(*, file_name: str, file_size_bytes: int, template: str, plan: str) -> dict[str, Any]:
    payload = _initial_preview_payload(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        template=template,
        plan=plan,
    )
    payload.pop("append_preview", None)
    payload["replace_period_preview"] = {
        "mode": "replace_period",
        "file_hash": "",
        "row_counts": {},
        "delete_counts": {},
        "period_scope": {},
        "unresolved_keys": [],
        "fk_conflicts": [],
        "can_commit": False,
    }
    return payload


def _placeholders(count: int, *, is_postgres: bool) -> str:
    token = "%s" if is_postgres else "?"
    return ", ".join(token for _ in range(max(count, 0)))


def _build_scope(period_column: str, values: set[str]) -> dict[str, Any]:
    return {
        "partition_column": period_column,
        "values": sorted(value for value in values if str(value or "").strip()),
    }


def _scope_values(scope: dict[str, Any]) -> list[str]:
    return [str(value).strip() for value in list(scope.get("values") or []) if str(value).strip()]


def _select_scope_rows(
    conn: Any,
    *,
    table_name: str,
    period_column: str,
    scope_values: list[str],
    is_postgres: bool,
) -> list[dict[str, Any]]:
    if not scope_values or not _table_exists(conn, table_name, is_postgres=is_postgres):
        return []
    placeholders = _placeholders(len(scope_values), is_postgres=is_postgres)
    rows = conn.execute(
        f"SELECT * FROM {table_name} WHERE {period_column} IN ({placeholders})",
        tuple(scope_values),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def _select_existing_rows_by_key(
    conn: Any,
    *,
    table_name: str,
    key_columns: tuple[str, ...],
    compare_columns: tuple[str, ...],
    period_column: str,
    scope_values: list[str],
    is_postgres: bool,
) -> dict[tuple[Any, ...], dict[str, Any]]:
    rows = _select_scope_rows(
        conn,
        table_name=table_name,
        period_column=period_column,
        scope_values=scope_values,
        is_postgres=is_postgres,
    )
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for payload in rows:
        key = tuple(payload.get(column) for column in key_columns)
        if not any(item not in {None, ""} for item in key):
            continue
        out[key] = {column: payload.get(column) for column in compare_columns}
    return out


def _rows_equal(left: dict[str, Any], right: dict[str, Any], columns: tuple[str, ...]) -> bool:
    return all(left.get(column) == right.get(column) for column in columns)


def _count_invoice_fk_conflicts(
    conn: Any,
    *,
    invoice_ids: list[str],
    ar_scope_values: list[str],
    is_postgres: bool,
) -> int:
    if not invoice_ids or not _table_exists(conn, "fact_ar_aging", is_postgres=is_postgres):
        return 0
    invoice_placeholders = _placeholders(len(invoice_ids), is_postgres=is_postgres)
    params: list[Any] = list(invoice_ids)
    sql = (
        "SELECT COUNT(*) AS conflict_count "
        f"FROM fact_ar_aging WHERE invoice_id IN ({invoice_placeholders})"
    )
    if ar_scope_values:
        scope_placeholders = _placeholders(len(ar_scope_values), is_postgres=is_postgres)
        sql += f" AND snapshot_date NOT IN ({scope_placeholders})"
        params.extend(ar_scope_values)
    row = conn.execute(sql, tuple(params)).fetchone()
    payload = _row_to_dict(row)
    return int(payload.get("conflict_count") or 0)


def _insert_rows_for_table(conn: Any, table_name: str, rows: list[dict[str, Any]], *, is_postgres: bool) -> int:
    if not rows:
        return 0
    columns = list(rows[0].keys())
    placeholders = _placeholders(len(columns), is_postgres=is_postgres)
    sql = f"INSERT INTO {table_name} ({', '.join(columns)}) VALUES ({placeholders})"
    for row in rows:
        conn.execute(sql, tuple(row.get(column) for column in columns))
    return len(rows)


def _delete_scope_rows(
    conn: Any,
    *,
    table_name: str,
    period_column: str,
    scope_values: list[str],
    is_postgres: bool,
) -> None:
    if not scope_values:
        return
    placeholders = _placeholders(len(scope_values), is_postgres=is_postgres)
    conn.execute(
        f"DELETE FROM {table_name} WHERE {period_column} IN ({placeholders})",
        tuple(scope_values),
    )


def _scope_key(period_column: str, scope_values: list[str]) -> str:
    return json.dumps(_build_scope(period_column, set(scope_values)), ensure_ascii=False, sort_keys=True)


def _resolved_rows_with_batch_id(rows_by_table: dict[str, list[dict[str, Any]]], batch_id: str) -> dict[str, list[dict[str, Any]]]:
    if not batch_id:
        return {table_name: [dict(row) for row in rows] for table_name, rows in rows_by_table.items()}
    return {
        table_name: [{**row, "batch_id": batch_id} for row in rows]
        for table_name, rows in rows_by_table.items()
    }


def _group_snapshot_rows(snapshots: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        table_name = str(snapshot.get("table_name") or "").strip()
        if not table_name:
            continue
        grouped.setdefault(table_name, []).extend(list(snapshot.get("payload") or []))
    return grouped


def _batch_period_scope(batch: dict[str, Any]) -> dict[str, Any]:
    period_scope = batch.get("period_scope")
    if isinstance(period_scope, dict) and period_scope:
        return period_scope
    row_counts = batch.get("row_counts") or {}
    if isinstance(row_counts, dict) and isinstance(row_counts.get("period_scope"), dict):
        return dict(row_counts.get("period_scope") or {})
    return {}


def _evaluate_replace_period_tables(
    *,
    conn: Any,
    is_postgres: bool,
    template: str,
    tables: dict[str, list[dict[str, Any]]],
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
    batch_id: str = "",
) -> dict[str, Any]:
    registry = append_fact_key_registry(template)
    lookup_maps = _load_workspace_lookup_maps(conn, is_postgres=is_postgres)
    invoice_ids = set(lookup_maps["invoice_ids"])
    replace_skipped = list(skipped_tables)
    eligible_tables = [
        table_name
        for table_name in _MECHANICAL_REPLACE_PERIOD_INSERT_ORDER
        if table_name in committable_tables and table_name in registry
    ]

    for table_name in sorted(committable_tables - set(registry)):
        replace_skipped.append({"table": table_name, "reason": _REPLACE_PERIOD_FACTS_ONLY_REASON, "missing_columns": []})

    resolved_rows: dict[str, list[dict[str, Any]]] = {}
    row_counts: dict[str, dict[str, int]] = {}
    unresolved_keys: list[dict[str, Any]] = []
    period_scope: dict[str, Any] = {}

    for table_name in eligible_tables:
        counts = _counts_template()
        row_counts[table_name] = counts
        key_spec = registry[table_name]
        seen_keys: set[tuple[Any, ...]] = set()
        accepted: list[dict[str, Any]] = []
        for row in tables.get(table_name, []):
            resolved_row, reject_sample = _resolve_mechanical_row(
                table_name=table_name,
                row=row,
                lookup_maps=lookup_maps,
                invoice_ids=invoice_ids,
            )
            if resolved_row is None:
                counts["reject"] += 1
                unresolved_keys.append({"table": table_name, "sample": reject_sample or "unknown"})
                continue
            key = tuple(resolved_row.get(column) for column in key_spec.columns)
            if key in seen_keys:
                counts["dup"] += 1
                continue
            seen_keys.add(key)
            if batch_id:
                resolved_row["batch_id"] = batch_id
            accepted.append(resolved_row)
            if table_name == "fact_invoice":
                invoice_ids.add(str(resolved_row.get("invoice_id") or "").strip())
        resolved_rows[table_name] = accepted
        period_column = _PARTITION_COLUMN_BY_TABLE[table_name]
        scope_values = {
            str(row.get(period_column) or "").strip()
            for row in accepted
            if str(row.get(period_column) or "").strip()
        }
        period_scope[table_name] = _build_scope(period_column, scope_values)

    delete_counts: dict[str, int] = {}
    scope_rows: dict[str, list[dict[str, Any]]] = {}
    fk_conflicts: list[dict[str, Any]] = []

    for table_name in eligible_tables:
        key_spec = registry[table_name]
        compare_columns = _APPEND_COMPARE_COLUMNS[table_name]
        period_column = _PARTITION_COLUMN_BY_TABLE[table_name]
        scope_values = _scope_values(period_scope[table_name])
        existing_rows = _select_existing_rows_by_key(
            conn,
            table_name=table_name,
            key_columns=key_spec.columns,
            compare_columns=compare_columns,
            period_column=period_column,
            scope_values=scope_values,
            is_postgres=is_postgres,
        )
        scoped_rows = _select_scope_rows(
            conn,
            table_name=table_name,
            period_column=period_column,
            scope_values=scope_values,
            is_postgres=is_postgres,
        )
        scope_rows[table_name] = scoped_rows
        delete_counts[table_name] = len(scoped_rows)

        for row in resolved_rows.get(table_name, []):
            key = tuple(row.get(column) for column in key_spec.columns)
            existing = existing_rows.get(key)
            if existing is None:
                row_counts[table_name]["insert"] += 1
                continue
            if _rows_equal(existing, row, compare_columns):
                row_counts[table_name]["unchanged"] += 1
            else:
                row_counts[table_name]["update"] += 1

    if "fact_invoice" in scope_rows:
        invoice_ids_to_delete = [
            str(row.get("invoice_id") or "").strip()
            for row in scope_rows["fact_invoice"]
            if str(row.get("invoice_id") or "").strip()
        ]
        ar_scope_values = _scope_values(period_scope.get("fact_ar_aging") or {})
        conflict_count = _count_invoice_fk_conflicts(
            conn,
            invoice_ids=invoice_ids_to_delete,
            ar_scope_values=ar_scope_values,
            is_postgres=is_postgres,
        )
        if conflict_count > 0:
            fk_conflicts.append(
                {
                    "table": "fact_invoice",
                    "blocking_table": "fact_ar_aging",
                    "count": conflict_count,
                    "message": (
                        "Xóa partition fact_invoice sẽ làm orphan fact_ar_aging ngoài scope hiện tại; "
                        "cần replace cùng snapshot_date liên quan hoặc rollback lại dataset."
                    ),
                }
            )

    totals = _counts_template()
    total_delete = 0
    for counts in row_counts.values():
        for key, value in counts.items():
            totals[key] += int(value or 0)
    for value in delete_counts.values():
        total_delete += int(value or 0)

    return {
        "eligible_tables": eligible_tables,
        "resolved_rows": resolved_rows,
        "row_counts": row_counts,
        "delete_counts": delete_counts,
        "period_scope": period_scope,
        "scope_rows": scope_rows,
        "unresolved_keys": unresolved_keys[:10],
        "fk_conflicts": fk_conflicts,
        "totals": {**totals, "delete": total_delete},
        "skipped_tables": replace_skipped,
    }


def build_replace_period_preview(
    *,
    source_files: list[SourceFileProfile],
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
    payload = _initial_replace_period_payload(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        template=template,
        plan=plan,
    )
    file_hash = build_append_file_hash(source_files)
    payload["replace_period_preview"]["file_hash"] = file_hash

    if template != "mechanical_manufacturing":
        payload["supported"] = False
        payload["errors"].append(
            {
                "sheet": "replace_period",
                "row": None,
                "column": None,
                "code": "replace_period_template_unsupported",
                "severity": "block",
                "message_vi": "replace_period hiện chỉ mở cho template mechanical_manufacturing.",
                "fix_vi": "Dùng replace mode cho template này hoặc chuyển workspace sang mechanical_manufacturing.",
            }
        )
        payload["notes"].append("replace_period hiện chỉ hỗ trợ mechanical_manufacturing.")
        return payload

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            evaluated = _evaluate_replace_period_tables(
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
                "sheet": "replace_period",
                "row": None,
                "column": None,
                "code": "replace_period_workspace_unavailable",
                "severity": "block",
                "message_vi": f"Không mở được workspace dataset hiện có để replace-period: {exc}",
                "fix_vi": "Đảm bảo workspace đã có dataset active trước khi dùng replace_period mode.",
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
    payload["replace_period_preview"]["row_counts"] = evaluated["row_counts"]
    payload["replace_period_preview"]["delete_counts"] = evaluated["delete_counts"]
    payload["replace_period_preview"]["period_scope"] = evaluated["period_scope"]
    payload["replace_period_preview"]["unresolved_keys"] = evaluated["unresolved_keys"]
    payload["replace_period_preview"]["fk_conflicts"] = evaluated["fk_conflicts"]
    payload["replace_period_preview"]["can_commit"] = bool(
        evaluated["totals"]["insert"] + evaluated["totals"]["update"] + evaluated["totals"]["unchanged"]
    ) and not evaluated["fk_conflicts"]
    payload["replace_period_skipped_tables"] = evaluated["skipped_tables"]

    for conflict in evaluated["fk_conflicts"]:
        payload["errors"].append(
            {
                "sheet": str(conflict.get("table") or "replace_period"),
                "row": None,
                "column": None,
                "code": "replace_period_fk_conflict",
                "severity": "block",
                "message_vi": str(conflict.get("message") or "FK conflict ngoài scope replace_period."),
                "fix_vi": "Bao phủ đúng partition child trước rồi mới replace_period batch này.",
            }
        )

    totals = evaluated["totals"]
    summary_bits = [
        f"{totals['insert']} insert",
        f"{totals['update']} update",
        f"{totals['unchanged']} unchanged",
        f"{totals['delete']} delete",
        f"{totals['dup']} dup",
        f"{totals['reject']} reject",
    ]
    payload["notes"].append(f"Replace-period preview: {', '.join(summary_bits)}.")
    if evaluated["unresolved_keys"]:
        samples = ", ".join(f"{item['table']}[{item['sample']}]" for item in evaluated["unresolved_keys"][:3])
        payload["notes"].append(f"Rows bị reject do business key/FK chưa resolve: {samples}.")
    if evaluated["fk_conflicts"]:
        payload["notes"].append("Preview chặn commit vì còn child row ngoài partition scope sẽ gây FK violation.")
    return payload


def commit_replace_period_import(
    *,
    source_files: list[SourceFileProfile],
    tables: dict[str, list[dict[str, Any]]],
    template: str,
    org_id: str,
    sqlite_db_path: str | Path | None,
    database_url: str = "",
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
) -> ReplacePeriodImportResult:
    if template != "mechanical_manufacturing":
        raise ValueError("replace_period hiện chỉ hỗ trợ mechanical_manufacturing.")

    file_hash = build_append_file_hash(source_files)
    target_tables = sorted(table_name for table_name in committable_tables if table_name.startswith("fact_"))
    batch_id = ""

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            try:
                if is_postgres:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(org_id),))
                else:
                    conn.execute("PRAGMA foreign_keys = ON")

                evaluated = _evaluate_replace_period_tables(
                    conn=conn,
                    is_postgres=is_postgres,
                    template=template,
                    tables=tables,
                    committable_tables=committable_tables,
                    skipped_tables=skipped_tables,
                )
                staged = create_data_batch(
                    org_id=org_id,
                    template=template,
                    mode="replace_period",
                    target_tables=target_tables,
                    period_scope=evaluated["period_scope"],
                    file_hash=file_hash,
                    row_counts={
                        "tables": evaluated["row_counts"],
                        "delete_counts": evaluated["delete_counts"],
                        "period_scope": evaluated["period_scope"],
                        "totals": evaluated["totals"],
                    },
                    status="staged",
                )
                batch_id = str(staged["batch_id"])
                evaluated["resolved_rows"] = _resolved_rows_with_batch_id(evaluated["resolved_rows"], batch_id)
                can_commit = bool(
                    evaluated["totals"]["insert"] + evaluated["totals"]["update"] + evaluated["totals"]["unchanged"]
                ) and not evaluated["fk_conflicts"]
                if not can_commit:
                    detail = {
                        "code": "replace_period_not_committable",
                        "replace_period_preview": {
                            "row_counts": evaluated["row_counts"],
                            "delete_counts": evaluated["delete_counts"],
                            "period_scope": evaluated["period_scope"],
                            "fk_conflicts": evaluated["fk_conflicts"],
                            "unresolved_keys": evaluated["unresolved_keys"],
                        },
                    }
                    raise ValueError(json.dumps(detail, ensure_ascii=False))

                update_batch_status(
                    batch_id,
                    org_id=org_id,
                    status="staged",
                    row_counts={
                        "tables": evaluated["row_counts"],
                        "delete_counts": evaluated["delete_counts"],
                        "period_scope": evaluated["period_scope"],
                        "totals": evaluated["totals"],
                    },
                )

                for table_name in _MECHANICAL_REPLACE_PERIOD_DELETE_ORDER:
                    if table_name not in evaluated["scope_rows"]:
                        continue
                    scoped_rows = evaluated["scope_rows"][table_name]
                    if not scoped_rows:
                        continue
                    period_column = _PARTITION_COLUMN_BY_TABLE[table_name]
                    scope_values = _scope_values(evaluated["period_scope"][table_name])
                    write_batch_snapshot(
                        batch_id,
                        org_id,
                        table_name,
                        _scope_key(period_column, scope_values),
                        scoped_rows,
                    )

                for table_name in _MECHANICAL_REPLACE_PERIOD_DELETE_ORDER:
                    scope = evaluated["period_scope"].get(table_name)
                    if not scope:
                        continue
                    _delete_scope_rows(
                        conn,
                        table_name=table_name,
                        period_column=str(scope.get("partition_column") or ""),
                        scope_values=_scope_values(scope),
                        is_postgres=is_postgres,
                    )

                loaded: dict[str, int] = {}
                for table_name in _MECHANICAL_REPLACE_PERIOD_INSERT_ORDER:
                    count = _insert_rows_for_table(
                        conn,
                        table_name,
                        evaluated["resolved_rows"].get(table_name, []),
                        is_postgres=is_postgres,
                    )
                    if count:
                        loaded[table_name] = count

                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
    except Exception:
        update_batch_status(
            batch_id,
            org_id=org_id,
            status="rolled_back",
            row_counts={
                "tables": evaluated["row_counts"] if "evaluated" in locals() else {},
                "delete_counts": evaluated["delete_counts"] if "evaluated" in locals() else {},
                "period_scope": evaluated["period_scope"] if "evaluated" in locals() else {},
                "totals": evaluated["totals"] if "evaluated" in locals() else _counts_template(),
            },
        )
        raise

    row_counts_payload = {
        "tables": evaluated["row_counts"],
        "delete_counts": evaluated["delete_counts"],
        "period_scope": evaluated["period_scope"],
        "totals": evaluated["totals"],
    }
    mark_data_batch_committed(
        batch_id,
        org_id=org_id,
        row_counts=row_counts_payload,
    )
    record_version_event(org_id, "commit", batch_id)
    return ReplacePeriodImportResult(
        db_path=str(sqlite_db_path or f"postgresql://tenant-schema/org_{org_id}"),
        source_path=";".join(item.path or item.file_name for item in source_files),
        batch_id=batch_id,
        tables=loaded,
        warnings=[],
        template=template,
        dropped_rows=[],
        dropped_total=int(evaluated["totals"]["reject"] or 0),
        row_counts=evaluated["row_counts"],
        delete_counts=evaluated["delete_counts"],
        skipped_tables=evaluated["skipped_tables"],
        period_scope=evaluated["period_scope"],
    )


def rollback_replace_period_batch(
    *,
    org_id: str,
    template: str,
    sqlite_db_path: str | Path | None,
    database_url: str = "",
    batch_id: str | None = None,
) -> RollbackBatchResult:
    latest = get_latest_committed_batch(org_id)
    if latest is None:
        raise RollbackBlockedError(
            404,
            {"code": "rollback_no_committed_batch", "message": "Workspace chưa có committed batch nào để rollback."},
        )

    requested_batch_id = str(batch_id or "").strip()
    target_batch_id = requested_batch_id or str(latest.get("batch_id") or "")
    target_batch = get_data_batch(target_batch_id, org_id=org_id)
    if target_batch is None:
        raise RollbackBlockedError(
            404,
            {"code": "rollback_batch_not_found", "message": f"Batch '{target_batch_id}' không tồn tại trong workspace này."},
        )
    if str(latest.get("batch_id") or "") != target_batch_id:
        raise RollbackBlockedError(
            409,
            {
                "code": "rollback_only_latest_batch",
                "message": "Rollback chỉ cho phép trên committed batch gần nhất để tránh clobber dữ liệu mới hơn.",
                "latest_batch_id": str(latest.get("batch_id") or ""),
                "requested_batch_id": target_batch_id,
            },
        )
    if str(target_batch.get("mode") or "") != "replace_period":
        raise RollbackBlockedError(
            409,
            {
                "code": "rollback_batch_not_supported",
                "message": "Batch gần nhất không phải replace_period nên không có destructive snapshot để rollback an toàn.",
                "batch_id": target_batch_id,
                "mode": str(target_batch.get("mode") or ""),
            },
        )

    period_scope = _batch_period_scope(target_batch)
    if not period_scope:
        raise RollbackBlockedError(
            409,
            {
                "code": "rollback_scope_missing",
                "message": "Batch này thiếu period_scope nên không thể rollback an toàn.",
                "batch_id": target_batch_id,
            },
        )

    snapshots = read_batch_snapshots(target_batch_id)
    snapshot_rows = _group_snapshot_rows(snapshots)
    rollback_batch = create_data_batch(
        org_id=org_id,
        template=template,
        mode="rollback",
        target_tables=list(target_batch.get("target_tables") or []),
        period_scope=period_scope,
        parent_batch_id=target_batch_id,
        row_counts={},
        status="staged",
    )
    rollback_batch_id = str(rollback_batch["batch_id"])

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            try:
                if is_postgres:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (str(org_id),))
                else:
                    conn.execute("PRAGMA foreign_keys = ON")

                for table_name in _MECHANICAL_REPLACE_PERIOD_DELETE_ORDER:
                    scope = period_scope.get(table_name)
                    if not isinstance(scope, dict):
                        continue
                    _delete_scope_rows(
                        conn,
                        table_name=table_name,
                        period_column=str(scope.get("partition_column") or ""),
                        scope_values=_scope_values(scope),
                        is_postgres=is_postgres,
                    )

                restored_tables: dict[str, int] = {}
                for table_name in _MECHANICAL_REPLACE_PERIOD_INSERT_ORDER:
                    restored = _insert_rows_for_table(
                        conn,
                        table_name,
                        snapshot_rows.get(table_name, []),
                        is_postgres=is_postgres,
                    )
                    if restored:
                        restored_tables[table_name] = restored

                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
    except Exception:
        update_batch_status(
            rollback_batch_id,
            org_id=org_id,
            status="rolled_back",
            row_counts={"rolled_back_batch_id": target_batch_id, "period_scope": period_scope},
        )
        raise

    mark_data_batch_committed(
        rollback_batch_id,
        org_id=org_id,
        row_counts={
            "rolled_back_batch_id": target_batch_id,
            "restored_tables": restored_tables,
            "period_scope": period_scope,
        },
    )
    update_batch_status(target_batch_id, org_id=org_id, status="rolled_back")
    record_version_event(org_id, "rollback", rollback_batch_id)
    return RollbackBatchResult(
        db_path=str(sqlite_db_path or f"postgresql://tenant-schema/org_{org_id}"),
        batch_id=rollback_batch_id,
        rolled_back_batch_id=target_batch_id,
        restored_tables=restored_tables,
        template=template,
        notes=[
            f"Đã rollback batch {target_batch_id} bằng snapshot replace_period.",
            "Version event được ghi theo hướng tiến tới (rollback là mutation mới, không rewind counter).",
        ],
    )
