from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from business_keys import append_fact_key_registry
from data_batch_store import (
    create_data_batch,
    find_committed_batch_by_file_hash,
    mark_data_batch_committed,
    update_data_batch_status,
)
from data_uploader import (
    _date,
    _number,
    _resolve_mechanical_reason_code,
    _text,
    import_excel,
    import_excel_to_postgres,
)
from data_version import record_version_event


@dataclass(frozen=True)
class SourceFileProfile:
    file_name: str
    file_sha256: str
    file_size_bytes: int
    path: str = ""


@dataclass(frozen=True)
class AppendImportResult:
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
    exact_replay: bool = False


_MECHANICAL_APPEND_ORDER = (
    "fact_production_run",
    "fact_downtime",
    "fact_inventory_on_hand",
    "fact_sales_order",
    "fact_invoice",
    "fact_ar_aging",
)

_APPEND_FACTS_ONLY_REASON = "append_facts_only"
_APPEND_COMPARE_COLUMNS: dict[str, tuple[str, ...]] = {
    "fact_production_run": (
        "run_id",
        "machine_id",
        "product_id",
        "run_date",
        "shift",
        "planned_qty",
        "actual_qty",
        "defect_qty",
        "defect_reason",
        "downtime_minutes",
        "setup_minutes",
        "run_time_minutes",
    ),
    "fact_downtime": (
        "downtime_id",
        "machine_id",
        "incident_date",
        "duration_minutes",
        "reason_code",
        "reason_desc",
        "shift",
    ),
    "fact_inventory_on_hand": (
        "product_id",
        "snapshot_date",
        "qty_on_hand",
        "qty_wip",
        "qty_reserved",
        "unit_cost",
    ),
    "fact_sales_order": (
        "order_id",
        "product_id",
        "customer_id",
        "order_date",
        "promised_date",
        "actual_ship_date",
        "qty",
        "unit_price",
        "discount_pct",
        "revenue",
        "cogs",
        "channel",
        "status",
    ),
    "fact_invoice": (
        "invoice_id",
        "order_id",
        "customer_id",
        "invoice_date",
        "due_date",
        "gross_amount",
        "vat_amount",
        "net_amount",
        "paid_amount",
        "status",
    ),
    "fact_ar_aging": (
        "invoice_id",
        "snapshot_date",
        "customer_id",
        "days_outstanding",
        "outstanding_amount",
        "bucket",
    ),
}


