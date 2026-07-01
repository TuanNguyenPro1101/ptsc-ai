"""Recurring artifact cadence engine for board packs and monthly closes.

Deterministic only: KPI numbers come from ``briefing_defaults.METRIC_SPECS`` via
the existing briefing snapshot helpers. Preview never persists. Live runs are
idempotent by ``(series_id, period_key)`` and fail loud to ``degraded`` when the
artifact cannot be trusted.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from artifact_store import (
    create_artifact,
    create_series_run,
    finalize_series_run,
    find_series_run_for_period,
    get_artifact,
)
from briefing_defaults import (
    default_metric_names_for_industry,
    stale_threshold_days_for_industry,
)
from briefing_engine import (
    _anomaly_markdown,
    _headline_fallback,
    _kpi_table_markdown,
    build_recipient_access_context,
    build_snapshot_bundle,
    detect_anomalies,
)
from config import settings
from org_store import get_org
from postgres_pool import acquire
from workspace_dataset import resolve_workspace_db_path

ENGINE_PROMPT_VERSION = "briefing-artifact-engine-v1"


def current_period_key(*, frequency: str, today: date | None = None) -> str:
    anchor = today or datetime.now(timezone.utc).date()
    normalized = str(frequency or "").strip().lower()
    if normalized == "quarterly":
        quarter = ((anchor.month - 1) // 3) + 1
        return f"{anchor.year}-Q{quarter}"
    return f"{anchor.year}-{anchor.month:02d}"


def _resolve_access_context(*, org: dict[str, Any], series: dict[str, Any], access_context: dict[str, Any] | None) -> dict[str, Any]:
    if access_context:
        return access_context
    owner_user_id = str(series.get("owner_user_id") or "").strip()
    if owner_user_id:
        try:
            return build_recipient_access_context(
                org_id=str(org.get("org_id") or "default"),
                recipient_user_id=owner_user_id,
            )
        except Exception:
            pass
    return {
        "user_id": owner_user_id or "agent:artifact-series",
        "role": "admin",
        "department": "",
        "org_id": str(org.get("org_id") or "default"),
        "rbac_enabled": False,
        "policy": {},
    }


def _metric_names_for_series(*, org: dict[str, Any], series: dict[str, Any]) -> list[str]:
    config = dict(series.get("config") or {})
    raw = config.get("metric_names") or config.get("metrics") or []
    metric_names = [str(item).strip() for item in raw if str(item).strip()]
    if metric_names:
        return metric_names
    return default_metric_names_for_industry(str(org.get("industry") or "heavy_industry"))


def _parse_snapshot_dates(snapshots: list[dict[str, Any]]) -> tuple[list[date], list[str]]:
    dates: list[date] = []
    missing_metrics: list[str] = []
    for item in snapshots:
        label = str(item.get("label") or item.get("name") or "metric")
        raw = str(item.get("data_as_of") or "").strip()
        if not raw:
            missing_metrics.append(label)
            continue
        try:
            dates.append(date.fromisoformat(raw[:10]))
        except ValueError:
            missing_metrics.append(label)
    return dates, missing_metrics


def _degrade_reasons(*, snapshots: list[dict[str, Any]], anomalies: list[dict[str, Any]], data_as_of: str | None) -> list[str]:
    reasons: list[str] = []
    if not data_as_of:
        reasons.append("no_data_as_of")
    for item in snapshots:
        if int(item.get("row_count") or 0) == 0:
            reasons.append(f"missing_rows:{str(item.get('name') or 'metric')}")
    for anomaly in anomalies:
        anomaly_type = str(anomaly.get("type") or "")
        metric = str(anomaly.get("metric") or "metric")
        if anomaly_type == "data_stale":
            reasons.append(f"data_stale:{metric}")
        elif anomaly_type == "missing_rows":
            reasons.append(f"missing_rows:{metric}")
    deduped: list[str] = []
    seen: set[str] = set()
    for reason in reasons:
        if reason not in seen:
            deduped.append(reason)
            seen.add(reason)
    return deduped


def _batch_sqlite_db_path(org: dict[str, Any], tenant_id: str) -> str:
    explicit = str(org.get("active_sqlite_db_path") or "").strip()
    if explicit:
        return explicit
    return resolve_workspace_db_path(str(settings.DB_PATH or ""), tenant_id)


def _series_batch_id(*, org: dict[str, Any], tenant_id: str) -> str:
    preferred = str(org.get("active_import_batch_id") or "").strip()
    if preferred:
        return preferred

    if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
        database_url = str(settings.DATABASE_URL or "").strip()
        if not database_url:
            return ""
        try:
            with acquire(database_url, org_id=tenant_id, include_public=False) as conn:
                row = conn.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_schema = current_schema()
                          AND table_name = %s
                    ) AS present
                    """,
                    ("fna_import_batches",),
                ).fetchone()
                if not row or not row["present"]:
                    return ""
                batch = conn.execute(
                    """
                    SELECT batch_id
                    FROM fna_import_batches
                    ORDER BY created_at DESC NULLS LAST, batch_id DESC
                    LIMIT 1
                    """
                ).fetchone()
                return str((batch or {}).get("batch_id") or "").strip()
        except Exception:
            return ""

    db_path = _batch_sqlite_db_path(org, tenant_id)
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                ("fna_import_batches",),
            ).fetchone()
            if not row:
                return ""
            batch = conn.execute(
                """
                SELECT batch_id
                FROM fna_import_batches
                ORDER BY created_at DESC, batch_id DESC
                LIMIT 1
                """
            ).fetchone()
            return str((batch or {})["batch_id"] or "").strip() if batch else ""
        finally:
            conn.close()
    except Exception:
        return ""


