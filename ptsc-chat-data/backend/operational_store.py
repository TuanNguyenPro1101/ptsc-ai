from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from config import settings
from observability import utcnow, utcnow_iso
from request_context import get_current_org_id


def operations_database_url() -> str:
    return str(settings.OPERATIONS_DATABASE_URL or settings.LEARNING_DATABASE_URL or settings.DATABASE_URL or "").strip()


def operations_store_type() -> str:
    return str(settings.OPERATIONS_STORE or "sqlite").strip().lower()


def _sqlite_connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _postgres_connect():
    from postgres_pool import acquire_public

    url = operations_database_url()
    if not url:
        raise RuntimeError("OPERATIONS_STORE=postgres requires OPERATIONS_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")
    return acquire_public(url)


def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _current_tenant_id() -> str:
    tenant_id = str(get_current_org_id() or "").strip()
    return tenant_id or "default"


# Postgres schema DDL (CREATE/ALTER ... IF NOT EXISTS) takes AccessExclusiveLock
# on the table. It is idempotent, but re-running it on EVERY operational write
# under concurrency makes two connections deadlock against each other (observed
# on audit_log ALTERs during signup). Run it at most once per process; tables
# only need ensuring once after deploy/migration.
_pg_ops_tables_ensured = False


def reset_pg_ops_tables_ensured() -> None:
    """Test hook: force the next call to re-run Postgres DDL."""
    global _pg_ops_tables_ensured
    _pg_ops_tables_ensured = False


