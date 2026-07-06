"""Data Quality Agent — deterministic tenant-aware profiling for imported data.

Runs a fixed set of SQL-backed checks against the current workspace dataset and
persists the result as a `data_health` artifact. The agent is intentionally
LLM-free so it can run automatically after imports without introducing prompt
variance or extra cost.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from artifact_store import create_artifact, update_artifact
from cache import CACHE_KEY_VERSION
from config import settings
from import_specs import ImportTableSpec, build_import_table_specs
from org_store import get_org
from request_context import get_current_org_id
from workspace_dataset import resolve_workspace_db_path

_CRITICAL_NUMERIC_COLUMNS = {
    "revenue",
    "cost",
    "profit",
    "contract_value",
    "total_amount",
    "gross_amount",
    "net_amount",
    "outstanding_amount",
    "quantity",
    "qty",
    "planned_qty",
    "actual_qty",
    "defect_qty",
    "duration_minutes",
    "downtime_minutes",
    "unit_price",
    "amount",
    "cogs",
    "paid_amount",
}

_CRITICAL_DATE_COLUMNS = {
    "date",
    "run_date",
    "snapshot_date",
    "incident_date",
    "start_date",
    "end_date",
    "order_date",
    "delivery_date",
    "contract_date",
    "created_at",
    "period_date",
    "invoice_date",
}

_READINESS_LABELS = {
    "ready": "Sẵn sàng phân tích",
    "usable_with_warnings": "Dùng được nhưng cần rà soát",
    "needs_fix": "Cần sửa trước khi tin cậy",
    "insufficient_data": "Chưa đủ dữ liệu để kiểm tra",
}

_COVERAGE_LABELS = {
    "complete": "Đã chạy đủ phạm vi kiểm tra",
    "partial": "Một phần kiểm tra chưa chạy được",
    "insufficient_data": "Chưa đủ dữ liệu để kiểm tra",
}

_KPI_SANITY_COLUMNS: dict[str, dict[str, tuple[str, ...]]] = {
    "fact_project_finance": {
        "revenue": ("revenue",),
    },
    "fact_sales": {
        "revenue": ("revenue", "recognized_revenue"),
        "cogs": ("cogs",),
    },
    "fact_sales_order": {
        "revenue": ("revenue",),
        "cogs": ("cogs",),
    },
    "fact_revenue": {
        "revenue": ("amount",),
        "cogs": ("cogs",),
    },
}

_SEVERITY_LABELS = {
    "critical": "Nghiêm trọng",
    "warning": "Cảnh báo",
    "info": "Thông tin",
}


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _quote_ident(identifier: str) -> str:
    return '"' + str(identifier or "").replace('"', '""') + '"'


def _resolved_tenant_id(tenant_id: str | None = None) -> str:
    resolved = str(tenant_id or "").strip()
    if resolved:
        return resolved
    return get_current_org_id("default")


def _resolved_template_slug(tenant_id: str, template_slug: str | None = None) -> str:
    explicit = str(template_slug or "").strip()
    if explicit:
        return explicit
    org = get_org(tenant_id) or {}
    resolved = str(org.get("industry") or org.get("setup_template") or "").strip()
    return resolved or "heavy_industry"


def _resolved_sqlite_db_path(tenant_id: str, db_path: str | None = None) -> str:
    explicit = str(db_path or "").strip()
    if explicit:
        return explicit
    return resolve_workspace_db_path(str(settings.DB_PATH or "").strip(), tenant_id)


def _connect_sqlite(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _connect_postgres(tenant_id: str):
    from postgres_pool import acquire

    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Data quality checks require DATABASE_URL when DATA_CONNECTOR=postgres")
    return acquire(database_url, org_id=tenant_id, include_public=False)


def _table_exists(conn: Any, table: str, *, connector: str) -> bool:
    if connector == "postgres":
        row = conn.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = %s
            ) AS present
            """,
            (table,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
    if not row:
        return False
    return bool(row["present"]) if connector == "postgres" else True


def _discover_tables(conn: Any, *, connector: str) -> list[str]:
    if connector == "postgres":
        rows = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = current_schema()
              AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        ).fetchall()
        return [str(row["table_name"]) for row in rows]
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [str(row[0]) for row in rows]


def _get_columns(conn: Any, table: str, *, connector: str) -> list[str]:
    if connector == "postgres":
        rows = conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table,),
        ).fetchall()
        return [str(row["column_name"]) for row in rows]
    rows = conn.execute(f"PRAGMA table_info({_quote_ident(table)})").fetchall()
    return [str(row[1]) for row in rows]