def _artifact_evidence(snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "source_type": "metric",
            "source_ref": str(item.get("name") or ""),
            "citation": f"{str(item.get('label') or item.get('name') or 'KPI')} from approved deterministic KPI SQL",
            "confidence": 1.0,
        }
        for item in snapshots
    ]


def _artifact_payload(
    *,
    org: dict[str, Any],
    series: dict[str, Any],
    period_key: str,
    snapshots: list[dict[str, Any]],
    anomalies: list[dict[str, Any]],
    data_as_of: str | None,
    batch_id: str,
    status: str,
    degrade_reason: str,
) -> dict[str, Any]:
    return {
        "series_id": str(series.get("id") or ""),
        "period_key": period_key,
        "template": str(org.get("industry") or "heavy_industry"),
        "status": status,
        "degrade_reason": degrade_reason,
        "data_as_of": data_as_of,
        "batch_id": batch_id,
        "kpi_table_markdown": _kpi_table_markdown(snapshots),
        "anomalies_markdown": _anomaly_markdown(anomalies, include_all=True),
        "snapshots": snapshots,
        "anomalies": anomalies,
    }


async def run_series_period(
    *,
    series: dict[str, Any],
    period_key: str | None = None,
    access_context: dict[str, Any] | None = None,
    org: dict[str, Any] | None = None,
    preview: bool = False,
) -> dict[str, Any]:
    resolved_org = dict(org or get_org(str(series.get("tenant_id") or "default")) or {})
    if not resolved_org:
        raise RuntimeError("Organization context is required to build a recurring artifact.")

    resolved_period = str(period_key or current_period_key(frequency=str(series.get("frequency") or "monthly"))).strip()
    tenant_id = str(resolved_org.get("org_id") or series.get("tenant_id") or "default")
    resolved_access = _resolve_access_context(org=resolved_org, series=series, access_context=access_context)
    metric_names = _metric_names_for_series(org=resolved_org, series=series)
    batch_id = _series_batch_id(org=resolved_org, tenant_id=tenant_id)

    existing_run = None if preview else find_series_run_for_period(
        series_id=str(series.get("id") or ""),
        period_key=resolved_period,
    )
    if existing_run and str(existing_run.get("status") or "") in {"saved", "degraded"}:
        existing_artifact = None
        artifact_id = str(existing_run.get("artifact_id") or "").strip()
        if artifact_id:
            stored = get_artifact(artifact_id, tenant_id=tenant_id)
            existing_artifact = stored.to_dict() if stored else None
        return {
            "series": series,
            "period_key": resolved_period,
            "preview": False,
            "reused": True,
            "run": existing_run,
            "artifact": existing_artifact,
            "status": str(existing_run.get("status") or ""),
            "data_as_of": existing_run.get("data_as_of"),
            "batch_id": existing_run.get("batch_id") or batch_id,
            "error": existing_run.get("error"),
        }

    snapshots = await build_snapshot_bundle(
        org=resolved_org,
        access_context=resolved_access,
        metric_names=metric_names,
    )
    anomalies = detect_anomalies(
        snapshots=snapshots,
        stale_threshold_days=stale_threshold_days_for_industry(str(resolved_org.get("industry") or "")),
    )
    snapshot_dates, missing_dates = _parse_snapshot_dates(snapshots)
    data_as_of_value = min(snapshot_dates).isoformat() if snapshot_dates and not missing_dates else None
    reasons = _degrade_reasons(snapshots=snapshots, anomalies=anomalies, data_as_of=data_as_of_value)
    status = "degraded" if reasons else "saved"
    reason_text = ", ".join(reasons)
    summary = reason_text if status == "degraded" and reason_text else _headline_fallback(
        str(resolved_org.get("org_name") or tenant_id),
        anomalies,
    )
    payload = _artifact_payload(
        org=resolved_org,
        series=series,
        period_key=resolved_period,
        snapshots=snapshots,
        anomalies=anomalies,
        data_as_of=data_as_of_value,
        batch_id=batch_id,
        status=status,
        degrade_reason=reason_text,
    )
    preview_artifact = {
        "id": "",
        "tenant_id": tenant_id,
        "type": str(series.get("kind") or ""),
        "title": f"{str(series.get('title') or 'Recurring artifact')} · {resolved_period}",
        "status": status,
        "summary": summary,
        "created_by": "agent:artifact-series",
        "created_at": "",
        "updated_at": "",
        "content": payload,
        "evidence": _artifact_evidence(snapshots),
        "lineage": {
            "query_id": "",
            "semantic_version": "",
            "dataset_version": str(resolved_org.get("industry") or ""),
            "cache_key": "",
            "prompt_version": ENGINE_PROMPT_VERSION,
        },
    }

    if preview:
        return {
            "series": series,
            "period_key": resolved_period,
            "preview": True,
            "reused": False,
            "run": None,
            "artifact": preview_artifact,
            "status": status,
            "data_as_of": data_as_of_value,
            "batch_id": batch_id,
            "error": reason_text,
        }

    run = existing_run
    if not run:
        run = create_series_run(
            series_id=str(series.get("id") or ""),
            period_key=resolved_period,
            tenant_id=tenant_id,
            batch_id=batch_id,
        )

    try:
        artifact = create_artifact(
            type=str(series.get("kind") or ""),
            title=preview_artifact["title"],
            status=status,
            summary=summary,
            content_json=payload,
            generated_by_capability="artifact_series",
            model="deterministic",
            prompt_version=ENGINE_PROMPT_VERSION,
            evidence=_artifact_evidence(snapshots),
            lineage=preview_artifact["lineage"],
            tenant_id=tenant_id,
            created_by="agent:artifact-series",
        )
        finalize_series_run(
            run_id=str(run.get("id") or ""),
            status=status,
            artifact_id=artifact.id,
            data_as_of=f"{data_as_of_value}T00:00:00+00:00" if data_as_of_value else None,
            error=reason_text or None,
        )
        return {
            "series": series,
            "period_key": resolved_period,
            "preview": False,
            "reused": False,
            "run": find_series_run_for_period(series_id=str(series.get("id") or ""), period_key=resolved_period),
            "artifact": artifact.to_dict(),
            "status": status,
            "data_as_of": data_as_of_value,
            "batch_id": batch_id,
            "error": reason_text,
        }
    except Exception as exc:
        finalize_series_run(
            run_id=str(run.get("id") or ""),
            status="failed",
            error=str(exc),
        )
        raise
