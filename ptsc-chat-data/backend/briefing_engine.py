from __future__ import annotations

import asyncio
import logging
import math
import re
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from activation import TIER_FEATURES
from briefing_defaults import (
    DEFAULT_SECTIONS,
    DEFAULT_SEND_TIME,
    DEFAULT_TIMEZONE,
    METRIC_SPECS,
    default_metric_names_for_industry,
    render_sql,
    shift_window,
    stale_threshold_days_for_industry,
    window_for_data_as_of,
)
from briefing_store import BriefingStore
from config import settings
from llm import generate_text_sync
from notifications import _make_unsubscribe_url, _markdown_to_html, _render, _send_email
from observability import utcnow_iso
from operational_store import OperationalStore
from org_store import get_org, get_org_member, list_org_members
from routers._deps import _get_user_policy_sync
from sql_engine import _apply_row_level_filters, _execute_sql_query, _warn_if_heavy_leak
from units import metric_family_for_column
from workspace_dataset import resolve_workspace_db_path

logger = logging.getLogger(__name__)


class BriefingError(ValueError):
    pass


def _canonical_daily_briefing_slot(now: datetime) -> str:
    current = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)
    slot = current.replace(hour=0, minute=0, second=0, microsecond=0)
    return slot.isoformat().replace("+00:00", "Z")


