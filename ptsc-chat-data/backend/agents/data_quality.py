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

from artifact_store import create_artifact, get_artifact, list_artifacts, update_artifact
from cache import CACHE_KEY_VERSION
from config import settings
from data_batch_store import get_latest_committed_batch
from data_issue import DataIssue, mask_sample_values, severity_for, stable_issue_id
from import_specs import ImportTableSpec, build_import_table_specs
from metric_registry import load_effective_metric_records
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


def _metric_context_for_tables(template_slug: str, tables: list[str] | tuple[str, ...]) -> tuple[tuple[str, ...], str | None]:
    resolved_tables = {str(table or "").strip() for table in tables if str(table or "").strip()}
    if not resolved_tables:
        return (), None

    metric_ids: list[str] = []
    owners: list[str] = []
    for record in load_effective_metric_records(template_name=template_slug):
        source_tables = {
            str(item).strip()
            for item in (record.get("source_tables") or [])
            if str(item).strip()
        }
        if not (source_tables & resolved_tables):
            continue
        metric_id = str(record.get("name") or "").strip()
        if metric_id:
            metric_ids.append(metric_id)
        owner = str(record.get("owner") or "").strip()
        if owner:
            owners.append(owner)

    unique_metric_ids = tuple(sorted(set(metric_ids)))
    unique_owners = sorted(set(owners))
    return unique_metric_ids, unique_owners[0] if len(unique_owners) == 1 else None


