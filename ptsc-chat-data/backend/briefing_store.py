from __future__ import annotations

import json
import sqlite3
from typing import Any

from config import settings
from operational_store import operations_database_url, operations_store_type
from observability import utcnow_iso


def _sqlite_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _postgres_connect():
    from postgres_pool import acquire_public

    url = operations_database_url()
    if not url:
        raise RuntimeError("OPERATIONS_STORE=postgres requires OPERATIONS_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")
    return acquire_public(url)


def _json_load(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    text = str(value).strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def _normalize_schedule(row: Any) -> dict[str, Any]:
    payload = dict(row)
    payload["enabled"] = bool(payload.get("enabled"))
    payload["kpi_set"] = _json_load(payload.get("kpi_set"), [])
    payload["sections"] = _json_load(payload.get("sections"), {})
    payload["recipients"] = _json_load(payload.get("recipients"), [])
    return payload


class BriefingStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = str(db_path or settings.DB_PATH)
        self.is_postgres = operations_store_type() == "postgres"

    def list_schedules(self, *, org_id: str, owner_user_id: str | None = None) -> list[dict[str, Any]]:
        if self.is_postgres:
            clauses = ["org_id = %s"]
            params: list[Any] = [org_id]
            if owner_user_id is not None:
                clauses.append("owner_user_id = %s")
                params.append(owner_user_id)
            with _postgres_connect() as conn:
                rows = conn.execute(
                    f"SELECT * FROM public.briefing_schedule WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
                    tuple(params),
                ).fetchall()
            return [_normalize_schedule(row) for row in rows]

        conn = _sqlite_connect()
        try:
            clauses = ["org_id = ?"]
            params: list[Any] = [org_id]
            if owner_user_id is not None:
                clauses.append("owner_user_id = ?")
                params.append(owner_user_id)
            rows = conn.execute(
                f"SELECT * FROM briefing_schedule WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC",
                tuple(params),
            ).fetchall()
            return [_normalize_schedule(row) for row in rows]
        finally:
            conn.close()

    def list_enabled_org_ids(self) -> list[str]:
        if self.is_postgres:
            with _postgres_connect() as conn:
                rows = conn.execute(
                    "SELECT DISTINCT org_id FROM public.briefing_schedule WHERE enabled = TRUE ORDER BY org_id ASC"
                ).fetchall()
                return [str(row["org_id"]) for row in rows]
        conn = _sqlite_connect()
        try:
            rows = conn.execute(
                "SELECT DISTINCT org_id FROM briefing_schedule WHERE enabled = 1 ORDER BY org_id ASC"
            ).fetchall()
            return [str(row["org_id"]) for row in rows]
        finally:
            conn.close()

    def count_owner_schedules(self, *, org_id: str, owner_user_id: str) -> int:
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) AS total FROM public.briefing_schedule WHERE org_id = %s AND owner_user_id = %s",
                    (org_id, owner_user_id),
                ).fetchone()
                return int(row["total"] or 0)
        conn = _sqlite_connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM briefing_schedule WHERE org_id = ? AND owner_user_id = ?",
                (org_id, owner_user_id),
            ).fetchone()
            return int(row["total"] or 0)
        finally:
            conn.close()

    def get_schedule(self, *, org_id: str, schedule_id: int) -> dict[str, Any] | None:
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    "SELECT * FROM public.briefing_schedule WHERE org_id = %s AND id = %s",
                    (org_id, schedule_id),
                ).fetchone()
                return _normalize_schedule(row) if row else None
        conn = _sqlite_connect()
        try:
            row = conn.execute(
                "SELECT * FROM briefing_schedule WHERE org_id = ? AND id = ?",
                (org_id, schedule_id),
            ).fetchone()
            return _normalize_schedule(row) if row else None
        finally:
            conn.close()

    def create_schedule(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = str(payload.get("created_at") or utcnow_iso())
        fields = {
            "org_id": str(payload.get("org_id") or ""),
            "owner_user_id": str(payload.get("owner_user_id") or ""),
            "name": str(payload.get("name") or ""),
            "frequency": str(payload.get("frequency") or "daily"),
            "send_time": str(payload.get("send_time") or "07:30"),
            "timezone": str(payload.get("timezone") or "Asia/Ho_Chi_Minh"),
            "enabled": bool(payload.get("enabled", True)),
            "kpi_set": list(payload.get("kpi_set") or []),
            "sections": dict(payload.get("sections") or {}),
            "recipients": list(payload.get("recipients") or []),
            "created_by": str(payload.get("created_by") or ""),
            "created_at": now,
            "updated_at": str(payload.get("updated_at") or now),
        }
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    """
                    INSERT INTO public.briefing_schedule (
                        org_id, owner_user_id, name, frequency, send_time, timezone,
                        enabled, kpi_set, sections, recipients, created_by, created_at, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s
                    )
                    RETURNING *
                    """,
                    (
                        fields["org_id"],
                        fields["owner_user_id"],
                        fields["name"],
                        fields["frequency"],
                        fields["send_time"],
                        fields["timezone"],
                        fields["enabled"],
                        json.dumps(fields["kpi_set"], ensure_ascii=False),
                        json.dumps(fields["sections"], ensure_ascii=False),
                        json.dumps(fields["recipients"], ensure_ascii=False),
                        fields["created_by"],
                        fields["created_at"],
                        fields["updated_at"],
                    ),
                ).fetchone()
                return _normalize_schedule(row)

        conn = _sqlite_connect()
        try:
            cursor = conn.execute(
                """
                INSERT INTO briefing_schedule (
                    org_id, owner_user_id, name, frequency, send_time, timezone,
                    enabled, kpi_set, sections, recipients, created_by, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fields["org_id"],
                    fields["owner_user_id"],
                    fields["name"],
                    fields["frequency"],
                    fields["send_time"],
                    fields["timezone"],
                    int(fields["enabled"]),
                    json.dumps(fields["kpi_set"], ensure_ascii=False),
                    json.dumps(fields["sections"], ensure_ascii=False),
                    json.dumps(fields["recipients"], ensure_ascii=False),
                    fields["created_by"],
                    fields["created_at"],
                    fields["updated_at"],
                ),
            )
            conn.commit()
            return self.get_schedule(org_id=fields["org_id"], schedule_id=int(cursor.lastrowid)) or fields
        finally:
            conn.close()

    def update_schedule(self, *, org_id: str, schedule_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_schedule(org_id=org_id, schedule_id=schedule_id)
        if not existing:
            return None
        payload = {
            **existing,
            **updates,
            "updated_at": utcnow_iso(),
        }
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    """
                    UPDATE public.briefing_schedule
                    SET name = %s,
                        frequency = %s,
                        send_time = %s,
                        timezone = %s,
                        enabled = %s,
                        kpi_set = %s::jsonb,
                        sections = %s::jsonb,
                        recipients = %s::jsonb,
                        updated_at = %s
                    WHERE org_id = %s AND id = %s
                    RETURNING *
                    """,
                    (
                        str(payload.get("name") or ""),
                        str(payload.get("frequency") or "daily"),
                        str(payload.get("send_time") or "07:30"),
                        str(payload.get("timezone") or "Asia/Ho_Chi_Minh"),
                        bool(payload.get("enabled")),
                        json.dumps(payload.get("kpi_set") or [], ensure_ascii=False),
                        json.dumps(payload.get("sections") or {}, ensure_ascii=False),
                        json.dumps(payload.get("recipients") or [], ensure_ascii=False),
                        payload["updated_at"],
                        org_id,
                        schedule_id,
                    ),
                ).fetchone()
                return _normalize_schedule(row) if row else None

        conn = _sqlite_connect()
        try:
            conn.execute(
                """
                UPDATE briefing_schedule
                SET name = ?,
                    frequency = ?,
                    send_time = ?,
                    timezone = ?,
                    enabled = ?,
                    kpi_set = ?,
                    sections = ?,
                    recipients = ?,
                    updated_at = ?
                WHERE org_id = ? AND id = ?
                """,
                (
                    str(payload.get("name") or ""),
                    str(payload.get("frequency") or "daily"),
                    str(payload.get("send_time") or "07:30"),
                    str(payload.get("timezone") or "Asia/Ho_Chi_Minh"),
                    int(bool(payload.get("enabled"))),
                    json.dumps(payload.get("kpi_set") or [], ensure_ascii=False),
                    json.dumps(payload.get("sections") or {}, ensure_ascii=False),
                    json.dumps(payload.get("recipients") or [], ensure_ascii=False),
                    payload["updated_at"],
                    org_id,
                    schedule_id,
                ),
            )
            conn.commit()
            return self.get_schedule(org_id=org_id, schedule_id=schedule_id)
        finally:
            conn.close()

    def find_run_for_slot(self, *, briefing_id: int, scheduled_at: str) -> dict[str, Any] | None:
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    "SELECT * FROM public.briefing_run WHERE briefing_id = %s AND scheduled_at = %s ORDER BY id DESC LIMIT 1",
                    (briefing_id, scheduled_at),
                ).fetchone()
                return dict(row) if row else None
        conn = _sqlite_connect()
        try:
            row = conn.execute(
                "SELECT * FROM briefing_run WHERE briefing_id = ? AND scheduled_at = ? ORDER BY id DESC LIMIT 1",
                (briefing_id, scheduled_at),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def create_run(self, *, briefing_id: int, org_id: str, scheduled_at: str, status: str = "pending", error: str | None = None) -> dict[str, Any]:
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    """
                    INSERT INTO public.briefing_run (briefing_id, org_id, scheduled_at, status, error)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (briefing_id, org_id, scheduled_at, status, error),
                ).fetchone()
                return dict(row)
        conn = _sqlite_connect()
        try:
            cursor = conn.execute(
                """
                INSERT INTO briefing_run (briefing_id, org_id, scheduled_at, status, error)
                VALUES (?, ?, ?, ?, ?)
                """,
                (briefing_id, org_id, scheduled_at, status, error),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM briefing_run WHERE id = ?", (int(cursor.lastrowid),)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def finalize_run(self, *, run_id: int, status: str, delivery_count: int, error: str | None = None, generated_at: str | None = None) -> None:
        ts = str(generated_at or utcnow_iso())
        if self.is_postgres:
            with _postgres_connect() as conn:
                conn.execute(
                    """
                    UPDATE public.briefing_run
                    SET status = %s, error = %s, delivery_count = %s, generated_at = %s
                    WHERE id = %s
                    """,
                    (status, error, delivery_count, ts, run_id),
                )
            return
        conn = _sqlite_connect()
        try:
            conn.execute(
                """
                UPDATE briefing_run
                SET status = ?, error = ?, delivery_count = ?, generated_at = ?
                WHERE id = ?
                """,
                (status, error, delivery_count, ts, run_id),
            )
            conn.commit()
        finally:
            conn.close()

    def create_delivery(
        self,
        *,
        briefing_run_id: int,
        recipient_email: str,
        recipient_user_id: str,
        status: str,
        provider_message_id: str | None,
        retry_count: int = 0,
    ) -> dict[str, Any]:
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    """
                    INSERT INTO public.briefing_delivery (
                        briefing_run_id, recipient_email, recipient_user_id, status, provider_message_id, retry_count
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (briefing_run_id, recipient_email)
                    DO UPDATE SET
                        recipient_user_id = EXCLUDED.recipient_user_id,
                        status = EXCLUDED.status,
                        provider_message_id = EXCLUDED.provider_message_id,
                        retry_count = EXCLUDED.retry_count
                    RETURNING *
                    """,
                    (briefing_run_id, recipient_email, recipient_user_id, status, provider_message_id, retry_count),
                ).fetchone()
                return dict(row)
        conn = _sqlite_connect()
        try:
            conn.execute(
                """
                INSERT INTO briefing_delivery (
                    briefing_run_id, recipient_email, recipient_user_id, status, provider_message_id, retry_count
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(briefing_run_id, recipient_email)
                DO UPDATE SET
                    recipient_user_id = excluded.recipient_user_id,
                    status = excluded.status,
                    provider_message_id = excluded.provider_message_id,
                    retry_count = excluded.retry_count
                """,
                (briefing_run_id, recipient_email, recipient_user_id, status, provider_message_id, retry_count),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM briefing_delivery WHERE briefing_run_id = ? AND recipient_email = ?",
                (briefing_run_id, recipient_email),
            ).fetchone()
            return dict(row)
        finally:
            conn.close()

    def list_history(self, *, org_id: str, owner_user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if self.is_postgres:
            clauses = ["s.org_id = %s"]
            params: list[Any] = [org_id]
            if owner_user_id is not None:
                clauses.append("s.owner_user_id = %s")
                params.append(owner_user_id)
            params.append(max(1, min(int(limit), 200)))
            with _postgres_connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT r.id AS run_id, r.briefing_id, r.scheduled_at, r.generated_at, r.status, r.error, r.delivery_count,
                           s.owner_user_id, s.name,
                           d.recipient_email, d.recipient_user_id, d.status AS delivery_status, d.provider_message_id, d.created_at AS delivered_at
                    FROM public.briefing_run r
                    JOIN public.briefing_schedule s ON s.id = r.briefing_id
                    LEFT JOIN public.briefing_delivery d ON d.briefing_run_id = r.id
                    WHERE {' AND '.join(clauses)}
                    ORDER BY r.scheduled_at DESC, r.id DESC
                    LIMIT %s
                    """,
                    tuple(params),
                ).fetchall()
                return [dict(row) for row in rows]
        conn = _sqlite_connect()
        try:
            clauses = ["s.org_id = ?"]
            params: list[Any] = [org_id]
            if owner_user_id is not None:
                clauses.append("s.owner_user_id = ?")
                params.append(owner_user_id)
            params.append(max(1, min(int(limit), 200)))
            rows = conn.execute(
                f"""
                SELECT r.id AS run_id, r.briefing_id, r.scheduled_at, r.generated_at, r.status, r.error, r.delivery_count,
                       s.owner_user_id, s.name,
                       d.recipient_email, d.recipient_user_id, d.status AS delivery_status, d.provider_message_id, d.created_at AS delivered_at
                FROM briefing_run r
                JOIN briefing_schedule s ON s.id = r.briefing_id
                LEFT JOIN briefing_delivery d ON d.briefing_run_id = r.id
                WHERE {' AND '.join(clauses)}
                ORDER BY r.scheduled_at DESC, r.id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()