def build_append_file_hash(source_files: list[SourceFileProfile]) -> str:
    payload = [
        {
            "file_name": str(item.file_name),
            "file_sha256": str(item.file_sha256),
            "file_size_bytes": int(item.file_size_bytes),
        }
        for item in source_files
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _append_issue(*, sheet: str, code: str, severity: str, message: str, fix: str) -> dict[str, Any]:
    return {
        "sheet": sheet,
        "row": None,
        "column": None,
        "code": code,
        "severity": severity,
        "message_vi": message,
        "fix_vi": fix,
    }


def _initial_preview_payload(*, file_name: str, file_size_bytes: int, template: str, plan: str) -> dict[str, Any]:
    return {
        "file_name": file_name,
        "file_size_bytes": file_size_bytes,
        "template_slug": template,
        "plan": plan,
        "supported": True,
        "table_summaries": [],
        "missing_tables": [],
        "errors": [],
        "notes": [],
        "predicted_dropped_rows": {},
        "summary": {
            "block_count": 0,
            "warn_count": 0,
            "can_commit": False,
            "committable_tables_count": 0,
            "skipped_tables_count": 0,
        },
        "append_preview": {
            "mode": "append",
            "file_hash": "",
            "row_counts": {},
            "unresolved_keys": [],
            "exact_replay": False,
            "can_commit": False,
        },
    }


def _table_summary(table_name: str, row_count: int, rows: list[dict[str, Any]]) -> dict[str, Any]:
    columns = list(rows[0].keys()) if rows else []
    return {"table_name": table_name, "row_count": int(row_count), "columns": columns}


def _counts_template() -> dict[str, int]:
    return {"insert": 0, "update": 0, "unchanged": 0, "reject": 0, "dup": 0}


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return {key: row[key] for key in row.keys()}
    if isinstance(row, dict):
        return dict(row)
    return dict(row or {})


@contextmanager
def _workspace_connection(
    *,
    sqlite_db_path: str | Path | None,
    database_url: str,
    org_id: str,
) -> Iterator[tuple[Any, bool]]:
    db_path_raw = str(sqlite_db_path or "").strip()
    if db_path_raw:
        conn = sqlite3.connect(db_path_raw)
        conn.row_factory = sqlite3.Row
        try:
            yield conn, False
        finally:
            conn.close()
        return

    resolved_url = str(database_url or "").strip()
    if not resolved_url:
        raise ValueError("Append import cần workspace dataset hiện có (SQLite path hoặc tenant Postgres URL).")
    from postgres_pool import acquire

    with acquire(resolved_url, org_id=org_id, include_public=False) as conn:
        yield conn, True


def _table_exists(conn: Any, table_name: str, *, is_postgres: bool) -> bool:
    if is_postgres:
        row = conn.execute("SELECT to_regclass(%s) AS table_name", (table_name,)).fetchone()
        payload = _row_to_dict(row)
        return bool(payload.get("table_name"))
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return bool(row)


def _load_scalar_map(conn: Any, sql: str, *, is_postgres: bool) -> dict[str, Any]:
    rows = conn.execute(sql).fetchall()
    return {
        str(_row_to_dict(row).get("lookup_key") or "").strip(): _row_to_dict(row).get("lookup_value")
        for row in rows
        if str(_row_to_dict(row).get("lookup_key") or "").strip()
    }


def _load_workspace_lookup_maps(conn: Any, *, is_postgres: bool) -> dict[str, Any]:
    machine_ids = (
        _load_scalar_map(
            conn,
            'SELECT machine_code AS lookup_key, machine_id AS lookup_value FROM dim_machine',
            is_postgres=is_postgres,
        )
        if _table_exists(conn, "dim_machine", is_postgres=is_postgres)
        else {}
    )
    product_rows = (
        conn.execute('SELECT sku, product_id, unit_cost FROM dim_product').fetchall()
        if _table_exists(conn, "dim_product", is_postgres=is_postgres)
        else []
    )
    product_ids = {
        str(_row_to_dict(row).get("sku") or "").strip(): _row_to_dict(row).get("product_id")
        for row in product_rows
        if str(_row_to_dict(row).get("sku") or "").strip()
    }
    product_costs = {
        str(_row_to_dict(row).get("sku") or "").strip(): float(_row_to_dict(row).get("unit_cost") or 0.0)
        for row in product_rows
        if str(_row_to_dict(row).get("sku") or "").strip()
    }
    customer_ids = (
        _load_scalar_map(
            conn,
            'SELECT customer_code AS lookup_key, customer_id AS lookup_value FROM dim_customer',
            is_postgres=is_postgres,
        )
        if _table_exists(conn, "dim_customer", is_postgres=is_postgres)
        else {}
    )
    invoice_ids = (
        {
            str(_row_to_dict(row).get("invoice_id") or "").strip()
            for row in conn.execute("SELECT invoice_id FROM fact_invoice").fetchall()
            if str(_row_to_dict(row).get("invoice_id") or "").strip()
        }
        if _table_exists(conn, "fact_invoice", is_postgres=is_postgres)
        else set()
    )
    return {
        "machine_ids": machine_ids,
        "product_ids": product_ids,
        "product_costs": product_costs,
        "customer_ids": customer_ids,
        "invoice_ids": invoice_ids,
    }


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
    rows = conn.execute(
        f'SELECT {", ".join(select_columns)} FROM {table_name}'
    ).fetchall()
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        payload = _row_to_dict(row)
        key = tuple(payload.get(column) for column in key_columns)
        if not any(item not in {None, ""} for item in key):
            continue
        out[key] = {column: payload.get(column) for column in compare_columns}
    return out


def _resolve_mechanical_row(
    *,
    table_name: str,
    row: dict[str, Any],
    lookup_maps: dict[str, Any],
    invoice_ids: set[str],
) -> tuple[dict[str, Any] | None, str | None]:
    machine_ids = lookup_maps["machine_ids"]
    product_ids = lookup_maps["product_ids"]
    product_costs = lookup_maps["product_costs"]
    customer_ids = lookup_maps["customer_ids"]

    if table_name == "fact_production_run":
        machine_id = machine_ids.get(_text(row, "machine_code"))
        if machine_id is None:
            return None, f"machine_code={_text(row, 'machine_code')}"
        product_id = product_ids.get(_text(row, "sku"))
        return {
            "run_id": str(row.get("run_id") or "").strip(),
            "machine_id": machine_id,
            "product_id": product_id,
            "run_date": _date(row, "run_date"),
            "shift": _text(row, "shift", "day"),
            "planned_qty": _number(row, "planned_qty", 0.0),
            "actual_qty": _number(row, "actual_qty", 0.0),
            "defect_qty": _number(row, "defect_qty", 0.0),
            "defect_reason": _text(row, "defect_reason") or None,
            "downtime_minutes": _number(row, "downtime_minutes", 0.0),
            "setup_minutes": _number(row, "setup_minutes", 0.0),
            "run_time_minutes": _number(row, "run_time_minutes", 0.0),
        }, None

    if table_name == "fact_downtime":
        machine_id = machine_ids.get(_text(row, "machine_code"))
        if machine_id is None:
            return None, f"machine_code={_text(row, 'machine_code')}"
        reason_code, reason_desc = _resolve_mechanical_reason_code(row.get("reason_code"), row.get("reason_desc"))
        return {
            "downtime_id": str(row.get("downtime_id") or "").strip(),
            "machine_id": machine_id,
            "incident_date": _date(row, "incident_date"),
            "duration_minutes": _number(row, "duration_minutes", 0.0),
            "reason_code": reason_code,
            "reason_desc": reason_desc,
            "shift": _text(row, "shift") or None,
        }, None

    if table_name == "fact_inventory_on_hand":
        sku = _text(row, "sku")
        product_id = product_ids.get(sku)
        if product_id is None:
            return None, f"sku={sku}"
        return {
            "product_id": product_id,
            "snapshot_date": _date(row, "snapshot_date"),
            "qty_on_hand": _number(row, "qty_on_hand", 0.0),
            "qty_wip": _number(row, "qty_wip", 0.0),
            "qty_reserved": _number(row, "qty_reserved", 0.0),
            "unit_cost": _number(row, "unit_cost", 0.0),
        }, None

    if table_name == "fact_sales_order":
        sku = _text(row, "sku")
        product_id = product_ids.get(sku)
        if product_id is None:
            return None, f"sku={sku}"
        customer_code = _text(row, "customer_code")
        customer_id = customer_ids.get(customer_code)
        if customer_id is None:
            return None, f"customer_code={customer_code}"
        qty = _number(row, "qty", 0.0)
        unit_price = _number(row, "unit_price", 0.0)
        discount_pct = _number(row, "discount_pct", 0.0)
        revenue_raw = _number(row, "revenue", None)
        cogs_raw = _number(row, "cogs", None)
        revenue = revenue_raw if revenue_raw is not None else qty * unit_price * (1 - discount_pct)
        cogs = cogs_raw if cogs_raw is not None else qty * float(product_costs.get(sku or "", 0.0))
        return {
            "order_id": str(row.get("order_id") or "").strip(),
            "product_id": product_id,
            "customer_id": customer_id,
            "order_date": _date(row, "order_date"),
            "promised_date": _date(row, "promised_date", "") or None,
            "actual_ship_date": _date(row, "actual_ship_date", "") or None,
            "qty": qty,
            "unit_price": unit_price,
            "discount_pct": discount_pct,
            "revenue": revenue,
            "cogs": cogs,
            "channel": _text(row, "channel") or None,
            "status": _text(row, "status", "confirmed"),
        }, None

    if table_name == "fact_invoice":
        customer_code = _text(row, "customer_code")
        customer_id = customer_ids.get(customer_code)
        if customer_id is None:
            return None, f"customer_code={customer_code}"
        return {
            "invoice_id": str(row.get("invoice_id") or "").strip(),
            "order_id": str(row.get("order_id") or "").strip(),
            "customer_id": customer_id,
            "invoice_date": _date(row, "invoice_date"),
            "due_date": _date(row, "due_date", "") or None,
            "gross_amount": _number(row, "gross_amount", 0.0),
            "vat_amount": _number(row, "vat_amount", 0.0),
            "net_amount": _number(row, "net_amount", 0.0),
            "paid_amount": _number(row, "paid_amount", 0.0),
            "status": _text(row, "status", "open"),
        }, None

    if table_name == "fact_ar_aging":
        customer_code = _text(row, "customer_code")
        customer_id = customer_ids.get(customer_code)
        if customer_id is None:
            return None, f"customer_code={customer_code}"
        invoice_id = str(row.get("invoice_id") or "").strip()
        if invoice_id not in invoice_ids:
            return None, f"invoice_id={invoice_id}"
        return {
            "invoice_id": invoice_id,
            "snapshot_date": _date(row, "snapshot_date"),
            "customer_id": customer_id,
            "days_outstanding": int(_number(row, "days_outstanding", 0.0)),
            "outstanding_amount": _number(row, "outstanding_amount", 0.0),
            "bucket": str(row.get("bucket") or "").strip(),
        }, None

    return None, "unsupported_table"


def _rows_equal(left: dict[str, Any], right: dict[str, Any], columns: tuple[str, ...]) -> bool:
    return all(left.get(column) == right.get(column) for column in columns)


def _evaluate_append_tables(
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
    existing_rows = {
        table_name: _load_existing_rows(
            conn,
            table_name=table_name,
            key_columns=spec.columns,
            compare_columns=_APPEND_COMPARE_COLUMNS[table_name],
            is_postgres=is_postgres,
        )
        for table_name, spec in registry.items()
    }

    rows_to_insert: dict[str, list[dict[str, Any]]] = {}
    row_counts: dict[str, dict[str, int]] = {}
    unresolved_keys: list[dict[str, Any]] = []
    append_skipped = list(skipped_tables)
    eligible_tables = [
        table_name
        for table_name in _MECHANICAL_APPEND_ORDER
        if table_name in committable_tables and table_name in registry
    ]

    for table_name in sorted(committable_tables - set(registry)):
        append_skipped.append({"table": table_name, "reason": _APPEND_FACTS_ONLY_REASON, "missing_columns": []})

    for table_name in eligible_tables:
        counts = _counts_template()
        row_counts[table_name] = counts
        key_spec = registry[table_name]
        compare_columns = _APPEND_COMPARE_COLUMNS[table_name]
        incoming_keys: set[tuple[Any, ...]] = set()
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
            if key in incoming_keys:
                counts["dup"] += 1
                continue
            incoming_keys.add(key)
            existing = existing_rows.get(table_name, {}).get(key)
            if existing is None:
                counts["insert"] += 1
                insert_row = dict(row)
                if batch_id:
                    insert_row["batch_id"] = batch_id
                rows_to_insert.setdefault(table_name, []).append(insert_row)
                existing_rows.setdefault(table_name, {})[key] = resolved_row
                if table_name == "fact_invoice":
                    invoice_ids.add(str(resolved_row.get("invoice_id") or "").strip())
                continue
            if _rows_equal(existing, resolved_row, compare_columns):
                counts["dup"] += 1
            else:
                counts["update"] += 1

    totals = _counts_template()
    for counts in row_counts.values():
        for key, value in counts.items():
            totals[key] += int(value or 0)

    return {
        "eligible_tables": eligible_tables,
        "rows_to_insert": rows_to_insert,
        "row_counts": row_counts,
        "totals": totals,
        "unresolved_keys": unresolved_keys[:10],
        "skipped_tables": append_skipped,
    }


def build_append_preview(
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
    payload = _initial_preview_payload(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        template=template,
        plan=plan,
    )
    file_hash = build_append_file_hash(source_files)
    payload["append_preview"]["file_hash"] = file_hash

    if template != "mechanical_manufacturing":
        payload["supported"] = False
        payload["errors"].append(
            _append_issue(
                sheet="append",
                code="append_template_unsupported",
                severity="block",
                message="Append mode hiện chỉ mở cho template mechanical_manufacturing.",
                fix="Dùng replace mode cho template này hoặc chuyển workspace sang mechanical_manufacturing.",
            )
        )
        payload["notes"].append("Append mode mới chỉ hỗ trợ mechanical_manufacturing.")
        return payload

    prior = find_committed_batch_by_file_hash(org_id, file_hash, mode="append")
    if prior is not None:
        payload["append_preview"]["exact_replay"] = True
        payload["errors"].append(
            _append_issue(
                sheet="append",
                code="append_exact_replay",
                severity="block",
                message="Bộ file này đã được append thành công trước đó; ORCA chặn replay y hệt để tránh nạp trùng.",
                fix="Chỉ commit khi file có thay đổi thực sự hoặc dùng file mới.",
            )
        )

    try:
        with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
            evaluated = _evaluate_append_tables(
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
            _append_issue(
                sheet="append",
                code="append_workspace_unavailable",
                severity="block",
                message=f"Không mở được workspace dataset hiện có để append: {exc}",
                fix="Đảm bảo workspace đã có dataset active trước khi dùng append mode.",
            )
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
    payload["append_preview"]["row_counts"] = evaluated["row_counts"]
    payload["append_preview"]["unresolved_keys"] = evaluated["unresolved_keys"]
    payload["append_preview"]["can_commit"] = bool(evaluated["totals"]["insert"]) and not payload["append_preview"]["exact_replay"]
    payload["append_skipped_tables"] = evaluated["skipped_tables"]

    totals = evaluated["totals"]
    summary_bits = [f"{totals['insert']} insert", f"{totals['dup']} dup", f"{totals['reject']} reject"]
    if totals["update"]:
        summary_bits.insert(1, f"{totals['update']} update")
    payload["notes"].append(f"Append preview: {', '.join(summary_bits)}.")
    if evaluated["unresolved_keys"]:
        samples = ", ".join(f"{item['table']}[{item['sample']}]" for item in evaluated["unresolved_keys"][:3])
        payload["notes"].append(f"Rows bị reject do business key/FK chưa resolve: {samples}.")
    if payload["append_preview"]["exact_replay"]:
        payload["notes"].append("Exact replay bị chặn: file hash trùng một batch append đã commit.")
    return payload


def _write_rows_to_csv_dir(base_dir: Path, rows_by_table: dict[str, list[dict[str, Any]]]) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    for table_name, rows in rows_by_table.items():
        if not rows:
            continue
        fieldnames = list(dict.fromkeys(key for row in rows for key in row.keys()))
        with (base_dir / f"{table_name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
    return base_dir


def commit_append_import(
    *,
    source_files: list[SourceFileProfile],
    tables: dict[str, list[dict[str, Any]]],
    template: str,
    org_id: str,
    sqlite_db_path: str | Path | None,
    database_url: str = "",
    committable_tables: set[str],
    skipped_tables: list[dict[str, Any]],
) -> AppendImportResult:
    if template != "mechanical_manufacturing":
        raise ValueError("Append mode hiện chỉ hỗ trợ mechanical_manufacturing.")

    file_hash = build_append_file_hash(source_files)
    target_tables = sorted(table_name for table_name in committable_tables if table_name.startswith("fact_"))
    staged = create_data_batch(
        org_id=org_id,
        template=template,
        mode="append",
        target_tables=target_tables,
        file_hash=file_hash,
        row_counts={},
        status="staged",
    )
    batch_id = str(staged["batch_id"])

    prior = find_committed_batch_by_file_hash(org_id, file_hash, mode="append")
    if prior is not None:
        update_data_batch_status(
            batch_id,
            org_id=org_id,
            status="rolled_back",
            row_counts={"exact_replay": True, "tables": {}, "totals": _counts_template()},
        )
        return AppendImportResult(
            db_path=str(sqlite_db_path or f"postgresql://tenant-schema/org_{org_id}"),
            source_path=";".join(item.path or item.file_name for item in source_files),
            batch_id=batch_id,
            tables={},
            warnings=["Append replay bị chặn vì file hash đã được commit trước đó."],
            template=template,
            dropped_rows=[],
            dropped_total=0,
            row_counts={},
            skipped_tables=skipped_tables,
            exact_replay=True,
        )

    with _workspace_connection(sqlite_db_path=sqlite_db_path, database_url=database_url, org_id=org_id) as (conn, is_postgres):
        evaluated = _evaluate_append_tables(
            conn=conn,
            is_postgres=is_postgres,
            template=template,
            tables=tables,
            committable_tables=committable_tables,
            skipped_tables=skipped_tables,
            batch_id=batch_id,
        )

    total_inserts = sum(int(item["insert"]) for item in evaluated["row_counts"].values())
    if total_inserts <= 0:
        update_data_batch_status(
            batch_id,
            org_id=org_id,
            status="rolled_back",
            row_counts={"tables": evaluated["row_counts"], "totals": evaluated["totals"]},
        )
        return AppendImportResult(
            db_path=str(sqlite_db_path or f"postgresql://tenant-schema/org_{org_id}"),
            source_path=";".join(item.path or item.file_name for item in source_files),
            batch_id=batch_id,
            tables={},
            warnings=["Append import không có dòng mới để chèn."],
            template=template,
            dropped_rows=[],
            dropped_total=0,
            row_counts=evaluated["row_counts"],
            skipped_tables=evaluated["skipped_tables"],
            exact_replay=False,
        )

    with tempfile.TemporaryDirectory(prefix="orca-append-import-") as temp_dir:
        canonical_dir = _write_rows_to_csv_dir(Path(temp_dir), evaluated["rows_to_insert"])
        if str(sqlite_db_path or "").strip():
            imported = import_excel(
                canonical_dir,
                sqlite_db_path,
                template=template,
                replace=False,
                backup=False,
                batch_id_override=batch_id,
            )
        else:
            imported = import_excel_to_postgres(
                canonical_dir,
                database_url=str(database_url or ""),
                org_id=org_id,
                template=template,
                replace=False,
                batch_id_override=batch_id,
            )

    mark_data_batch_committed(
        batch_id,
        org_id=org_id,
        row_counts={"tables": evaluated["row_counts"], "totals": evaluated["totals"]},
    )
    record_version_event(org_id, "commit", batch_id)
    return AppendImportResult(
        db_path=imported.db_path,
        source_path=imported.source_path,
        batch_id=batch_id,
        tables=dict(imported.tables or {}),
        warnings=list(imported.warnings or []),
        template=imported.template,
        dropped_rows=list(imported.dropped_rows or []),
        dropped_total=int(imported.dropped_total or 0),
        row_counts=evaluated["row_counts"],
        skipped_tables=evaluated["skipped_tables"],
        exact_replay=False,
    )