def _parse_dateish(value: Any) -> date | None:
    if value in {None, ""}:
        return None
    if isinstance(value, datetime):
        return value.date()
    if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day") and not isinstance(value, str):
        try:
            return date(int(value.year), int(value.month), int(value.day))
        except Exception:
            return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(text[:19], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _row_to_value(row: Any, key: str = "value") -> Any:
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[key]
    except Exception:
        try:
            return row[0]
        except Exception:
            return None


def _evidence(sql: str, description: str) -> dict[str, Any]:
    return {"sql": sql, "description": description}


def _coverage_gap(*, check: str, table: str, reason: str, column: str | None = None) -> dict[str, Any]:
    payload = {
        "check": check,
        "table": table,
        "reason": reason,
        "reason_vi": reason,
    }
    if column:
        payload["column"] = column
    return payload


def _make_finding(
    *,
    check: str,
    table: str,
    severity: str,
    message: str,
    fix: str,
    impact: str,
    column: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    payload = {
        "check": check,
        "table": table,
        "severity": severity,
        "severity_label_vi": _SEVERITY_LABELS.get(severity, severity),
        "message": message,
        "message_vi": message,
        "suggested_fix_vi": fix,
        "impact_vi": impact,
    }
    if column:
        payload["column"] = column
    payload.update(extra)
    return payload


def _finding_message(check: str, finding: dict[str, Any]) -> tuple[str, str, str]:
    table = str(finding.get("table") or "")
    column = str(finding.get("column") or "")
    count = int(finding.get("count") or finding.get("issue_count") or 0)
    if check == "row_count":
        return (
            f"Bảng '{table}' đang trống, các KPI phụ thuộc bảng này có thể không trả lời được.",
            "Upload dữ liệu cho bảng này hoặc xác nhận bảng này không nằm trong phạm vi pilot.",
            "Các câu hỏi cần dữ liệu bảng này sẽ thiếu kết quả hoặc trả về 0.",
        )
    if check == "null_rate":
        rate = float(finding.get("null_rate") or 0)
        return (
            f"Cột '{table}.{column}' có {rate:.1f}% giá trị trống.",
            "Bổ sung dữ liệu thiếu hoặc map lại đúng cột nguồn trước khi import.",
            "Có thể làm sai phân nhóm, join hoặc KPI tính theo cột này.",
        )
    if check == "fk_orphan":
        parent = str(finding.get("parent_table") or "")
        return (
            f"Cột '{table}.{column}' có {count} dòng không tìm thấy mã tương ứng trong '{parent}'.",
            "Bổ sung master data hoặc sửa mã tham chiếu trong file nguồn.",
            "Có thể làm rơi dòng khi join và làm lệch báo cáo theo máy/sản phẩm/khách hàng.",
        )
    if check == "duplicate_business_key":
        return (
            f"Bảng '{table}' có {count} nhóm business key bị trùng.",
            "Gộp hoặc loại bỏ bản ghi trùng trước khi dùng dữ liệu cho phân tích.",
            "Có thể nhân đôi số liệu khi ORCA tổng hợp theo khóa này.",
        )
    if check == "future_date":
        return (
            f"Cột '{table}.{column}' có {count} dòng nằm ở ngày tương lai.",
            "Kiểm tra định dạng ngày hoặc kỳ dữ liệu trong file nguồn.",
            "Có thể làm sai xu hướng theo tháng/quý và briefing.",
        )
    if check == "negative_revenue":
        return (
            f"Bảng '{table}' có {count} dòng doanh thu âm.",
            "Xác nhận đây là hoàn trả/điều chỉnh hợp lệ hoặc tách thành loại giao dịch riêng.",
            "Có thể làm sai doanh thu và biên lợi nhuận.",
        )
    if check == "cogs_gt_revenue":
        return (
            f"Bảng '{table}' có {count} dòng giá vốn lớn hơn doanh thu.",
            "Kiểm tra đơn giá, chiết khấu, giá vốn hoặc nghiệp vụ bán lỗ.",
            "Ảnh hưởng trực tiếp tới lợi nhuận và margin.",
        )
    if check == "non_positive_quantity":
        return (
            f"Cột '{table}.{column}' có {count} dòng số lượng không dương.",
            "Kiểm tra trả hàng, hủy đơn hoặc lỗi nhập số lượng.",
            "Có thể làm sai sản lượng, đơn hàng và tồn kho.",
        )
    if check == "missing_downtime_reason":
        return (
            f"Bảng '{table}' có {count} dòng downtime chưa có lý do dừng máy.",
            "Bổ sung reason_code/reason_desc để ORCA phân tích nguyên nhân downtime.",
            "Các câu hỏi 'vì sao OEE thấp' hoặc downtime theo nguyên nhân sẽ kém tin cậy.",
        )
    if check == "defect_exceeds_output":
        return (
            f"Bảng '{table}' có {count} dòng số lỗi lớn hơn sản lượng thực tế.",
            "Kiểm tra mapping actual_qty/defect_qty hoặc đơn vị đo.",
            "Ảnh hưởng trực tiếp tới defect rate và quality KPI.",
        )
    if check == "negative_inventory":
        return (
            f"Bảng '{table}' có {count} dòng tồn kho hoặc WIP âm.",
            "Kiểm tra điều chỉnh kho, đơn vị tính hoặc snapshot tồn kho.",
            "Có thể làm sai cảnh báo tồn kho và WIP.",
        )
    if check == "paid_exceeds_gross":
        return (
            f"Bảng '{table}' có {count} hóa đơn paid_amount lớn hơn gross_amount.",
            "Đối chiếu thanh toán, VAT và trạng thái hóa đơn.",
            "Có thể làm sai công nợ và aging.",
        )
    return (
        str(finding.get("message") or f"Phát hiện vấn đề dữ liệu ở bảng '{table}'."),
        "Rà soát file nguồn hoặc mapping import cho khu vực dữ liệu này.",
        "Có thể ảnh hưởng tới các câu hỏi/KPI phụ thuộc dữ liệu này.",
    )


def _localize_finding(finding: dict[str, Any]) -> dict[str, Any]:
    check = str(finding.get("check") or "")
    message, fix, impact = _finding_message(check, finding)
    localized = dict(finding)
    localized["message"] = message
    localized["message_vi"] = message
    localized["suggested_fix_vi"] = fix
    localized["impact_vi"] = impact
    localized["severity_label_vi"] = _SEVERITY_LABELS.get(str(localized.get("severity") or ""), str(localized.get("severity") or ""))
    return localized


def _check_row_counts(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0
    tables_checked = 0
    non_empty_tables = 0

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        checks += 1
        tables_checked += 1
        sql = f"SELECT COUNT(*) AS cnt FROM {_quote_ident(spec.table_name)}"
        row = conn.execute(sql).fetchone()
        count = int(_row_to_value(row, "cnt") or 0)
        if count == 0:
            findings.append(
                {
                    "check": "row_count",
                    "table": spec.table_name,
                    "severity": "warning",
                    "message": f"Table '{spec.table_name}' is empty (0 rows)",
                }
            )
        else:
            non_empty_tables += 1
        evidence.append(_evidence(sql, f"{spec.table_name}: {count} rows"))

    return {
        "findings": findings,
        "evidence": evidence,
        "checks": checks,
        "tables_checked": tables_checked,
        "non_empty_tables": non_empty_tables,
    }


def _check_null_rates(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        available_columns = set(_get_columns(conn, spec.table_name, connector=connector))
        spec_columns = {column.column_name: column for column in spec.columns}
        candidate_columns = {
            column_name
            for column_name in available_columns
            if column_name in spec_columns
            or column_name in _CRITICAL_NUMERIC_COLUMNS
            or column_name in _CRITICAL_DATE_COLUMNS
        }
        for column_name in sorted(candidate_columns):
            column = spec_columns.get(column_name)
            required = bool(column.required) if column else False
            if not (required or column_name in _CRITICAL_NUMERIC_COLUMNS or column_name in _CRITICAL_DATE_COLUMNS):
                continue
            checks += 1
            quoted_table = _quote_ident(spec.table_name)
            quoted_column = _quote_ident(column_name)
            sql = (
                f"SELECT COUNT(*) AS total, "
                f"SUM(CASE WHEN {quoted_column} IS NULL THEN 1 ELSE 0 END) AS nulls "
                f"FROM {quoted_table}"
            )
            row = conn.execute(sql).fetchone()
            total = int(_row_to_value(row, "total") or 0)
            nulls = int(_row_to_value(row, "nulls") or 0)
            if total > 0 and nulls > 0:
                rate = round((nulls / total) * 100, 1)
                if rate >= 10 or required:
                    findings.append(
                        {
                            "check": "null_rate",
                            "table": spec.table_name,
                            "column": column_name,
                            "severity": "critical" if rate >= 50 or required else "warning",
                            "message": f"Column '{spec.table_name}.{column_name}' has {rate:.1f}% null values ({nulls}/{total})",
                            "null_rate": rate,
                        }
                    )
            evidence.append(_evidence(sql, f"{spec.table_name}.{column_name}: {nulls}/{total} nulls"))

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_fk_orphans(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        child_columns = set(_get_columns(conn, spec.table_name, connector=connector))
        for fk in spec.foreign_keys:
            if fk.column_name not in child_columns:
                continue
            if not _table_exists(conn, fk.target_table, connector=connector):
                continue
            parent_columns = set(_get_columns(conn, fk.target_table, connector=connector))
            if fk.target_column not in parent_columns:
                continue
            checks += 1
            child_table = _quote_ident(spec.table_name)
            child_column = _quote_ident(fk.column_name)
            parent_table = _quote_ident(fk.target_table)
            parent_column = _quote_ident(fk.target_column)
            sql = (
                f"SELECT COUNT(*) AS orphan_count "
                f"FROM {child_table} c "
                f"LEFT JOIN {parent_table} p ON c.{child_column} = p.{parent_column} "
                f"WHERE c.{child_column} IS NOT NULL AND p.{parent_column} IS NULL"
            )
            row = conn.execute(sql).fetchone()
            orphan_count = int(_row_to_value(row, "orphan_count") or 0)
            if orphan_count > 0:
                findings.append(
                    {
                        "check": "fk_orphan",
                        "table": spec.table_name,
                        "column": fk.column_name,
                        "parent_table": fk.target_table,
                        "severity": "critical",
                        "message": f"Column '{spec.table_name}.{fk.column_name}' has {orphan_count} orphan rows against '{fk.target_table}.{fk.target_column}'",
                        "count": orphan_count,
                    }
                )
            evidence.append(_evidence(sql, f"{spec.table_name}.{fk.column_name}: {orphan_count} orphan rows"))

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_duplicates(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0

    for spec in specs:
        if not spec.key_columns or not _table_exists(conn, spec.table_name, connector=connector):
            continue
        available_columns = set(_get_columns(conn, spec.table_name, connector=connector))
        if not set(spec.key_columns).issubset(available_columns):
            continue
        checks += 1
        group_cols = ", ".join(_quote_ident(column) for column in spec.key_columns)
        non_null_filter = " AND ".join(f"{_quote_ident(column)} IS NOT NULL" for column in spec.key_columns)
        sql = (
            f"SELECT COUNT(*) AS duplicate_groups FROM ("
            f"SELECT {group_cols}, COUNT(*) AS row_count "
            f"FROM {_quote_ident(spec.table_name)} "
            f"WHERE {non_null_filter} "
            f"GROUP BY {group_cols} "
            f"HAVING COUNT(*) > 1"
            f") dup"
        )
        row = conn.execute(sql).fetchone()
        duplicate_groups = int(_row_to_value(row, "duplicate_groups") or 0)
        if duplicate_groups > 0:
            findings.append(
                {
                    "check": "duplicate_business_key",
                    "table": spec.table_name,
                    "severity": "critical",
                    "message": f"Table '{spec.table_name}' has {duplicate_groups} duplicated business-key groups",
                    "count": duplicate_groups,
                    "key_columns": list(spec.key_columns),
                }
            )
        evidence.append(_evidence(sql, f"{spec.table_name}: {duplicate_groups} duplicated key groups"))

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_date_ranges(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0
    today = datetime.now(timezone.utc).date()

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        available_columns = set(_get_columns(conn, spec.table_name, connector=connector))
        spec_columns = {column.column_name: column for column in spec.columns}
        candidate_columns = {
            column_name
            for column_name in available_columns
            if column_name in _CRITICAL_DATE_COLUMNS or (spec_columns.get(column_name) and spec_columns[column_name].data_type == "date")
        }
        for column_name in sorted(candidate_columns):
            column = spec_columns.get(column_name)
            if not (column and column.data_type == "date" or column_name in _CRITICAL_DATE_COLUMNS):
                continue
            checks += 1
            sql = f"SELECT {_quote_ident(column_name)} AS value FROM {_quote_ident(spec.table_name)} WHERE {_quote_ident(column_name)} IS NOT NULL"
            rows = conn.execute(sql).fetchall()
            parsed_values = [parsed for parsed in (_parse_dateish(_row_to_value(row)) for row in rows) if parsed is not None]
            future_count = sum(1 for parsed in parsed_values if parsed > today)
            if future_count > 0:
                findings.append(
                    {
                        "check": "future_date",
                        "table": spec.table_name,
                        "column": column_name,
                        "severity": "warning",
                        "message": f"Column '{spec.table_name}.{column_name}' has {future_count} future-dated rows",
                        "count": future_count,
                    }
                )
            if parsed_values:
                oldest = min(parsed_values).isoformat()
                newest = max(parsed_values).isoformat()
                evidence.append(_evidence(sql, f"{spec.table_name}.{column_name}: range {oldest} -> {newest}"))
            else:
                evidence.append(_evidence(sql, f"{spec.table_name}.{column_name}: no parseable dates"))

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _check_kpi_sanity(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    skipped_checks: list[dict[str, Any]] = []
    checks = 0

    def _resolve_alias(columns: set[str], candidates: tuple[str, ...]) -> str | None:
        return next((candidate for candidate in candidates if candidate in columns), None)

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        columns = set(_get_columns(conn, spec.table_name, connector=connector))
        quoted_table = _quote_ident(spec.table_name)
        sanity_columns = _KPI_SANITY_COLUMNS.get(spec.table_name, {})
        revenue_column = _resolve_alias(columns, sanity_columns.get("revenue", ()))
        cogs_column = _resolve_alias(columns, sanity_columns.get("cogs", ()))

        if sanity_columns.get("revenue") and revenue_column is None:
            skipped_checks.append(
                _coverage_gap(
                    check="kpi_sanity_negative_revenue",
                    table=spec.table_name,
                    reason=(
                        "Bỏ qua kiểm tra doanh thu âm vì bảng này không có cột doanh thu phù hợp "
                        f"({', '.join(sanity_columns['revenue'])})."
                    ),
                )
            )
        elif revenue_column is not None:
            checks += 1
            sql = f"SELECT COUNT(*) AS issue_count FROM {quoted_table} WHERE {_quote_ident(revenue_column)} < 0"
            row = conn.execute(sql).fetchone()
            issue_count = int(_row_to_value(row, "issue_count") or 0)
            if issue_count > 0:
                findings.append(
                    {
                        "check": "negative_revenue",
                        "table": spec.table_name,
                        "severity": "critical",
                        "message": f"Table '{spec.table_name}' has {issue_count} rows with negative revenue",
                        "count": issue_count,
                    }
                )
            evidence.append(_evidence(sql, f"{spec.table_name}.{revenue_column}: {issue_count} negative revenue rows"))

        if sanity_columns.get("cogs") and cogs_column is None and revenue_column is not None:
            skipped_checks.append(
                _coverage_gap(
                    check="kpi_sanity_cogs_gt_revenue",
                    table=spec.table_name,
                    reason=(
                        "Bỏ qua kiểm tra giá vốn lớn hơn doanh thu vì bảng này không có cột giá vốn phù hợp "
                        f"({', '.join(sanity_columns['cogs'])})."
                    ),
                )
            )
        elif revenue_column is not None and cogs_column is not None:
            checks += 1
            sql = (
                f"SELECT COUNT(*) AS issue_count FROM {quoted_table} "
                f"WHERE {_quote_ident(revenue_column)} IS NOT NULL "
                f"AND {_quote_ident(cogs_column)} IS NOT NULL "
                f"AND {_quote_ident(cogs_column)} > {_quote_ident(revenue_column)}"
            )
            row = conn.execute(sql).fetchone()
            issue_count = int(_row_to_value(row, "issue_count") or 0)
            if issue_count > 0:
                findings.append(
                    {
                        "check": "cogs_gt_revenue",
                        "table": spec.table_name,
                        "severity": "warning",
                        "message": f"Table '{spec.table_name}' has {issue_count} rows where COGS exceeds revenue",
                        "count": issue_count,
                    }
                )
            evidence.append(_evidence(sql, f"{spec.table_name}.{cogs_column}: {issue_count} COGS > revenue rows"))

        for quantity_column in ("qty", "quantity", "actual_qty", "planned_qty"):
            if quantity_column not in columns:
                continue
            checks += 1
            sql = (
                f"SELECT COUNT(*) AS issue_count FROM {quoted_table} "
                f"WHERE {_quote_ident(quantity_column)} IS NOT NULL AND {_quote_ident(quantity_column)} <= 0"
            )
            row = conn.execute(sql).fetchone()
            issue_count = int(_row_to_value(row, "issue_count") or 0)
            if issue_count > 0:
                findings.append(
                    {
                        "check": "non_positive_quantity",
                        "table": spec.table_name,
                        "column": quantity_column,
                        "severity": "warning",
                        "message": f"Column '{spec.table_name}.{quantity_column}' has {issue_count} non-positive rows",
                        "count": issue_count,
                    }
                )
            evidence.append(_evidence(sql, f"{spec.table_name}.{quantity_column}: {issue_count} non-positive rows"))

    return {"findings": findings, "evidence": evidence, "checks": checks, "skipped_checks": skipped_checks}


def _check_mechanical_sanity(conn: Any, specs: tuple[ImportTableSpec, ...], *, connector: str) -> dict[str, Any]:
    """Mechanical/manufacturing-specific sanity checks used by the pilot template."""
    del specs
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    checks = 0

    def _columns(table: str) -> set[str]:
        if not _table_exists(conn, table, connector=connector):
            return set()
        return set(_get_columns(conn, table, connector=connector))

    columns = _columns("fact_downtime")
    if {"reason_desc", "reason_code"}.intersection(columns):
        checks += 1
        reason_exprs = []
        if "reason_desc" in columns:
            reason_exprs.append(f"TRIM(COALESCE({_quote_ident('reason_desc')}, '')) = ''")
        if "reason_code" in columns:
            reason_exprs.append(f"TRIM(COALESCE({_quote_ident('reason_code')}, '')) = ''")
        sql = f"SELECT COUNT(*) AS issue_count FROM {_quote_ident('fact_downtime')} WHERE {' AND '.join(reason_exprs)}"
        row = conn.execute(sql).fetchone()
        issue_count = int(_row_to_value(row, "issue_count") or 0)
        if issue_count > 0:
            findings.append(
                {
                    "check": "missing_downtime_reason",
                    "table": "fact_downtime",
                    "severity": "warning",
                    "count": issue_count,
                }
            )
        evidence.append(_evidence(sql, f"fact_downtime: {issue_count} rows missing downtime reason"))

    columns = _columns("fact_production_run")
    if {"actual_qty", "defect_qty"}.issubset(columns):
        checks += 1
        sql = (
            f"SELECT COUNT(*) AS issue_count FROM {_quote_ident('fact_production_run')} "
            f"WHERE {_quote_ident('actual_qty')} IS NOT NULL "
            f"AND {_quote_ident('defect_qty')} IS NOT NULL "
            f"AND {_quote_ident('defect_qty')} > {_quote_ident('actual_qty')}"
        )
        row = conn.execute(sql).fetchone()
        issue_count = int(_row_to_value(row, "issue_count") or 0)
        if issue_count > 0:
            findings.append(
                {
                    "check": "defect_exceeds_output",
                    "table": "fact_production_run",
                    "severity": "critical",
                    "count": issue_count,
                }
            )
        evidence.append(_evidence(sql, f"fact_production_run: {issue_count} rows defect_qty > actual_qty"))

    columns = _columns("fact_inventory_on_hand")
    inventory_candidates = [column for column in ("qty_on_hand", "qty_wip", "qty_reserved") if column in columns]
    for column in inventory_candidates:
        checks += 1
        sql = (
            f"SELECT COUNT(*) AS issue_count FROM {_quote_ident('fact_inventory_on_hand')} "
            f"WHERE {_quote_ident(column)} IS NOT NULL AND {_quote_ident(column)} < 0"
        )
        row = conn.execute(sql).fetchone()
        issue_count = int(_row_to_value(row, "issue_count") or 0)
        if issue_count > 0:
            findings.append(
                {
                    "check": "negative_inventory",
                    "table": "fact_inventory_on_hand",
                    "column": column,
                    "severity": "critical",
                    "count": issue_count,
                }
            )
        evidence.append(_evidence(sql, f"fact_inventory_on_hand.{column}: {issue_count} negative rows"))

    columns = _columns("fact_invoice")
    if {"paid_amount", "gross_amount"}.issubset(columns):
        checks += 1
        sql = (
            f"SELECT COUNT(*) AS issue_count FROM {_quote_ident('fact_invoice')} "
            f"WHERE {_quote_ident('paid_amount')} IS NOT NULL "
            f"AND {_quote_ident('gross_amount')} IS NOT NULL "
            f"AND {_quote_ident('paid_amount')} > {_quote_ident('gross_amount')}"
        )
        row = conn.execute(sql).fetchone()
        issue_count = int(_row_to_value(row, "issue_count") or 0)
        if issue_count > 0:
            findings.append(
                {
                    "check": "paid_exceeds_gross",
                    "table": "fact_invoice",
                    "severity": "warning",
                    "count": issue_count,
                }
            )
        evidence.append(_evidence(sql, f"fact_invoice: {issue_count} rows paid_amount > gross_amount"))

    return {"findings": findings, "evidence": evidence, "checks": checks}


def _health_score(*, severity_counts: dict[str, int], checks_run: int, skipped_checks: int) -> int:
    if checks_run <= 0:
        return 0
    score = 100
    score -= int(severity_counts.get("critical") or 0) * 14
    score -= int(severity_counts.get("warning") or 0) * 5
    score -= int(skipped_checks or 0) * 3
    return max(0, min(100, score))


def _readiness_status(*, severity_counts: dict[str, int], checks_run: int, skipped_checks: int) -> str:
    if checks_run <= 0:
        return "insufficient_data"
    if int(severity_counts.get("critical") or 0) > 0:
        return "needs_fix"
    if int(severity_counts.get("warning") or 0) > 0 or skipped_checks > 0:
        return "usable_with_warnings"
    return "ready"


def _recommended_actions(findings: list[dict[str, Any]], *, checks_run: int, skipped_checks: list[dict[str, Any]]) -> list[str]:
    actions: list[str] = []
    seen: set[str] = set()
    for finding in findings:
        action = str(finding.get("suggested_fix_vi") or "").strip()
        if not action or action in seen:
            continue
        seen.add(action)
        actions.append(action)
        if len(actions) >= 5:
            break
    if checks_run <= 0:
        actions.append("Import dữ liệu cho workspace rồi chạy lại Data Health để ORCA có cơ sở kiểm tra.")
    elif skipped_checks:
        actions.append("Rà soát các bảng/cột bị thiếu trong coverage gap trước khi coi báo cáo này là đầy đủ.")
    if not actions:
        actions.append("Không có hành động bắt buộc. Có thể bắt đầu hỏi KPI và theo dõi kết quả.")
    return actions


def _impacted_questions(template_slug: str, findings: list[dict[str, Any]]) -> list[str]:
    tables = {str(finding.get("table") or "") for finding in findings}
    impacted: list[str] = []
    if template_slug == "mechanical_manufacturing":
        if {"fact_production_run", "fact_downtime", "dim_machine"} & tables:
            impacted.append("OEE, sản lượng, downtime theo máy/nguyên nhân")
        if {"fact_inventory_on_hand", "dim_product", "dim_bom"} & tables:
            impacted.append("Tồn kho, WIP, vật tư/sản phẩm")
        if {"fact_sales_order", "fact_invoice", "fact_ar_aging", "dim_customer"} & tables:
            impacted.append("Doanh thu, đơn hàng, công nợ khách hàng")
    else:
        if any(table.startswith("fact_") for table in tables):
            impacted.append("Các KPI tổng hợp dựa trên bảng giao dịch đang có cảnh báo")
        if any(table.startswith("dim_") for table in tables):
            impacted.append("Các phân tích theo master data có thể bị lệch nhóm")
    return impacted[:5]


def run_data_quality_checks(
    *,
    db_path: str | None = None,
    tenant_id: str | None = None,
    template_slug: str | None = None,
) -> dict[str, Any]:
    """Run deterministic data-quality checks for one tenant dataset."""

    resolved_tenant = _resolved_tenant_id(tenant_id)
    resolved_template = _resolved_template_slug(resolved_tenant, template_slug)
    specs = build_import_table_specs(resolved_template)
    connector = "postgres" if _is_postgres() else "sqlite"

    if connector == "postgres":
        context_manager = _connect_postgres(resolved_tenant)
    else:
        context_manager = _connect_sqlite(_resolved_sqlite_db_path(resolved_tenant, db_path))

    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    skipped_checks: list[dict[str, Any]] = []
    checks_run = 0
    tables_checked = 0
    non_empty_tables = 0

    if connector == "postgres":
        with context_manager as conn:
            for runner in (
                _check_row_counts,
                _check_null_rates,
                _check_fk_orphans,
                _check_duplicates,
                _check_date_ranges,
                _check_kpi_sanity,
                _check_mechanical_sanity,
            ):
                payload = runner(conn, specs, connector=connector)
                findings.extend(payload["findings"])
                evidence.extend(payload["evidence"])
                checks_run += int(payload["checks"] or 0)
                skipped_checks.extend(payload.get("skipped_checks", []))
                if runner is _check_row_counts:
                    tables_checked = int(payload.get("tables_checked") or 0)
                    non_empty_tables = int(payload.get("non_empty_tables") or 0)
    else:
        conn = context_manager
        try:
            for runner in (
                _check_row_counts,
                _check_null_rates,
                _check_fk_orphans,
                _check_duplicates,
                _check_date_ranges,
                _check_kpi_sanity,
                _check_mechanical_sanity,
            ):
                payload = runner(conn, specs, connector=connector)
                findings.extend(payload["findings"])
                evidence.extend(payload["evidence"])
                checks_run += int(payload["checks"] or 0)
                skipped_checks.extend(payload.get("skipped_checks", []))
                if runner is _check_row_counts:
                    tables_checked = int(payload.get("tables_checked") or 0)
                    non_empty_tables = int(payload.get("non_empty_tables") or 0)
        finally:
            conn.close()

    if tables_checked > 0 and non_empty_tables == 0:
        findings = [finding for finding in findings if str(finding.get("check") or "") != "row_count"]
        checks_run = 0

    findings = [_localize_finding(finding) for finding in findings]
    severity_counts = {
        "critical": sum(1 for finding in findings if str(finding.get("severity") or "") == "critical"),
        "warning": sum(1 for finding in findings if str(finding.get("severity") or "") != "critical"),
    }
    issues_found = len(findings)
    skipped_count = len(skipped_checks)
    coverage_status = "insufficient_data" if checks_run <= 0 else ("partial" if skipped_count > 0 else "complete")
    health_score = _health_score(severity_counts=severity_counts, checks_run=checks_run, skipped_checks=skipped_count)
    readiness_status = _readiness_status(
        severity_counts=severity_counts,
        checks_run=checks_run,
        skipped_checks=skipped_count,
    )
    if checks_run <= 0:
        summary = (
            "Chưa đủ dữ liệu để kiểm tra. "
            "ORCA chưa tìm thấy đủ bảng/cột dữ liệu để chạy các quy tắc Data Health cho workspace này."
        )
    else:
        summary = (
            f"Đã kiểm tra {checks_run} quy tắc dữ liệu. "
            f"Điểm sức khỏe dữ liệu {health_score}/100 — {_READINESS_LABELS[readiness_status]}. "
            f"Phát hiện {issues_found} vấn đề ({severity_counts['critical']} nghiêm trọng, {severity_counts['warning']} cảnh báo)."
        )
        if skipped_count > 0:
            summary += f" Bỏ qua {skipped_count} kiểm tra do thiếu bảng/cột nên coverage chưa đầy đủ."

    return {
        "findings": findings,
        "evidence": evidence,
        "summary": summary,
        "checks_run": checks_run,
        "issues_found": issues_found,
        "severity_counts": severity_counts,
        "health_score": health_score,
        "readiness_status": readiness_status,
        "readiness_label": _READINESS_LABELS[readiness_status],
        "coverage_status": coverage_status,
        "coverage_label": _COVERAGE_LABELS[coverage_status],
        "skipped_checks": skipped_checks,
        "recommended_actions": _recommended_actions(findings, checks_run=checks_run, skipped_checks=skipped_checks),
        "impacted_questions": _impacted_questions(resolved_template, findings),
        "template": resolved_template,
        "tenant_id": resolved_tenant,
        "connector": connector,
    }


def _artifact_payload(results: dict[str, Any]) -> dict[str, Any]:
    artifact_evidence = [
        {
            "source_type": "sql",
            "source_ref": item.get("sql", ""),
            "citation": item.get("description", ""),
            "confidence": 1.0,
        }
        for item in results.get("evidence", [])
    ]
    lineage = {
        "query_id": f"dq_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "semantic_version": CACHE_KEY_VERSION,
        "dataset_version": results.get("template", ""),
        "cache_key": CACHE_KEY_VERSION,
        "prompt_version": "deterministic-v2",
    }
    content = {
        "health_score": int(results.get("health_score") or 0),
        "readiness_status": results.get("readiness_status", ""),
        "readiness_label": results.get("readiness_label", ""),
        "findings": [finding.get("message_vi") or finding.get("message", "") for finding in results.get("findings", [])],
        "detailed_findings": results.get("findings", []),
        "checks_run": int(results.get("checks_run") or 0),
        "issues_found": int(results.get("issues_found") or 0),
        "severity_counts": results.get("severity_counts", {}),
        "coverage_status": results.get("coverage_status", ""),
        "coverage_label": results.get("coverage_label", ""),
        "skipped_checks": results.get("skipped_checks", []),
        "recommended_actions": results.get("recommended_actions", []),
        "impacted_questions": results.get("impacted_questions", []),
        "template": results.get("template", ""),
        "connector": results.get("connector", ""),
    }
    return {
        "title": f"Data Health Report — {results.get('template', 'workspace')}",
        "summary": str(results.get("summary") or "").strip(),
        "content_json": content,
        "generated_by_capability": "orca.data.quality",
        "model": "deterministic",
        "prompt_version": "deterministic-v2",
        "evidence": artifact_evidence,
        "lineage": lineage,
    }


def run_and_create_artifact(
    *,
    db_path: str | None = None,
    tenant_id: str | None = None,
    template_slug: str | None = None,
    artifact_id: str | None = None,
) -> dict[str, Any]:
    """Run checks and create or update the corresponding artifact."""

    resolved_tenant = _resolved_tenant_id(tenant_id)
    try:
        results = run_data_quality_checks(
            db_path=db_path,
            tenant_id=resolved_tenant,
            template_slug=template_slug,
        )
        payload = _artifact_payload(results)

        if artifact_id:
            artifact = update_artifact(
                artifact_id,
                tenant_id=resolved_tenant,
                title=payload["title"],
                status="saved",
                summary=payload["summary"],
                content_json=payload["content_json"],
                generated_by_capability=payload["generated_by_capability"],
                model=payload["model"],
                prompt_version=payload["prompt_version"],
                evidence=payload["evidence"],
                lineage=payload["lineage"],
            )
            if artifact is None:
                raise RuntimeError(f"Pending data health artifact not found: {artifact_id}")
        else:
            artifact = create_artifact(
                type="data_health",
                tenant_id=resolved_tenant,
                created_by="agent:data_quality",
                status="saved",
                **payload,
            )

        try:
            from proof_counters import data_issues_found

            data_issues_found(int(results.get("issues_found") or 0))
        except Exception:
            pass

        return artifact.to_dict()
    except Exception as exc:
        if artifact_id:
            update_artifact(
                artifact_id,
                tenant_id=resolved_tenant,
                status="failed",
                summary=f"Data quality scan failed: {exc}",
                content_json={"error": str(exc)},
                generated_by_capability="orca.data.quality",
                model="deterministic",
                prompt_version="deterministic-v2",
                evidence=[],
                lineage={
                    "query_id": f"dq_fail_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
                    "semantic_version": CACHE_KEY_VERSION,
                    "dataset_version": _resolved_template_slug(resolved_tenant, template_slug),
                    "cache_key": CACHE_KEY_VERSION,
                    "prompt_version": "deterministic-v2",
                },
            )
        raise