def _issue_evidence_for_finding(
    finding: dict[str, Any],
    evidence: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    table = str(finding.get("table") or "").strip()
    column = str(finding.get("column") or "").strip()
    matches: list[dict[str, Any]] = []
    for item in evidence:
        description = str(item.get("description") or "")
        if table and table not in description:
            continue
        if column and f".{column}" not in description and column not in description:
            continue
        matches.append(
            {
                "sql": str(item.get("sql") or ""),
                "description": description,
            }
        )
        if len(matches) >= 3:
            break
    if matches:
        return tuple(matches)
    return (
        {
            "sql": "",
            "description": str(finding.get("message_vi") or finding.get("message") or ""),
        },
    )


def _finding_impacted_payload(
    finding: dict[str, Any],
    table_row_counts: dict[str, int],
) -> tuple[int, float]:
    table = str(finding.get("table") or "").strip()
    total_rows = max(int(table_row_counts.get(table) or 0), 0)
    issue_count = int(finding.get("count") or finding.get("issue_count") or 0)
    check = str(finding.get("check") or "").strip()

    if issue_count <= 0 and check == "null_rate":
        issue_count = int(round(total_rows * (float(finding.get("null_rate") or 0.0) / 100.0)))

    if check == "row_count" and total_rows == 0:
        return 0, 100.0
    if check == "null_rate":
        return issue_count, round(float(finding.get("null_rate") or 0.0), 2)
    if total_rows > 0 and issue_count > 0:
        return issue_count, round((issue_count / total_rows) * 100.0, 2)
    return issue_count, 0.0


def _likely_cause_for_finding(finding: dict[str, Any]) -> str:
    check = str(finding.get("check") or "").strip()
    column = str(finding.get("column") or "").strip()
    table = str(finding.get("table") or "").strip()
    if check == "row_count":
        return f"Bảng {table} chưa được nạp dữ liệu hoặc batch gần nhất không chứa phần dữ liệu này."
    if check == "null_rate":
        return f"Cột {table}.{column} đang thiếu dữ liệu từ file nguồn hoặc mapping import chưa đúng."
    if check == "fk_orphan":
        parent = str(finding.get("parent_table") or "").strip()
        return f"Mã tham chiếu ở {table}.{column} chưa có bản ghi tương ứng trong {parent}."
    if check == "duplicate_business_key":
        return "Nguồn dữ liệu đang có bản ghi trùng khóa nghiệp vụ hoặc batch nạp bị lặp."
    if check == "future_date":
        return f"Cột ngày {table}.{column} có thể bị sai định dạng hoặc sai kỳ báo cáo."
    if check == "negative_revenue":
        return "Dữ liệu đang chứa doanh thu âm, thường do hoàn trả, bút toán điều chỉnh hoặc map nhầm cột tiền."
    if check == "cogs_gt_revenue":
        return "Giá vốn đang lớn hơn doanh thu trên cùng dòng, cần rà soát đơn giá, chiết khấu hoặc nghiệp vụ bán lỗ."
    if check == "non_positive_quantity":
        return f"Cột {table}.{column} có số lượng bất thường do trả hàng, hủy đơn hoặc lỗi nhập liệu."
    if check == "missing_downtime_reason":
        return "Batch downtime thiếu mã/lý do dừng máy nên ORCA không thể phân nhóm nguyên nhân đầy đủ."
    if check == "defect_exceeds_output":
        return "Số lỗi lớn hơn sản lượng thực tế, thường do nhầm cột actual_qty/defect_qty hoặc đơn vị đo."
    if check == "negative_inventory":
        return "Snapshot tồn kho/WIP đang âm, thường do điều chỉnh kho hoặc map nhầm dấu giá trị."
    if check == "paid_exceeds_gross":
        return "Số tiền đã thu lớn hơn gross_amount, cần đối chiếu VAT, chiết khấu và trạng thái hóa đơn."
    return "Batch dữ liệu hiện tại có bất thường cần được rà soát lại tại file nguồn hoặc mapping import."


def _remediation_steps_for_finding(finding: dict[str, Any]) -> tuple[str, ...]:
    fix = str(finding.get("suggested_fix_vi") or "").strip()
    steps = [step.strip(" .") for step in fix.split(" hoặc ") if step.strip()]
    if steps:
        return tuple(step if step.endswith(".") else f"{step}." for step in steps[:3])
    return (
        "Rà soát file nguồn cho khu vực dữ liệu bị lỗi.",
        "Sửa master data hoặc mapping import tương ứng.",
        "Upload batch sửa và chạy lại kiểm tra.",
    )


def _finding_to_issue(
    *,
    finding: dict[str, Any],
    results: dict[str, Any],
    source_batch_id: str | None,
    checked_at: str,
) -> DataIssue:
    table = str(finding.get("table") or "").strip()
    column = str(finding.get("column") or "").strip() or None
    check = str(finding.get("check") or "").strip()
    impacted_count, impacted_pct = _finding_impacted_payload(
        finding,
        results.get("table_row_counts") or {},
    )
    scope_kind = "fact" if table.startswith("fact_") else "dimension"
    affected_kpis, owner = _metric_context_for_tables(str(results.get("template") or ""), [table])
    issue_id = stable_issue_id("data_quality", results.get("template"), table, column or "", check, finding.get("parent_table") or "")
    actions = (
        {"type": "download_rows", "table": table, "check": check},
        {"type": "recheck", "issue_id": issue_id},
    )
    return DataIssue(
        id=issue_id,
        title=str(finding.get("message_vi") or finding.get("message") or "Phát hiện bất thường dữ liệu."),
        severity=severity_for(impacted_pct, scope_kind),
        scope={
            "table": table or None,
            "field": column,
            "period": None,
            "entity": None,
        },
        impacted={"count": impacted_count, "pct": impacted_pct},
        sample_values=(),
        affected_kpis=affected_kpis,
        business_impact=None,
        likely_cause=_likely_cause_for_finding(finding),
        remediation_steps=_remediation_steps_for_finding(finding),
        actions=actions,
        owner=owner,
        status="open",
        source_batch_id=source_batch_id,
        created_at=checked_at,
        resolved_at=None,
        evidence=_issue_evidence_for_finding(finding, list(results.get("evidence") or [])),
    )


def _table_row_label(table_name: str) -> str:
    mapping = {
        "fact_sales_order": "đơn hàng",
        "fact_invoice": "hóa đơn",
        "fact_ar_aging": "dòng công nợ",
        "fact_production_run": "lệnh sản xuất",
        "fact_downtime": "sự cố dừng máy",
        "fact_inventory_on_hand": "snapshot tồn kho",
        "fact_project_finance": "dòng tài chính dự án",
    }
    return mapping.get(table_name, "dòng dữ liệu")


def _master_label(table_name: str) -> str:
    mapping = {
        "dim_product": "product master",
        "dim_customer": "customer master",
        "dim_machine": "machine master",
        "dim_project": "project master",
        "dim_warehouse": "warehouse master",
        "dim_property": "property master",
    }
    return mapping.get(table_name, table_name)


def _import_drop_issue(
    *,
    drop_item: dict[str, Any],
    template_slug: str,
    source_batch_id: str | None,
    row_counts: dict[str, Any],
    checked_at: str,
) -> DataIssue:
    table = str(drop_item.get("sheet") or "").strip()
    fk_column = str(drop_item.get("fk_column") or "").strip()
    target_table = str(drop_item.get("target_table") or "").strip()
    dropped_count = int(drop_item.get("count") or 0)
    imported_rows = int((row_counts or {}).get(table) or 0)
    denominator = max(imported_rows + dropped_count, 1)
    impacted_pct = round((dropped_count / denominator) * 100.0, 2)
    affected_kpis, owner = _metric_context_for_tables(template_slug, [table, target_table])
    issue_id = stable_issue_id("import_drop", template_slug, table, fk_column, target_table)
    row_label = _table_row_label(table)
    master_label = _master_label(target_table)
    sample_values = mask_sample_values(list(drop_item.get("sample_values") or []))
    sample_hint = f" ({', '.join(sample_values[:3])})" if sample_values else ""
    return DataIssue(
        id=issue_id,
        title=(
            f"{dropped_count} {row_label} chưa vào được báo cáo vì thiếu mã tham chiếu trong "
            f"{master_label}{sample_hint}."
        ),
        severity=severity_for(impacted_pct, "fact" if table.startswith("fact_") else "dimension"),
        scope={
            "table": table or None,
            "field": fk_column or None,
            "period": None,
            "entity": None,
        },
        impacted={"count": dropped_count, "pct": impacted_pct},
        sample_values=sample_values,
        affected_kpis=affected_kpis,
        business_impact=None,
        likely_cause=(
            f"Mã ở cột {fk_column} chưa có bản ghi tương ứng trong {master_label} "
            "hoặc file nguồn đang dùng mã không khớp với master data."
        ),
        remediation_steps=(
            "Tải danh sách mã đang bị loại khỏi batch.",
            f"Bổ sung hoặc chuẩn hóa {master_label}.",
            "Upload batch sửa rồi chạy lại kiểm tra.",
        ),
        actions=(
            {"type": "download_rows", "table": table, "fk_column": fk_column},
            {"type": "open_mapping", "table": target_table},
            {"type": "recheck", "issue_id": issue_id},
        ),
        owner=owner,
        status="open",
        source_batch_id=source_batch_id,
        created_at=checked_at,
        resolved_at=None,
        evidence=(
            {
                "sql": "",
                "description": (
                    f"Batch {source_batch_id or '-'} đã loại {dropped_count} dòng ở {table} vì "
                    f"{fk_column} không khớp {target_table}."
                ),
            },
        ),
    )


def _latest_saved_data_health_artifact(
    tenant_id: str,
    *,
    exclude_artifact_id: str | None = None,
) -> Any | None:
    for item in list_artifacts(type="data_health", tenant_id=tenant_id):
        artifact_id = str(item.get("id") or "").strip()
        if not artifact_id or artifact_id == str(exclude_artifact_id or "").strip():
            continue
        artifact = get_artifact(artifact_id, tenant_id=tenant_id)
        if artifact is None:
            continue
        if str(artifact.status or "").strip() not in {"saved", "pending"}:
            continue
        return artifact
    return None


def _compose_data_issues(
    *,
    results: dict[str, Any],
    import_context: dict[str, Any] | None,
    previous_artifact: Any | None,
    checked_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    latest_batch = get_latest_committed_batch(str(results.get("tenant_id") or ""))
    source_batch_id = str(
        (import_context or {}).get("source_batch_id")
        or (latest_batch or {}).get("batch_id")
        or ""
    ).strip() or None
    row_counts = dict((import_context or {}).get("row_counts") or (latest_batch or {}).get("row_counts") or {})

    current_issue_models = [
        _finding_to_issue(
            finding=finding,
            results=results,
            source_batch_id=source_batch_id,
            checked_at=checked_at,
        )
        for finding in (results.get("findings") or [])
    ]
    for item in list((import_context or {}).get("dropped_rows") or []):
        current_issue_models.append(
            _import_drop_issue(
                drop_item=item,
                template_slug=str(results.get("template") or ""),
                source_batch_id=source_batch_id,
                row_counts=row_counts,
                checked_at=checked_at,
            )
        )

    previous_current = {
        str(item.get("id") or ""): dict(item)
        for item in list((getattr(previous_artifact, "content", None) or {}).get("data_issues") or [])
        if str(item.get("id") or "").strip()
    }

    current_issues: list[dict[str, Any]] = []
    current_ids: set[str] = set()
    for issue in current_issue_models:
        payload = issue.to_dict()
        previous = previous_current.get(issue.id)
        if previous:
            payload["created_at"] = str(previous.get("created_at") or checked_at)
        current_issues.append(payload)
        current_ids.add(issue.id)

    resolved_issues: list[dict[str, Any]] = []
    for issue_id, previous in previous_current.items():
        if issue_id in current_ids:
            continue
        resolved = dict(previous)
        resolved["status"] = "resolved"
        resolved["resolved_at"] = checked_at
        resolved_issues.append(resolved)

    severity_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    current_issues.sort(key=lambda item: (severity_rank.get(str(item.get("severity") or ""), 99), str(item.get("title") or "")))
    resolved_issues.sort(key=lambda item: (severity_rank.get(str(item.get("severity") or ""), 99), str(item.get("title") or "")))
    return current_issues, resolved_issues, source_batch_id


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
    table_row_counts: dict[str, int] = {}
    checks = 0

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        checks += 1
        sql = f"SELECT COUNT(*) AS cnt FROM {_quote_ident(spec.table_name)}"
        row = conn.execute(sql).fetchone()
        count = int(_row_to_value(row, "cnt") or 0)
        table_row_counts[spec.table_name] = count
        if count == 0:
            findings.append(
                {
                    "check": "row_count",
                    "table": spec.table_name,
                    "severity": "warning",
                    "message": f"Table '{spec.table_name}' is empty (0 rows)",
                }
            )
        evidence.append(_evidence(sql, f"{spec.table_name}: {count} rows"))

    return {"findings": findings, "evidence": evidence, "checks": checks, "table_row_counts": table_row_counts}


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
    checks = 0

    for spec in specs:
        if not _table_exists(conn, spec.table_name, connector=connector):
            continue
        columns = set(_get_columns(conn, spec.table_name, connector=connector))
        quoted_table = _quote_ident(spec.table_name)

        if "revenue" in columns:
            checks += 1
            sql = f"SELECT COUNT(*) AS issue_count FROM {quoted_table} WHERE {_quote_ident('revenue')} < 0"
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
            evidence.append(_evidence(sql, f"{spec.table_name}: {issue_count} negative revenue rows"))

        if {"revenue", "cogs"}.issubset(columns):
            checks += 1
            sql = (
                f"SELECT COUNT(*) AS issue_count FROM {quoted_table} "
                f"WHERE {_quote_ident('revenue')} IS NOT NULL "
                f"AND {_quote_ident('cogs')} IS NOT NULL "
                f"AND {_quote_ident('cogs')} > {_quote_ident('revenue')}"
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
            evidence.append(_evidence(sql, f"{spec.table_name}: {issue_count} COGS > revenue rows"))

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

    return {"findings": findings, "evidence": evidence, "checks": checks}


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


def _health_score(*, severity_counts: dict[str, int], checks_run: int) -> int:
    if checks_run <= 0:
        return 0
    score = 100
    score -= int(severity_counts.get("critical") or 0) * 14
    score -= int(severity_counts.get("warning") or 0) * 5
    return max(0, min(100, score))


def _readiness_status(*, severity_counts: dict[str, int]) -> str:
    if int(severity_counts.get("critical") or 0) > 0:
        return "needs_fix"
    if int(severity_counts.get("warning") or 0) > 0:
        return "usable_with_warnings"
    return "ready"


def _recommended_actions(findings: list[dict[str, Any]]) -> list[str]:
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
    table_row_counts: dict[str, int] = {}
    checks_run = 0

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
                table_row_counts.update(payload.get("table_row_counts") or {})
                checks_run += int(payload["checks"] or 0)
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
                table_row_counts.update(payload.get("table_row_counts") or {})
                checks_run += int(payload["checks"] or 0)
        finally:
            conn.close()

    findings = [_localize_finding(finding) for finding in findings]
    severity_counts = {
        "critical": sum(1 for finding in findings if str(finding.get("severity") or "") == "critical"),
        "warning": sum(1 for finding in findings if str(finding.get("severity") or "") != "critical"),
    }
    issues_found = len(findings)
    health_score = _health_score(severity_counts=severity_counts, checks_run=checks_run)
    readiness_status = _readiness_status(severity_counts=severity_counts)
    summary = (
        f"Đã kiểm tra {checks_run} quy tắc dữ liệu. "
        f"Điểm sức khỏe dữ liệu {health_score}/100 — {_READINESS_LABELS[readiness_status]}. "
        f"Phát hiện {issues_found} vấn đề ({severity_counts['critical']} nghiêm trọng, {severity_counts['warning']} cảnh báo)."
    )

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
        "recommended_actions": _recommended_actions(findings),
        "impacted_questions": _impacted_questions(resolved_template, findings),
        "template": resolved_template,
        "tenant_id": resolved_tenant,
        "connector": connector,
        "table_row_counts": table_row_counts,
    }


def _artifact_payload(
    results: dict[str, Any],
    *,
    current_issues: list[dict[str, Any]],
    resolved_issues: list[dict[str, Any]],
    checked_at: str,
    source_batch_id: str | None,
    import_context: dict[str, Any] | None,
) -> dict[str, Any]:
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
        "recommended_actions": results.get("recommended_actions", []),
        "impacted_questions": results.get("impacted_questions", []),
        "template": results.get("template", ""),
        "connector": results.get("connector", ""),
        "data_issues": current_issues,
        "resolved_issues": resolved_issues,
        "checked_at": checked_at,
        "source_batch_id": source_batch_id,
        "import_context": import_context or {},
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
        previous_artifact = _latest_saved_data_health_artifact(resolved_tenant, exclude_artifact_id=artifact_id)
        pending_artifact = get_artifact(str(artifact_id or "").strip(), tenant_id=resolved_tenant) if artifact_id else None
        checked_at = datetime.now(timezone.utc).isoformat()
        latest_batch = get_latest_committed_batch(resolved_tenant)
        import_context = {}
        if pending_artifact and isinstance(pending_artifact.content, dict):
            import_context = dict(pending_artifact.content.get("import_context") or {})
        elif previous_artifact and isinstance(previous_artifact.content, dict):
            previous_content = dict(previous_artifact.content or {})
            if str(previous_content.get("source_batch_id") or "").strip() == str((latest_batch or {}).get("batch_id") or "").strip():
                import_context = dict(previous_content.get("import_context") or {})
        if latest_batch:
            import_context.setdefault("source_batch_id", latest_batch.get("batch_id"))
            import_context.setdefault("row_counts", latest_batch.get("row_counts") or {})

        results = run_data_quality_checks(
            db_path=db_path,
            tenant_id=resolved_tenant,
            template_slug=template_slug,
        )
        current_issues, resolved_issues, source_batch_id = _compose_data_issues(
            results=results,
            import_context=import_context,
            previous_artifact=previous_artifact,
            checked_at=checked_at,
        )
        payload = _artifact_payload(
            results,
            current_issues=current_issues,
            resolved_issues=resolved_issues,
            checked_at=checked_at,
            source_batch_id=source_batch_id,
            import_context=import_context,
        )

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