@dataclass
class OperationalStore:
    db_path: str

    @property
    def is_postgres(self) -> bool:
        return operations_store_type() == "postgres"

    def ensure_tables(self) -> None:
        if self.is_postgres:
            self._ensure_postgres_tables()
        else:
            self._ensure_sqlite_tables()

    def _ensure_sqlite_tables(self) -> None:
        conn = _sqlite_connect(self.db_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    query_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL DEFAULT '',
                    sql TEXT NOT NULL DEFAULT '',
                    rating TEXT NOT NULL CHECK (rating IN ('up', 'down')),
                    reason TEXT,
                    user_id TEXT NOT NULL DEFAULT 'anonymous',
                    user_email TEXT,
                    user_role TEXT,
                    query_mode TEXT,
                    answer_preview TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_query_id ON feedback(query_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created_at ON feedback(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_tenant_created ON feedback(tenant_id, created_at)")
            feedback_columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(feedback)").fetchall()}
            for column_name, ddl in {
                "user_email": "TEXT",
                "user_role": "TEXT",
                "query_mode": "TEXT",
                "answer_preview": "TEXT",
            }.items():
                if column_name not in feedback_columns:
                    conn.execute(f"ALTER TABLE feedback ADD COLUMN {column_name} {ddl}")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pilot_user_policy (
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    scope_type TEXT NOT NULL CHECK (scope_type IN ('business_unit', 'customer', 'project')),
                    scope_value TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, scope_type, scope_value)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_policy_user ON pilot_user_policy(user_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    query_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    user_role TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL DEFAULT '',
                    sql TEXT NOT NULL DEFAULT '',
                    tables_used TEXT NOT NULL DEFAULT '[]',
                    row_count INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    connector TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    error TEXT,
                    decision_mode TEXT NOT NULL DEFAULT '',
                    llm_tier TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                    cache_layer TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_query_id ON audit_log(query_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_user_created ON audit_log(user_id, created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit_log(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_tenant_created ON audit_log(tenant_id, created_at)")
            columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(audit_log)").fetchall()}
            for column_name, ddl in {
                "action": "TEXT NOT NULL DEFAULT ''",
                "source": "TEXT NOT NULL DEFAULT ''",
                "template_id": "TEXT",
            }.items():
                if column_name not in columns:
                    conn.execute(f"ALTER TABLE audit_log ADD COLUMN {column_name} {ddl}")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_tenant_action_created "
                "ON audit_log(tenant_id, action, created_at)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_ip_usage (
                    client_ip TEXT PRIMARY KEY,
                    request_count INTEGER NOT NULL DEFAULT 0,
                    max_requests_override INTEGER,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_demo_ip_usage_updated_at ON demo_ip_usage(updated_at)")
            conn.commit()
        finally:
            conn.close()

    def _ensure_postgres_tables(self) -> None:
        global _pg_ops_tables_ensured
        if _pg_ops_tables_ensured:
            return
        with _postgres_connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.feedback (
                    id BIGSERIAL PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    query_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL DEFAULT '',
                    sql TEXT NOT NULL DEFAULT '',
                    rating TEXT NOT NULL CHECK (rating IN ('up', 'down')),
                    reason TEXT,
                    user_id TEXT NOT NULL DEFAULT 'anonymous',
                    user_email TEXT,
                    user_role TEXT,
                    query_mode TEXT,
                    answer_preview TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_query_id ON public.feedback(query_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created_at ON public.feedback(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_tenant_created ON public.feedback(tenant_id, created_at)")
            conn.execute("ALTER TABLE public.feedback ADD COLUMN IF NOT EXISTS user_email TEXT")
            conn.execute("ALTER TABLE public.feedback ADD COLUMN IF NOT EXISTS user_role TEXT")
            conn.execute("ALTER TABLE public.feedback ADD COLUMN IF NOT EXISTS query_mode TEXT")
            conn.execute("ALTER TABLE public.feedback ADD COLUMN IF NOT EXISTS answer_preview TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.pilot_user_policy (
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    scope_type TEXT NOT NULL CHECK (scope_type IN ('business_unit', 'customer', 'project')),
                    scope_value TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (user_id, scope_type, scope_value)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_policy_user ON public.pilot_user_policy(user_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.audit_log (
                    id BIGSERIAL PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    query_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    user_role TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL DEFAULT '',
                    sql TEXT NOT NULL DEFAULT '',
                    tables_used TEXT NOT NULL DEFAULT '[]',
                    row_count INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    connector TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    error TEXT,
                    decision_mode TEXT NOT NULL DEFAULT '',
                    llm_tier TEXT NOT NULL DEFAULT '',
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_usd NUMERIC NOT NULL DEFAULT 0.0,
                    cache_layer TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_query_id ON public.audit_log(query_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_user_created ON public.audit_log(user_id, created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_created_at ON public.audit_log(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_tenant_created ON public.audit_log(tenant_id, created_at)")
            conn.execute("ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS action TEXT NOT NULL DEFAULT ''")
            conn.execute("ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT ''")
            conn.execute("ALTER TABLE public.audit_log ADD COLUMN IF NOT EXISTS template_id TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_tenant_action_created "
                "ON public.audit_log(tenant_id, action, created_at)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.briefing_schedule (
                    id BIGSERIAL PRIMARY KEY,
                    org_id TEXT NOT NULL,
                    owner_user_id TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    frequency TEXT NOT NULL DEFAULT 'daily',
                    send_time TEXT NOT NULL DEFAULT '07:30',
                    timezone TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
                    enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    kpi_set JSONB NOT NULL DEFAULT '[]'::jsonb,
                    sections JSONB NOT NULL DEFAULT '{}'::jsonb,
                    recipients JSONB NOT NULL DEFAULT '[]'::jsonb,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    CHECK (frequency IN ('daily'))
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.briefing_run (
                    id BIGSERIAL PRIMARY KEY,
                    briefing_id BIGINT NOT NULL,
                    org_id TEXT NOT NULL,
                    scheduled_at TIMESTAMPTZ NOT NULL,
                    generated_at TIMESTAMPTZ,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error TEXT,
                    delivery_count INTEGER NOT NULL DEFAULT 0,
                    CHECK (status IN ('pending', 'sent', 'partial', 'failed'))
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.briefing_delivery (
                    id BIGSERIAL PRIMARY KEY,
                    briefing_run_id BIGINT NOT NULL,
                    recipient_email TEXT NOT NULL,
                    recipient_user_id TEXT,
                    status TEXT NOT NULL DEFAULT 'sent',
                    provider_message_id TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    UNIQUE (briefing_run_id, recipient_email),
                    CHECK (status IN ('sent', 'bounced', 'failed'))
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_briefing_schedule_org_owner "
                "ON public.briefing_schedule(org_id, owner_user_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_briefing_schedule_org_enabled "
                "ON public.briefing_schedule(org_id, enabled)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_briefing_run_briefing_scheduled "
                "ON public.briefing_run(briefing_id, scheduled_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_briefing_delivery_run_status "
                "ON public.briefing_delivery(briefing_run_id, status)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.demo_ip_usage (
                    client_ip TEXT PRIMARY KEY,
                    request_count INTEGER NOT NULL DEFAULT 0,
                    max_requests_override INTEGER,
                    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_demo_ip_usage_updated_at ON public.demo_ip_usage(updated_at)")
        _pg_ops_tables_ensured = True

    def get_user_policy(self, user_id: str, role: str) -> dict[str, list[str]]:
        if str(role or "").strip().lower() in {"admin", "owner"} or not settings.RBAC_ENABLED:
            return {}
        if self.is_postgres:
            with _postgres_connect() as conn:
                rows = conn.execute(
                    "SELECT scope_type, scope_value FROM public.pilot_user_policy WHERE user_id = %s",
                    (user_id,),
                ).fetchall()
        else:
            conn = _sqlite_connect(self.db_path)
            try:
                rows = conn.execute(
                    "SELECT scope_type, scope_value FROM pilot_user_policy WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            finally:
                conn.close()
        policy: dict[str, list[str]] = {}
        for row in rows:
            policy.setdefault(str(row["scope_type"]), []).append(str(row["scope_value"]))
        return policy

    def append_audit_log(self, row: dict[str, Any]) -> None:
        payload = {
            "tenant_id": row.get("tenant_id", _current_tenant_id()),
            "query_id": row.get("query_id", ""),
            "user_id": row.get("user_id", "anonymous"),
            "user_role": row.get("user_role", ""),
            "session_id": row.get("session_id", ""),
            "question": row.get("question", ""),
            "sql": row.get("sql", ""),
            "tables_used": json.dumps(row.get("tables_used") or [], ensure_ascii=False),
            "row_count": int(row.get("row_count") or 0),
            "duration_ms": int(row.get("duration_ms") or 0),
            "connector": row.get("connector", ""),
            "status": row.get("status", ""),
            "error": row.get("error"),
            "decision_mode": row.get("decision_mode", ""),
            "llm_tier": row.get("llm_tier", ""),
            "prompt_tokens": int(row.get("prompt_tokens") or 0),
            "completion_tokens": int(row.get("completion_tokens") or 0),
            "estimated_cost_usd": float(row.get("estimated_cost_usd") or 0.0),
            "cache_layer": row.get("cache_layer", ""),
            "action": row.get("action", ""),
            "source": row.get("source", ""),
            "template_id": row.get("template_id"),
            "created_at": row.get("created_at") or utcnow_iso(),
        }
        values = tuple(payload.values())
        columns = ", ".join(payload.keys())
        if self.is_postgres:
            placeholders = ", ".join(["%s"] * len(payload))
            with _postgres_connect() as conn:
                conn.execute(f"INSERT INTO public.audit_log ({columns}) VALUES ({placeholders})", values)
        else:
            placeholders = ", ".join(["?"] * len(payload))
            conn = _sqlite_connect(self.db_path)
            try:
                conn.execute(f"INSERT INTO audit_log ({columns}) VALUES ({placeholders})", values)
                conn.commit()
            finally:
                conn.close()

    def find_audit_log(self, query_id: str) -> dict[str, Any]:
        qid = str(query_id or "").strip()
        if not qid:
            return {}
        tenant_id = _current_tenant_id()
        if self.is_postgres:
            sql = """
                SELECT tenant_id, query_id, session_id, question, sql, tables_used, row_count,
                       duration_ms, connector, status, error,
                       decision_mode, llm_tier, prompt_tokens, completion_tokens,
                       estimated_cost_usd, cache_layer, action, source, template_id, created_at
                FROM public.audit_log
                WHERE query_id = %s AND tenant_id = %s
                ORDER BY id DESC LIMIT 1
            """
            with _postgres_connect() as conn:
                row = conn.execute(sql, (qid, tenant_id)).fetchone()
        else:
            sql = """
                SELECT tenant_id, query_id, session_id, question, sql, tables_used, row_count,
                       duration_ms, connector, status, error,
                       decision_mode, llm_tier, prompt_tokens, completion_tokens,
                       estimated_cost_usd, cache_layer, action, source, template_id, created_at
                FROM audit_log
                WHERE query_id = ? AND tenant_id = ?
                ORDER BY id DESC LIMIT 1
            """
            conn = _sqlite_connect(self.db_path)
            try:
                row = conn.execute(sql, (qid, tenant_id)).fetchone()
            finally:
                conn.close()
        return _row_to_dict(row)

    def recent_questions(self, limit: int = 200) -> list[str]:
        """Return recent successful questions for the current tenant only."""
        safe_limit = max(1, min(int(limit), 500))
        tenant_id = _current_tenant_id()
        try:
            self.ensure_tables()
            if self.is_postgres:
                with _postgres_connect() as conn:
                    rows = conn.execute(
                        """
                        SELECT question
                        FROM public.audit_log
                        WHERE tenant_id = %s AND status = 'success' AND COALESCE(question, '') <> ''
                        ORDER BY created_at DESC
                        LIMIT %s
                        """,
                        (tenant_id, safe_limit),
                    ).fetchall()
            else:
                conn = _sqlite_connect(self.db_path)
                try:
                    rows = conn.execute(
                        """
                        SELECT question
                        FROM audit_log
                        WHERE tenant_id = ? AND status = 'success' AND COALESCE(question, '') <> ''
                        ORDER BY created_at DESC
                        LIMIT ?
                        """,
                        (tenant_id, safe_limit),
                    ).fetchall()
                finally:
                    conn.close()
            return [str(row["question"] or "") for row in rows if str(row["question"] or "").strip()]
        except Exception:
            return []

    def has_audit_action(self, *, tenant_id: str, action: str, template_id: str | None = None) -> bool:
        resolved_tenant = str(tenant_id or "").strip() or "default"
        resolved_action = str(action or "").strip()
        if not resolved_action:
            return False
        clauses = ["tenant_id = {placeholder}", "action = {placeholder}"]
        params: list[Any] = [resolved_tenant, resolved_action]
        if template_id is not None:
            clauses.append("template_id = {placeholder}")
            params.append(str(template_id or "").strip())
        if self.is_postgres:
            sql = (
                "SELECT 1 FROM public.audit_log "
                f"WHERE {' AND '.join(clauses)} "
                "ORDER BY id DESC LIMIT 1"
            )
            with _postgres_connect() as conn:
                row = conn.execute(sql.format(placeholder="%s"), tuple(params)).fetchone()
        else:
            sql = (
                "SELECT 1 FROM audit_log "
                f"WHERE {' AND '.join(clauses)} "
                "ORDER BY id DESC LIMIT 1"
            )
            conn = _sqlite_connect(self.db_path)
            try:
                row = conn.execute(sql.format(placeholder="?"), tuple(params)).fetchone()
            finally:
                conn.close()
        return row is not None

    def save_feedback(self, row: dict[str, Any]) -> bool:
        payload = {
            "tenant_id": row.get("tenant_id", _current_tenant_id()),
            "query_id": row.get("query_id", ""),
            "session_id": row.get("session_id", ""),
            "question": row.get("question", ""),
            "sql": row.get("sql", ""),
            "rating": row.get("rating", ""),
            "reason": row.get("reason"),
            "user_id": row.get("user_id", "anonymous"),
            "user_email": row.get("user_email"),
            "user_role": row.get("user_role"),
            "query_mode": row.get("query_mode"),
            "answer_preview": row.get("answer_preview"),
            "created_at": row.get("created_at") or utcnow_iso(),
        }
        identity_values = (
            payload["tenant_id"],
            payload["query_id"],
            payload["user_id"],
            payload["rating"],
        )
        update_values = (
            payload["session_id"],
            payload["question"],
            payload["sql"],
            payload["reason"],
            payload["user_email"],
            payload["user_role"],
            payload["query_mode"],
            payload["answer_preview"],
        ) + identity_values
        values = tuple(payload.values())
        columns = ", ".join(payload.keys())
        if self.is_postgres:
            placeholders = ", ".join(["%s"] * len(payload))
            with _postgres_connect() as conn:
                updated = conn.execute(
                    """
                    UPDATE public.feedback
                    SET session_id = %s,
                        question = %s,
                        sql = %s,
                        reason = COALESCE(NULLIF(%s, ''), reason),
                        user_email = %s,
                        user_role = %s,
                        query_mode = COALESCE(NULLIF(%s, ''), query_mode),
                        answer_preview = COALESCE(NULLIF(%s, ''), answer_preview)
                    WHERE tenant_id = %s AND query_id = %s AND user_id = %s AND rating = %s
                    """,
                    update_values,
                )
                if getattr(updated, "rowcount", 0):
                    return False
                conn.execute(f"INSERT INTO public.feedback ({columns}) VALUES ({placeholders})", values)
                return True
        else:
            placeholders = ", ".join(["?"] * len(payload))
            conn = _sqlite_connect(self.db_path)
            try:
                updated = conn.execute(
                    """
                    UPDATE feedback
                    SET session_id = ?,
                        question = ?,
                        sql = ?,
                        reason = COALESCE(NULLIF(?, ''), reason),
                        user_email = ?,
                        user_role = ?,
                        query_mode = COALESCE(NULLIF(?, ''), query_mode),
                        answer_preview = COALESCE(NULLIF(?, ''), answer_preview)
                    WHERE tenant_id = ? AND query_id = ? AND user_id = ? AND rating = ?
                    """,
                    update_values,
                )
                if updated.rowcount:
                    conn.commit()
                    return False
                conn.execute(f"INSERT INTO feedback ({columns}) VALUES ({placeholders})", values)
                conn.commit()
                return True
            finally:
                conn.close()

    def feedback_summary(self) -> dict[str, int | float]:
        empty = {"feedback_total": 0, "feedback_positive": 0, "feedback_negative": 0, "feedback_positive_rate": 0.0}
        tenant_id = _current_tenant_id()
        try:
            if self.is_postgres:
                with _postgres_connect() as conn:
                    row = conn.execute(
                        """
                        SELECT COUNT(1) AS total,
                               SUM(CASE WHEN rating = 'up' THEN 1 ELSE 0 END) AS positive,
                               SUM(CASE WHEN rating = 'down' THEN 1 ELSE 0 END) AS negative
                        FROM public.feedback
                        WHERE tenant_id = %s
                        """
                        ,
                        (tenant_id,),
                    ).fetchone()
            else:
                conn = _sqlite_connect(self.db_path)
                try:
                    row = conn.execute(
                        """
                        SELECT COUNT(1) AS total,
                               SUM(CASE WHEN rating = 'up' THEN 1 ELSE 0 END) AS positive,
                               SUM(CASE WHEN rating = 'down' THEN 1 ELSE 0 END) AS negative
                        FROM feedback
                        WHERE tenant_id = ?
                        """,
                        (tenant_id,),
                    ).fetchone()
                finally:
                    conn.close()
        except Exception:
            return empty
        total = int(row["total"] or 0) if row else 0
        positive = int(row["positive"] or 0) if row else 0
        negative = int(row["negative"] or 0) if row else 0
        return {
            "feedback_total": total,
            "feedback_positive": positive,
            "feedback_negative": negative,
            "feedback_positive_rate": round(positive / max(total, 1), 4),
        }

    def cost_summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "cost_total_usd_today": 0.0,
            "cost_total_usd_7d": 0.0,
            "cost_per_query_today": 0.0,
            "cost_by_tier_today": {},
            "cost_by_tier_7d": {},
            "decision_mode_counts": {},
            "cache_layer_counts": {},
        }
        now = utcnow()
        tenant_id = _current_tenant_id()
        today_cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat() + "Z"
        seven_day_cutoff = (now - timedelta(days=7)).isoformat() + "Z"
        try:
            if self.is_postgres:
                return self._cost_summary_postgres(out, today_cutoff, seven_day_cutoff, tenant_id)
            return self._cost_summary_sqlite(out, today_cutoff, seven_day_cutoff, tenant_id)
        except Exception:
            return out

    def query_usage_summary(self, *, since: str | None = None) -> dict[str, Any]:
        cutoff = str(since or "").strip() or utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat() + "Z"
        tenant_id = _current_tenant_id()
        out = {
            "queries_this_month": 0,
            "cache_hits_this_month": 0,
        }
        try:
            if self.is_postgres:
                query = """
                    SELECT COUNT(*) AS total_queries,
                           SUM(CASE WHEN COALESCE(cache_layer, '') NOT IN ('', 'none') THEN 1 ELSE 0 END) AS cache_hits
                    FROM public.audit_log
                    WHERE created_at >= %s
                      AND tenant_id = %s
                      AND status = 'success'
                """
                with _postgres_connect() as conn:
                    row = conn.execute(query, (cutoff, tenant_id)).fetchone()
            else:
                query = """
                    SELECT COUNT(*) AS total_queries,
                           SUM(CASE WHEN COALESCE(cache_layer, '') NOT IN ('', 'none') THEN 1 ELSE 0 END) AS cache_hits
                    FROM audit_log
                    WHERE created_at >= ?
                      AND tenant_id = ?
                      AND status = 'success'
                """
                conn = _sqlite_connect(self.db_path)
                try:
                    row = conn.execute(query, (cutoff, tenant_id)).fetchone()
                finally:
                    conn.close()
        except Exception:
            return out
        if not row:
            return out
        out["queries_this_month"] = int(row["total_queries"] or 0)
        out["cache_hits_this_month"] = int(row["cache_hits"] or 0)
        return out

    def _cost_summary_sqlite(self, out: dict[str, Any], today_cutoff: str, seven_day_cutoff: str, tenant_id: str) -> dict[str, Any]:
        conn = _sqlite_connect(self.db_path)
        try:
            today_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0) AS total_cost, COUNT(*) AS total_queries FROM audit_log WHERE created_at >= ? AND tenant_id = ?",
                (today_cutoff, tenant_id),
            ).fetchone()
            self._fill_cost_rows(out, conn, today_row, today_cutoff, seven_day_cutoff, tenant_id, "?")
        finally:
            conn.close()
        return out

    def _cost_summary_postgres(self, out: dict[str, Any], today_cutoff: str, seven_day_cutoff: str, tenant_id: str) -> dict[str, Any]:
        with _postgres_connect() as conn:
            today_row = conn.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0) AS total_cost, COUNT(*) AS total_queries FROM public.audit_log WHERE created_at >= %s AND tenant_id = %s",
                (today_cutoff, tenant_id),
            ).fetchone()
            self._fill_cost_rows(out, conn, today_row, today_cutoff, seven_day_cutoff, tenant_id, "%s")
        return out

    def _fill_cost_rows(self, out: dict[str, Any], conn: Any, today_row: Any, today_cutoff: str, seven_day_cutoff: str, tenant_id: str, ph: str) -> None:
        table_name = "public.audit_log" if self.is_postgres else "audit_log"
        if today_row:
            cost_today = float(today_row["total_cost"] or 0.0)
            queries_today = int(today_row["total_queries"] or 0)
            out["cost_total_usd_today"] = round(cost_today, 6)
            out["cost_per_query_today"] = round(cost_today / queries_today, 8) if queries_today else 0.0

        row = conn.execute(
            f"SELECT COALESCE(SUM(estimated_cost_usd), 0) AS total_cost FROM {table_name} WHERE created_at >= {ph} AND tenant_id = {ph}",
            (seven_day_cutoff, tenant_id),
        ).fetchone()
        if row:
            out["cost_total_usd_7d"] = round(float(row["total_cost"] or 0.0), 6)

        for key, cutoff in (("cost_by_tier_today", today_cutoff), ("cost_by_tier_7d", seven_day_cutoff)):
            rows = conn.execute(
                f"""
                SELECT COALESCE(NULLIF(llm_tier, ''), 'untiered') AS tier,
                       COALESCE(SUM(estimated_cost_usd), 0) AS cost
                FROM {table_name} WHERE created_at >= {ph} AND tenant_id = {ph}
                GROUP BY tier
                """,
                (cutoff, tenant_id),
            ).fetchall()
            out[key] = {row["tier"]: round(float(row["cost"] or 0.0), 6) for row in rows}

        rows = conn.execute(
            f"""
            SELECT COALESCE(NULLIF(decision_mode, ''), 'unset') AS mode, COUNT(*) AS n
            FROM {table_name} WHERE created_at >= {ph} AND tenant_id = {ph}
            GROUP BY mode
            """,
            (seven_day_cutoff, tenant_id),
        ).fetchall()
        out["decision_mode_counts"] = {row["mode"]: int(row["n"]) for row in rows}

        rows = conn.execute(
            f"""
            SELECT COALESCE(NULLIF(cache_layer, ''), 'none') AS layer, COUNT(*) AS n
            FROM {table_name} WHERE created_at >= {ph} AND tenant_id = {ph}
            GROUP BY layer
            """,
            (seven_day_cutoff, tenant_id),
        ).fetchall()
        out["cache_layer_counts"] = {row["layer"]: int(row["n"]) for row in rows}

    def recent_positive_feedback(self, limit: int = 500) -> list[dict[str, Any]]:
        tenant_id = _current_tenant_id()
        if self.is_postgres:
            query = """
                SELECT f.tenant_id, f.query_id, f.question, f.sql, f.user_id
                FROM public.feedback f
                WHERE f.rating = 'up'
                  AND f.tenant_id = %s
                  AND COALESCE(f.question, '') <> ''
                  AND COALESCE(f.sql, '') <> ''
                ORDER BY f.id DESC
                LIMIT %s
            """
            with _postgres_connect() as conn:
                rows = conn.execute(query, (tenant_id, int(limit))).fetchall()
        else:
            query = """
                SELECT f.tenant_id, f.query_id, f.question, f.sql, f.user_id
                FROM feedback f
                WHERE f.rating = 'up'
                  AND f.tenant_id = ?
                  AND COALESCE(f.question, '') <> ''
                  AND COALESCE(f.sql, '') <> ''
                ORDER BY f.id DESC
                LIMIT ?
            """
            conn = _sqlite_connect(self.db_path)
            try:
                rows = conn.execute(query, (tenant_id, int(limit))).fetchall()
            finally:
                conn.close()
        return [dict(row) for row in rows]

    def purge_audit_log(self, days: int) -> int:
        if days <= 0:
            return 0
        cutoff = (utcnow() - timedelta(days=days)).isoformat() + "Z"
        if self.is_postgres:
            with _postgres_connect() as conn:
                cursor = conn.execute("DELETE FROM public.audit_log WHERE created_at < %s", (cutoff,))
                return cursor.rowcount or 0
        conn = _sqlite_connect(self.db_path)
        try:
            cursor = conn.execute("DELETE FROM audit_log WHERE created_at < ?", (cutoff,))
            conn.commit()
            return cursor.rowcount or 0
        finally:
            conn.close()

    def consume_demo_ip_quota(self, client_ip: str, default_limit: int) -> dict[str, Any]:
        ip = str(client_ip or "").strip() or "unknown"
        limit = max(int(default_limit), 1)
        if self.is_postgres:
            return self._consume_demo_ip_quota_postgres(ip, limit)
        return self._consume_demo_ip_quota_sqlite(ip, limit)

    def get_demo_ip_usage(self, client_ip: str, default_limit: int) -> dict[str, Any]:
        ip = str(client_ip or "").strip() or "unknown"
        limit = max(int(default_limit), 1)
        if self.is_postgres:
            with _postgres_connect() as conn:
                row = conn.execute(
                    """
                    SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                    FROM public.demo_ip_usage WHERE client_ip = %s
                    """,
                    (ip,),
                ).fetchone()
        else:
            conn = _sqlite_connect(self.db_path)
            try:
                row = conn.execute(
                    """
                    SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                    FROM demo_ip_usage WHERE client_ip = ?
                    """,
                    (ip,),
                ).fetchone()
            finally:
                conn.close()

        used = int(row["request_count"] or 0) if row else 0
        effective_limit = int(row["max_requests_override"]) if row and row["max_requests_override"] is not None else limit
        return {
            "client_ip": ip,
            "used": used,
            "limit": max(effective_limit, 1),
            "remaining": max(max(effective_limit, 1) - used, 0),
            "first_seen_at": row["first_seen_at"] if row else None,
            "updated_at": row["updated_at"] if row else None,
        }

    def set_demo_ip_override(self, client_ip: str, max_requests: int) -> dict[str, Any]:
        ip = str(client_ip or "").strip() or "unknown"
        override = max(int(max_requests), 1)
        now = utcnow_iso()
        if self.is_postgres:
            with _postgres_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO public.demo_ip_usage (client_ip, request_count, max_requests_override, first_seen_at, updated_at)
                    VALUES (%s, 0, %s, %s, %s)
                    ON CONFLICT (client_ip)
                    DO UPDATE SET max_requests_override = EXCLUDED.max_requests_override, updated_at = EXCLUDED.updated_at
                    """,
                    (ip, override, now, now),
                )
        else:
            conn = _sqlite_connect(self.db_path)
            try:
                conn.execute(
                    """
                    INSERT INTO demo_ip_usage (client_ip, request_count, max_requests_override, first_seen_at, updated_at)
                    VALUES (?, 0, ?, ?, ?)
                    ON CONFLICT(client_ip)
                    DO UPDATE SET max_requests_override = excluded.max_requests_override, updated_at = excluded.updated_at
                    """,
                    (ip, override, now, now),
                )
                conn.commit()
            finally:
                conn.close()
        return self.get_demo_ip_usage(ip, override)

    def reset_demo_ip_usage(self, client_ip: str) -> None:
        ip = str(client_ip or "").strip() or "unknown"
        if self.is_postgres:
            with _postgres_connect() as conn:
                conn.execute("DELETE FROM public.demo_ip_usage WHERE client_ip = %s", (ip,))
            return
        conn = _sqlite_connect(self.db_path)
        try:
            conn.execute("DELETE FROM demo_ip_usage WHERE client_ip = ?", (ip,))
            conn.commit()
        finally:
            conn.close()

    def list_demo_ip_usage(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(int(limit), 1)
        if self.is_postgres:
            with _postgres_connect() as conn:
                rows = conn.execute(
                    """
                    SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                    FROM public.demo_ip_usage
                    ORDER BY updated_at DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                ).fetchall()
        else:
            conn = _sqlite_connect(self.db_path)
            try:
                rows = conn.execute(
                    """
                    SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                    FROM demo_ip_usage
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
            finally:
                conn.close()
        return [dict(row) for row in rows]

    def _consume_demo_ip_quota_sqlite(self, client_ip: str, default_limit: int) -> dict[str, Any]:
        now = utcnow_iso()
        conn = _sqlite_connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT request_count, max_requests_override, first_seen_at, updated_at
                FROM demo_ip_usage WHERE client_ip = ?
                """,
                (client_ip,),
            ).fetchone()
            used = int(row["request_count"] or 0) if row else 0
            effective_limit = int(row["max_requests_override"]) if row and row["max_requests_override"] is not None else default_limit
            effective_limit = max(effective_limit, 1)
            if used >= effective_limit:
                conn.rollback()
                return {
                    "allowed": False,
                    "client_ip": client_ip,
                    "used": used,
                    "limit": effective_limit,
                    "remaining": 0,
                    "first_seen_at": row["first_seen_at"] if row else None,
                    "updated_at": row["updated_at"] if row else None,
                }

            if row:
                conn.execute(
                    "UPDATE demo_ip_usage SET request_count = ?, updated_at = ? WHERE client_ip = ?",
                    (used + 1, now, client_ip),
                )
                first_seen_at = row["first_seen_at"]
            else:
                conn.execute(
                    """
                    INSERT INTO demo_ip_usage (client_ip, request_count, max_requests_override, first_seen_at, updated_at)
                    VALUES (?, 1, NULL, ?, ?)
                    """,
                    (client_ip, now, now),
                )
                first_seen_at = now
            conn.commit()
            return {
                "allowed": True,
                "client_ip": client_ip,
                "used": used + 1,
                "limit": effective_limit,
                "remaining": max(effective_limit - (used + 1), 0),
                "first_seen_at": first_seen_at,
                "updated_at": now,
            }
        finally:
            conn.close()

    def _consume_demo_ip_quota_postgres(self, client_ip: str, default_limit: int) -> dict[str, Any]:
        now = utcnow_iso()
        with _postgres_connect() as conn:
            row = conn.execute(
                """
                SELECT request_count, max_requests_override, first_seen_at, updated_at
                FROM public.demo_ip_usage
                WHERE client_ip = %s
                FOR UPDATE
                """,
                (client_ip,),
            ).fetchone()
            used = int(row["request_count"] or 0) if row else 0
            effective_limit = int(row["max_requests_override"]) if row and row["max_requests_override"] is not None else default_limit
            effective_limit = max(effective_limit, 1)
            if used >= effective_limit:
                return {
                    "allowed": False,
                    "client_ip": client_ip,
                    "used": used,
                    "limit": effective_limit,
                    "remaining": 0,
                    "first_seen_at": row["first_seen_at"] if row else None,
                    "updated_at": row["updated_at"] if row else None,
                }

            if row:
                conn.execute(
                    "UPDATE public.demo_ip_usage SET request_count = %s, updated_at = %s WHERE client_ip = %s",
                    (used + 1, now, client_ip),
                )
                first_seen_at = row["first_seen_at"]
            else:
                conn.execute(
                    """
                    INSERT INTO public.demo_ip_usage (client_ip, request_count, max_requests_override, first_seen_at, updated_at)
                    VALUES (%s, 1, NULL, %s, %s)
                    """,
                    (client_ip, now, now),
                )
                first_seen_at = now
            return {
                "allowed": True,
                "client_ip": client_ip,
                "used": used + 1,
                "limit": effective_limit,
                "remaining": max(effective_limit - (used + 1), 0),
                "first_seen_at": first_seen_at,
                "updated_at": now,
            }