def _parse_utc_timestamp(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    normalized = raw.replace("Z", "+00:00") if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class SnapshotMetric:
    name: str
    label: str
    value: float | int | None
    prior_value: float | int | None
    delta_pct: float | None
    data_as_of: str | None
    source_tables: list[str]
    target: float | None = None
    target_mode: str | None = None
    higher_is_better: bool | None = None
    row_count: int = 0
    contributing_count: int = 0


def _normalized_role(value: Any) -> str:
    return str(value or "").strip().lower()


def _is_admin_role(value: Any) -> bool:
    return _normalized_role(value) in {"admin", "owner"}


def _org_tier_features(org: dict[str, Any] | None) -> list[str]:
    tier = str((org or {}).get("tier") or "").strip().lower()
    return list(TIER_FEATURES.get(tier, []))


def _is_paid_org(org: dict[str, Any] | None) -> bool:
    tier = str((org or {}).get("tier") or "").strip().lower()
    return tier in TIER_FEATURES


def ensure_feature_available(*, org: dict[str, Any] | None) -> None:
    if not _is_paid_org(org):
        raise BriefingError("Briefings are available only for paid organizations.")


def default_sections() -> dict[str, bool]:
    return dict(DEFAULT_SECTIONS)


def validate_metric_names(metric_names: list[str]) -> list[str]:
    cleaned = [str(name).strip() for name in metric_names if str(name).strip()]
    if not cleaned:
        raise BriefingError("Select at least one KPI for the briefing.")
    unsupported = [name for name in cleaned if name not in METRIC_SPECS]
    if unsupported:
        raise BriefingError(f"Unsupported KPI selection: {', '.join(sorted(unsupported))}")
    return cleaned


def default_schedule_payload(*, org: dict[str, Any], owner_user_id: str, created_by: str) -> dict[str, Any]:
    industry = str(org.get("industry") or "heavy_industry")
    return {
        "org_id": str(org.get("org_id") or "default"),
        "owner_user_id": owner_user_id,
        "name": "ORCA Daily Brief",
        "frequency": "daily",
        "send_time": DEFAULT_SEND_TIME,
        "timezone": DEFAULT_TIMEZONE,
        "enabled": True,
        "kpi_set": default_metric_names_for_industry(industry),
        "sections": default_sections(),
        "recipients": [owner_user_id],
        "created_by": created_by,
    }


def resolve_allowed_recipient_ids(
    *,
    org: dict[str, Any],
    actor_user_id: str,
    actor_role: str,
    owner_user_id: str,
    requested_recipients: list[str] | None,
) -> list[str]:
    ensure_feature_available(org=org)
    tier = str(org.get("tier") or "").strip().lower()
    features = set(_org_tier_features(org))
    requested = [str(item).strip() for item in (requested_recipients or [owner_user_id]) if str(item).strip()]
    if not requested:
        requested = [owner_user_id]

    if actor_user_id != owner_user_id:
        raise BriefingError("Users can only manage their own briefing schedules.")

    if not _is_admin_role(actor_role):
        if requested != [owner_user_id]:
            raise BriefingError("Members can only send briefings to themselves.")
        return [owner_user_id]

    if "briefing_recipients" not in features:
        if requested != [owner_user_id]:
            raise BriefingError(f"Tier '{tier or 'starter'}' only supports self briefings.")
        return [owner_user_id]

    valid_members = {
        str(member.get("user_id") or "").strip()
        for member in list_org_members(str(org.get("org_id") or "default"))
        if str(member.get("user_id") or "").strip()
    }
    invalid = [user_id for user_id in requested if user_id not in valid_members]
    if invalid:
        raise BriefingError("External recipients are not allowed in MVP.")
    return sorted(dict.fromkeys(requested))


def enforce_schedule_count_limit(*, store: BriefingStore, org: dict[str, Any], owner_user_id: str) -> None:
    tier = str(org.get("tier") or "").strip().lower()
    if tier == "business":
        return
    total = store.count_owner_schedules(org_id=str(org.get("org_id") or "default"), owner_user_id=owner_user_id)
    if total >= 1:
        raise BriefingError(f"Tier '{tier or 'starter'}' allows only one briefing per user.")


def build_recipient_access_context(*, org_id: str, recipient_user_id: str) -> dict[str, Any]:
    member = get_org_member(org_id=org_id, user_id=recipient_user_id)
    if not member:
        raise BriefingError("Recipient must belong to the same organization.")
    role = str(member.get("role") or "")
    return {
        "user_id": recipient_user_id,
        "role": role,
        "department": "",
        "org_id": org_id,
        "rbac_enabled": bool(_normalized_role(role) not in {"admin", "trial"}),
        "policy": _get_user_policy_sync(recipient_user_id, role),
    }


def _format_value(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, float):
        if math.isfinite(value) and abs(value) < 1:
            return f"{value:.4f}"
        if math.isfinite(value) and float(value).is_integer():
            return f"{int(value):,}"
        return f"{value:,.2f}"
    return f"{value:,}"


def _format_metric_value(name: str | None, value: float | int | None) -> str:
    """Format a KPI value for the briefing table. Ratio/percentage metrics render as
    a percent — briefing KPI SQL emits 0–1 fractions, so without this they showed as
    "0.7500" while the chat surface showed "75%" (same KPI, two numbers). The ≤1.5
    guard mirrors units.py's ratio auto-scale so an already-0–100 value is not
    double-scaled. Currency/count formatting is unchanged. See
    docs/audit/durability-class-sweep-2026-07-02.md #7c."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        family = metric_family_for_column(str(name or ""))
        if family in {"ratio", "percentage"}:
            pct = value * 100 if abs(value) <= 1.5 else value
            return f"{pct:,.2f}%"
    return _format_value(value)


_CONTRIBUTING_COUNT_SQL = {
    "revenue_recognized": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_project_finance f "
        "JOIN dim_project ON dim_project.project_id = f.project_id "
        "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
        "AND f.revenue IS NOT NULL"
    ),
    "margin": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_project_finance f "
        "JOIN dim_project ON dim_project.project_id = f.project_id "
        "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
        "AND f.revenue IS NOT NULL AND f.cost IS NOT NULL"
    ),
    "billing_realization_rate": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_project_finance f "
        "JOIN dim_project ON dim_project.project_id = f.project_id "
        "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
        "AND f.revenue IS NOT NULL"
    ),
    "cpi": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_project_finance f "
        "WHERE f.date >= '{start_date}' AND f.date < '{end_date}' "
        "AND f.cost IS NOT NULL"
    ),
    "projects_high_risk": (
        "SELECT COUNT(DISTINCT dim_project.project_id) AS contributing_count "
        "FROM dim_project "
        "WHERE dim_project.start_date <= '{anchor_date}' "
        "AND (dim_project.end_date IS NULL OR dim_project.end_date >= '{anchor_date}')"
    ),
    "revenue_net": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_sales s "
        "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}' "
        "AND s.revenue IS NOT NULL"
    ),
    "gross_margin_pct": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_sales s "
        "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}' "
        "AND s.revenue IS NOT NULL AND s.cogs IS NOT NULL"
    ),
    "stockout_rate": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_inventory i "
        "WHERE i.snapshot_date >= '{start_date}' AND i.snapshot_date < '{end_date}'"
    ),
    "on_time_delivery_pct": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_delivery d "
        "WHERE d.delivered_at >= '{start_date}' AND d.delivered_at < '{end_date}' "
        "AND d.is_on_time IS NOT NULL"
    ),
    "aov": (
        "SELECT COUNT(DISTINCT s.order_id) AS contributing_count "
        "FROM fact_sales s "
        "WHERE s.order_date >= '{start_date}' AND s.order_date < '{end_date}' "
        "AND s.revenue IS NOT NULL"
    ),
    "units_sold": (
        "SELECT COUNT(DISTINCT s.sale_id) AS contributing_count "
        "FROM fact_sales s "
        "WHERE s.contract_date >= '{start_date}' AND s.contract_date < '{end_date}'"
    ),
    "sell_through_rate": "SELECT COUNT(*) AS contributing_count FROM dim_unit",
    "revpar": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_occupancy o "
        "WHERE o.date >= '{start_date}' AND o.date < '{end_date}' "
        "AND o.available_rooms > 0 AND o.room_revenue IS NOT NULL"
    ),
    "sss_growth": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_revenue r "
        "WHERE r.is_same_store = 1 "
        "AND r.period_date >= '{start_date}' AND r.period_date < '{end_date}' "
        "AND r.amount IS NOT NULL"
    ),
    "conversion_rate": (
        "SELECT COUNT(DISTINCT b.booking_id) AS contributing_count "
        "FROM fact_booking b "
        "WHERE b.booking_date >= '{start_date}' AND b.booking_date < '{end_date}' "
        "AND b.status IN ('confirmed', 'cancelled')"
    ),
    "oee": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_production_run r "
        "JOIN dim_machine m ON m.machine_id = r.machine_id "
        "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}' "
        "AND r.run_time_minutes > 0 "
        "AND m.capacity_per_hour > 0 "
        "AND r.actual_qty > 0 "
        "AND r.defect_qty IS NOT NULL "
        "AND r.downtime_minutes IS NOT NULL"
    ),
    "defect_rate": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_production_run r "
        "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}' "
        "AND r.actual_qty > 0 "
        "AND r.defect_qty IS NOT NULL"
    ),
    "production_yield": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_production_run r "
        "WHERE r.run_date >= '{start_date}' AND r.run_date < '{end_date}' "
        "AND r.actual_qty IS NOT NULL "
        "AND r.defect_qty IS NOT NULL"
    ),
    "sales_revenue": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_sales_order o "
        "WHERE o.status NOT IN ('cancelled', 'draft') "
        "AND o.order_date >= '{start_date}' AND o.order_date < '{end_date}' "
        "AND o.revenue IS NOT NULL"
    ),
    "ar_days_outstanding": (
        "SELECT COUNT(*) AS contributing_count "
        "FROM fact_ar_aging a "
        "WHERE a.outstanding_amount > 0 "
        "AND a.snapshot_date >= '{start_date}' AND a.snapshot_date < '{end_date}' "
        "AND a.days_outstanding IS NOT NULL"
    ),
}


def _render_contributing_count_sql(metric_name: str, payload: dict[str, Any]) -> str | None:
    template = _CONTRIBUTING_COUNT_SQL.get(metric_name)
    if not template:
        return None
    return render_sql(template, payload)


async def _fetch_scalar(
    db_path: str,
    sql: str,
    access_context: dict[str, Any],
    *,
    contributing_count_sql: str | None = None,
) -> tuple[float | int | None, int, int]:
    filtered_sql, _ = _apply_row_level_filters(sql, access_context)
    _warn_if_heavy_leak(filtered_sql)
    rows, _columns = await _execute_sql_query(db_path, filtered_sql)
    if not rows:
        return None, 0, 0
    first_row = rows[0]
    if not first_row:
        return None, len(rows), 0
    value = first_row.get("value")
    contributing_count = 0
    if contributing_count_sql:
        try:
            filtered_count_sql, _ = _apply_row_level_filters(contributing_count_sql, access_context)
            _warn_if_heavy_leak(filtered_count_sql)
            count_rows, _count_columns = await _execute_sql_query(db_path, filtered_count_sql)
            contributing_count = int(
                (count_rows[0].get("contributing_count") if count_rows and count_rows[0] else 0) or 0
            )
        except Exception as exc:
            # A drifted/invalid contributing-count query must never break the briefing
            # or falsely flag a metric-with-a-value as missing data. Degrade to the
            # value-query's row presence (>=1 here — we returned early on no rows).
            logger.warning("briefing contributing-count query failed (degrading to row presence): %s", exc)
            contributing_count = len(rows)
    return value, len(rows), contributing_count


async def _fetch_data_as_of(db_path: str, sql: str, access_context: dict[str, Any]) -> date | None:
    filtered_sql, _ = _apply_row_level_filters(sql, access_context)
    _warn_if_heavy_leak(filtered_sql)
    rows, _columns = await _execute_sql_query(db_path, filtered_sql)
    if not rows or rows[0].get("data_as_of") in {None, ""}:
        return None
    raw = str(rows[0]["data_as_of"]).strip()
    try:
        return date.fromisoformat(raw[:10])
    except Exception:
        return None


def _coerce_numeric(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return value
    try:
        parsed = float(value)
    except Exception:
        return None
    if parsed.is_integer():
        return int(parsed)
    return parsed


def _delta_pct(current: float | int | None, prior: float | int | None) -> float | None:
    if current is None or prior in {None, 0}:
        return None
    try:
        return round((float(current) - float(prior)) / abs(float(prior)), 4)
    except ZeroDivisionError:
        return None


async def build_metric_snapshot(
    *,
    metric_name: str,
    org: dict[str, Any],
    access_context: dict[str, Any],
) -> SnapshotMetric:
    spec = METRIC_SPECS.get(metric_name)
    if not spec:
        raise BriefingError(f"Unsupported briefing KPI: {metric_name}")
    org_id = str(org.get("org_id") or "default")
    db_path = resolve_workspace_db_path(str(settings.DB_PATH), org_id)  # type: ignore[name-defined]
    data_as_of = await _fetch_data_as_of(db_path, spec.data_as_of_sql, access_context)
    if data_as_of is None:
        return SnapshotMetric(
            name=spec.name,
            label=spec.label,
            value=None,
            prior_value=None,
            delta_pct=None,
            data_as_of=None,
            source_tables=list(spec.source_tables),
            target=spec.target,
            target_mode=spec.target_mode,
            higher_is_better=spec.higher_is_better,
            row_count=0,
        )

    start_date, end_date = window_for_data_as_of(data_as_of, spec.cadence)
    prior_start, prior_end = shift_window(start_date, end_date, spec.cadence)
    sql_payload = {
        "start_date": start_date,
        "end_date": end_date,
        "anchor_date": data_as_of,
        "comparison_start": prior_start,
        "comparison_end": prior_end,
    }
    current_value_sql = render_sql(spec.value_sql, sql_payload)
    current_value, row_count, contributing_count = await _fetch_scalar(
        db_path,
        current_value_sql,
        access_context,
        contributing_count_sql=_render_contributing_count_sql(spec.name, sql_payload),
    )
    prior_payload = {
        "start_date": prior_start,
        "end_date": prior_end,
        "anchor_date": prior_end - timedelta(days=1),
        "comparison_start": prior_start - (prior_end - prior_start),
        "comparison_end": prior_start,
    }
    prior_value, _prior_row_count, _prior_contributing_count = await _fetch_scalar(
        db_path,
        render_sql(spec.value_sql, prior_payload),
        access_context,
        contributing_count_sql=_render_contributing_count_sql(spec.name, prior_payload),
    )
    current_num = _coerce_numeric(current_value)
    prior_num = _coerce_numeric(prior_value)
    return SnapshotMetric(
        name=spec.name,
        label=spec.label,
        value=current_num,
        prior_value=prior_num,
        delta_pct=_delta_pct(current_num, prior_num),
        data_as_of=data_as_of.isoformat(),
        source_tables=list(spec.source_tables),
        target=spec.target,
        target_mode=spec.target_mode,
        higher_is_better=spec.higher_is_better,
        row_count=row_count,
        contributing_count=contributing_count,
    )


async def build_snapshot_bundle(
    *,
    org: dict[str, Any],
    access_context: dict[str, Any],
    metric_names: list[str],
) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for name in metric_names:
        item = await build_metric_snapshot(metric_name=name, org=org, access_context=access_context)
        snapshots.append(asdict(item))
    return snapshots


def detect_anomalies(
    *,
    snapshots: list[dict[str, Any]],
    stale_threshold_days: int,
) -> list[dict[str, Any]]:
    today = datetime.now(UTC).date()
    anomalies: list[dict[str, Any]] = []
    for item in snapshots:
        name = str(item.get("name") or "")
        label = str(item.get("label") or name)
        value = item.get("value")
        delta_pct = item.get("delta_pct")
        data_as_of_raw = str(item.get("data_as_of") or "").strip()
        target = item.get("target")
        target_mode = str(item.get("target_mode") or "").strip()
        row_count = int(item.get("row_count") or 0)
        contributing_count = int(item.get("contributing_count") or 0)

        if value is None or row_count == 0 or contributing_count == 0:
            anomalies.append(
                {
                    "metric": name,
                    "label": label,
                    "type": "missing_rows",
                    "severity": "warn",
                    "message": "No rows matched the approved KPI query for this briefing window.",
                }
            )
            continue

        if delta_pct is not None:
            threshold = float(METRIC_SPECS[name].delta_warn_pct)
            if abs(float(delta_pct)) >= threshold:
                anomalies.append(
                    {
                        "metric": name,
                        "label": label,
                        "type": "delta_threshold",
                        "severity": "warn" if abs(float(delta_pct)) < threshold * 2 else "critical",
                        "message": f"Changed {delta_pct:+.1%} versus the prior period.",
                    }
                )

        if target is not None and isinstance(value, (int, float)):
            if target_mode == "min" and float(value) < float(target):
                anomalies.append(
                    {
                        "metric": name,
                        "label": label,
                        "type": "below_target",
                        "severity": "warn",
                        "message": f"Giá trị hiện tại thấp hơn mục tiêu mặc định ({target}).",
                    }
                )
            if target_mode == "max" and float(value) > float(target):
                anomalies.append(
                    {
                        "metric": name,
                        "label": label,
                        "type": "above_target",
                        "severity": "warn",
                        "message": f"Giá trị hiện tại vượt ngưỡng mặc định ({target}).",
                    }
                )

        if data_as_of_raw:
            data_as_of = date.fromisoformat(data_as_of_raw[:10])
            stale_days = (today - data_as_of).days
            if stale_days > stale_threshold_days:
                anomalies.append(
                    {
                        "metric": name,
                        "label": label,
                        "type": "data_stale",
                        "severity": "critical" if stale_days > stale_threshold_days * 2 else "warn",
                        "message": f"Dữ liệu đã cũ {stale_days} ngày (ngưỡng: {stale_threshold_days} ngày).",
                    }
                )
    return anomalies


def _kpi_table_markdown(snapshots: list[dict[str, Any]]) -> str:
    lines = [
        "| KPI | Hiện tại | Kỳ trước | Chênh lệch | Dữ liệu đến |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for item in snapshots:
        delta = item.get("delta_pct")
        delta_text = "N/A" if delta is None else f"{float(delta):+.1%}"
        lines.append(
            f"| {item['label']} | {_format_metric_value(item.get('name'), item.get('value'))} | {_format_metric_value(item.get('name'), item.get('prior_value'))} | {delta_text} | {item.get('data_as_of') or 'N/A'} |"
        )
    return "\n".join(lines)


def _anomaly_markdown(anomalies: list[dict[str, Any]], *, include_all: bool) -> str:
    if not anomalies:
        return "- Không có bất thường trọng yếu trong kỳ briefing này."
    lines: list[str] = []
    for item in anomalies:
        if not include_all and item.get("type") != "data_stale":
            continue
        lines.append(f"- [{str(item.get('severity') or '').upper()}] {item.get('label')}: {item.get('message')}")
    return "\n".join(lines) if lines else "- Tier hiện tại chưa bật phần nổi bật bất thường ngoài kiểm tra độ mới dữ liệu."


def _data_quality_markdown(anomalies: list[dict[str, Any]]) -> str:
    stale = [item for item in anomalies if item.get("type") == "data_stale"]
    if not stale:
        return "Kiểm tra độ mới dữ liệu đều đạt cho các KPI trong email này."
    return "\n".join(f"- {item.get('label')}: {item.get('message')}" for item in stale)


def _headline_fallback(org_name: str, anomalies: list[dict[str, Any]]) -> str:
    if any(item.get("severity") == "critical" for item in anomalies):
        return f"{org_name}: có ngoại lệ khẩn cần rà soát ngay trong sáng nay."
    if anomalies:
        return f"{org_name}: có vài dịch chuyển KPI cần theo dõi trong hôm nay."
    return f"{org_name}: hiệu suất KPI đang ổn định trong kỳ briefing mới nhất."


def _render_briefing_sections(*, schedule: dict[str, Any], body_context: dict[str, Any]) -> str:
    section_flags = schedule.get("sections") if isinstance(schedule.get("sections"), dict) else {}

    def enabled(key: str) -> bool:
        if not isinstance(section_flags, dict) or key not in section_flags:
            return True
        return bool(section_flags.get(key))

    section_blocks: list[tuple[str, str, str]] = [
        ("headline", "## Tóm tắt điều hành", str(body_context.get("headline") or "").strip()),
        ("kpi_table", "## Ảnh chụp KPI", str(body_context.get("kpi_table") or "").strip()),
        ("anomalies", "## Điểm cần chú ý", str(body_context.get("anomaly_list") or "").strip()),
        ("data_quality", "## Chất lượng dữ liệu", str(body_context.get("data_quality") or "").strip()),
        ("evidence_link", "## Mở trong ORCA", f"[Mở trong ORCA]({body_context.get('open_url')})"),
        ("cta", "## Quản lý briefing", f"[Cài đặt → Briefings]({body_context.get('settings_url')})"),
    ]

    rendered = [
        f"{title}\n\n{content}"
        for key, title, content in section_blocks
        if enabled(key) and content
    ]
    if rendered:
        return "\n\n".join(rendered)
    return "_Briefing này hiện chưa bật mục nội dung nào._"


def _contains_numeric_token(text: str) -> bool:
    return bool(re.search(r"\d", str(text or "")))


def generate_narrative_summary(*, org: dict[str, Any], snapshots: list[dict[str, Any]], anomalies: list[dict[str, Any]]) -> str:
    prompt = (
        "Write a short executive summary in Vietnamese with zero digits and zero percentages. "
        "Describe only direction, urgency, and management focus. "
        "Do not invent any numbers. Do not repeat KPI labels mechanically.\n\n"
        f"Org: {org.get('org_name') or org.get('org_id')}\n"
        f"KPIs: {snapshots}\n"
        f"Anomalies: {anomalies}\n"
    )
    try:
        summary = generate_text_sync(
            kind="briefing",
            system_prompt="",
            user_prompt=prompt,
            temperature=0.2,
            force_model=settings.SAVING_MODEL,  # type: ignore[name-defined]
            max_output_tokens=140,
        ).strip()
        if summary and not _contains_numeric_token(summary):
            return summary
    except Exception:
        pass
    return _headline_fallback(str(org.get("org_name") or org.get("org_id") or "ORCA"), anomalies)


def render_briefing_email(
    *,
    org: dict[str, Any],
    schedule: dict[str, Any],
    snapshots: list[dict[str, Any]],
    anomalies: list[dict[str, Any]],
    recipient_user_id: str,
    run_id: int,
) -> dict[str, str]:
    from notifications import _load_template

    summary = generate_narrative_summary(org=org, snapshots=snapshots, anomalies=anomalies)
    features = set(_org_tier_features(org))
    include_anomalies = "briefing_recipients" in features or "briefing_multi" in features
    app_base = str(settings.APP_BASE_URL or "").rstrip("/")  # type: ignore[name-defined]
    body_context = {
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "org_name": str(org.get("org_name") or org.get("org_id") or "ORCA"),
        "headline": summary,
        "kpi_table": _kpi_table_markdown(snapshots),
        "anomaly_list": _anomaly_markdown(anomalies, include_all=include_anomalies),
        "data_quality": _data_quality_markdown(anomalies),
        "open_url": f"{app_base}/workspace?tab=briefings&briefing_id={schedule['id']}&run_id={run_id}",
        "settings_url": f"{app_base}/workspace?tab=briefings&briefing_id={schedule['id']}",
        "recipient_user_id": recipient_user_id,
        "unsubscribe_url": _make_unsubscribe_url(recipient_user_id, str(org.get("org_id") or "default")),
        "support_email": str(settings.SUPPORT_EMAIL or "brian.nguyen@thegeng.com"),  # type: ignore[name-defined]
        "support_phone": str(settings.SUPPORT_PHONE or "+84 347 670 303"),  # type: ignore[name-defined]
        "sender_address": str(settings.SUPPORT_ADDRESS or "ORCA AI · Hồ Chí Minh, Việt Nam"),  # type: ignore[name-defined]
    }
    body_context["sections_markdown"] = _render_briefing_sections(schedule=schedule, body_context=body_context)
    tmpl = _load_template("briefing_daily")
    subject = _render(tmpl.get("subject", "ORCA Daily Brief — {{date}}"), body_context)
    body_md = _render(tmpl.get("body", ""), body_context)
    body_html = _markdown_to_html(body_md)
    return {"subject": subject, "body_md": body_md, "body_html": body_html}


def _recipient_email_for_user(org_id: str, user_id: str) -> str:
    member = get_org_member(org_id=org_id, user_id=user_id)
    email = str((member or {}).get("user_email") or "").strip()
    if not email:
        raise BriefingError("Recipient does not have an email address.")
    return email


def append_briefing_audit(*, org_id: str, user_id: str, action: str, source: str, template_id: str | None = None, query_id: str = "") -> None:
    try:
        OperationalStore(str(settings.DB_PATH)).append_audit_log(  # type: ignore[name-defined]
            {
                "tenant_id": org_id,
                "user_id": user_id,
                "user_role": "",
                "action": action,
                "source": source,
                "template_id": template_id,
                "query_id": query_id,
                "created_at": utcnow_iso(),
            }
        )
    except Exception:
        pass


async def send_schedule_run(
    *,
    store: BriefingStore,
    org: dict[str, Any],
    schedule: dict[str, Any],
    recipient_user_ids: list[str],
    scheduled_at: str,
    dry_run: bool,
) -> dict[str, Any]:
    existing = store.find_run_for_slot(briefing_id=int(schedule["id"]), scheduled_at=scheduled_at)
    if existing:
        latest_imported_at = _parse_utc_timestamp(org.get("active_imported_at"))
        existing_generated_at = _parse_utc_timestamp(existing.get("generated_at"))
        if not latest_imported_at or (existing_generated_at and existing_generated_at >= latest_imported_at):
            return {"status": "skipped", "reason": "already_ran", "delivery_count": int(existing.get("delivery_count") or 0)}

    run = store.create_run(briefing_id=int(schedule["id"]), org_id=str(org.get("org_id") or "default"), scheduled_at=scheduled_at)
    sent = 0
    failed = 0
    for user_id in recipient_user_ids:
        try:
            access_context = build_recipient_access_context(org_id=str(org.get("org_id") or "default"), recipient_user_id=user_id)
            snapshots = await build_snapshot_bundle(org=org, access_context=access_context, metric_names=list(schedule.get("kpi_set") or default_metric_names_for_industry(str(org.get("industry") or ""))))
            anomalies = detect_anomalies(snapshots=snapshots, stale_threshold_days=stale_threshold_days_for_industry(str(org.get("industry") or "")))
            rendered = render_briefing_email(org=org, schedule=schedule, snapshots=snapshots, anomalies=anomalies, recipient_user_id=user_id, run_id=int(run["id"]))
            email = _recipient_email_for_user(str(org.get("org_id") or "default"), user_id)
            if dry_run:
                provider_id = f"dry-run-briefing-{run['id']}-{user_id}"
                delivery_status = "dry_run"
            elif not str(settings.RESEND_API_KEY or "").strip():  # type: ignore[name-defined]
                provider_id = f"provider-not-configured-{run['id']}-{user_id}"
                delivery_status = "provider_not_configured"
            else:
                result = await asyncio.to_thread(_send_email, to=email, subject=rendered["subject"], html=rendered["body_html"])
                provider_id = str(result.get("id") or "")
                delivery_status = "sent"
            store.create_delivery(
                briefing_run_id=int(run["id"]),
                recipient_email=email,
                recipient_user_id=user_id,
                status=delivery_status,
                provider_message_id=provider_id,
            )
            append_briefing_audit(
                org_id=str(org.get("org_id") or "default"),
                user_id=user_id,
                action="briefing.sent" if delivery_status == "sent" else "briefing.preview",
                source="briefing_scheduler",
                template_id="briefing_daily",
                query_id=provider_id,
            )
            if delivery_status == "sent":
                sent += 1
            else:
                previewed = int(locals().get("previewed", 0)) + 1
        except Exception as exc:
            failed += 1
            try:
                email = _recipient_email_for_user(str(org.get("org_id") or "default"), user_id)
            except Exception:
                email = f"{user_id}@invalid"
            store.create_delivery(
                briefing_run_id=int(run["id"]),
                recipient_email=email,
                recipient_user_id=user_id,
                status="failed",
                provider_message_id=None,
            )
            append_briefing_audit(
                org_id=str(org.get("org_id") or "default"),
                user_id=user_id,
                action="briefing.failed",
                source="briefing_scheduler",
                template_id="briefing_daily",
                query_id=str(run["id"]),
            )
            last_error = str(exc)
    previewed = int(locals().get("previewed", 0))
    if sent == 0 and previewed > 0 and failed == 0:
        status = "provider_not_configured"
    elif sent == 0 and failed > 0:
        status = "failed"
    elif failed > 0:
        status = "partial"
    else:
        status = "sent"
    generated_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    store.finalize_run(
        run_id=int(run["id"]),
        status=status,
        delivery_count=sent + failed,
        error=locals().get("last_error"),
        generated_at=generated_at,
    )
    return {"status": status, "delivery_count": sent + failed + previewed, "sent": sent, "failed": failed, "previewed": previewed}


async def run_daily_briefings_impl(*, dry_run: bool = False) -> list[dict[str, Any]]:
    store = BriefingStore()
    scheduled_at = _canonical_daily_briefing_slot(datetime.now(UTC))
    results: list[dict[str, Any]] = []
    for org_id in store.list_enabled_org_ids():
        org = get_org(org_id)
        if not _is_paid_org(org):
            continue
        schedules = store.list_schedules(org_id=org_id)
        for schedule in schedules:
            if not bool(schedule.get("enabled")):
                continue
            recipients = [str(item).strip() for item in (schedule.get("recipients") or []) if str(item).strip()]
            if not recipients:
                recipients = [str(schedule.get("owner_user_id") or "")]
            result = await send_schedule_run(
                store=store,
                org=org or {"org_id": org_id},
                schedule=schedule,
                recipient_user_ids=recipients,
                scheduled_at=scheduled_at,
                dry_run=dry_run,
            )
            results.append({"org_id": org_id, "briefing_id": schedule["id"], **result})
    return results
