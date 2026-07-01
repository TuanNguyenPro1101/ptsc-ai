"""Artifact store — tenant-scoped CRUD for AI-generated artifacts.

Mirrors document_store.py pattern: _connect() for Postgres, _current_tenant_id()
for tenant resolution. Artifacts live in control-plane (public schema / main sqlite).

Artifacts capture AI agent output (investigations, data health reports) with
evidence chains and execution lineage for governance and auditability.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from config import settings
from request_context import get_current_org_id, get_current_user_id

ARTIFACT_TYPES = ("investigation", "data_health", "import_plan", "web_fusion", "board_pack", "monthly_close")
ARTIFACT_STATUSES = ("pending", "saved", "failed", "archived", "degraded")
EVIDENCE_SOURCE_TYPES = ("sql", "rag", "metric", "web")

# Recurring artifact series (moat #3 — cadence). A series is a durable, period-keyed
# deliverable that produces an artifact each period; distinct from briefing_* (email
# digests on a wall-clock cadence). `kind` is the artifact `type` a run produces.
SERIES_KINDS = ("board_pack", "monthly_close", "data_health")
SERIES_FREQUENCIES = ("monthly", "quarterly")
SERIES_RUN_STATUSES = ("pending", "saved", "failed", "degraded")


@dataclass
class Artifact:
    id: str
    tenant_id: str
    type: str
    title: str
    status: str = "saved"
    summary: str | None = None
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    content: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    lineage: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "type": self.type,
            "title": self.title,
            "status": self.status,
            "summary": self.summary,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if self.content is not None:
            d["content"] = self.content
        if self.evidence:
            d["evidence"] = self.evidence
        if self.lineage:
            d["lineage"] = self.lineage
        return d


def _current_tenant_id(tenant_id: str | None = None) -> str:
    resolved = str(tenant_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


def _generate_id() -> str:
    return f"art_{uuid.uuid4().hex[:16]}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# SQLite backend (local / tests)
# ---------------------------------------------------------------------------

def _connect_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_artifact_tables_sqlite(conn: sqlite3.Connection) -> None:
    """Create artifact tables if missing (idempotent)."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS artifacts (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'saved',
            summary TEXT,
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_artifacts_tenant ON artifacts(tenant_id);
        CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_type ON artifacts(tenant_id, type);

        CREATE TABLE IF NOT EXISTS artifact_content (
            artifact_id TEXT PRIMARY KEY,
            content_json TEXT NOT NULL DEFAULT '{}',
            generated_by_capability TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            prompt_version TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS artifact_evidence (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artifact_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_ref TEXT NOT NULL DEFAULT '',
            citation TEXT NOT NULL DEFAULT '',
            confidence REAL
        );
        CREATE INDEX IF NOT EXISTS idx_artifact_evidence_artifact ON artifact_evidence(artifact_id);

        CREATE TABLE IF NOT EXISTS artifact_lineage (
            artifact_id TEXT PRIMARY KEY,
            query_id TEXT NOT NULL DEFAULT '',
            semantic_version TEXT NOT NULL DEFAULT '',
            dataset_version TEXT NOT NULL DEFAULT '',
            cache_key TEXT NOT NULL DEFAULT '',
            prompt_version TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS artifact_series (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            frequency TEXT NOT NULL DEFAULT 'monthly',
            enabled INTEGER NOT NULL DEFAULT 0,
            owner_user_id TEXT NOT NULL DEFAULT '',
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant ON artifact_series(tenant_id);
        CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant_enabled ON artifact_series(tenant_id, enabled);

        CREATE TABLE IF NOT EXISTS artifact_series_run (
            id TEXT PRIMARY KEY,
            series_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            period_key TEXT NOT NULL,
            artifact_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            data_as_of TEXT,
            batch_id TEXT NOT NULL DEFAULT '',
            error TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (series_id, period_key)
        );
        CREATE INDEX IF NOT EXISTS idx_artifact_series_run_series ON artifact_series_run(series_id);
        CREATE INDEX IF NOT EXISTS idx_artifact_series_run_tenant ON artifact_series_run(tenant_id);
    """)


# ---------------------------------------------------------------------------
# Postgres backend (prod)
# ---------------------------------------------------------------------------

# Postgres DDL (mirrors infra/postgres/init/014_artifacts.sql). The init script
# only runs on a FRESH Postgres; existing prod tenants (Supabase) need the tables
# ensured at runtime — same proven pattern document_store.py uses for `documents`.
_PG_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS public.artifacts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'saved',
    summary TEXT,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant ON public.artifacts(tenant_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_type ON public.artifacts(tenant_id, type);
CREATE INDEX IF NOT EXISTS idx_artifacts_tenant_status ON public.artifacts(tenant_id, status);
CREATE TABLE IF NOT EXISTS public.artifact_content (
    artifact_id TEXT PRIMARY KEY REFERENCES public.artifacts(id) ON DELETE CASCADE,
    content_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    generated_by_capability TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS public.artifact_evidence (
    id SERIAL PRIMARY KEY,
    artifact_id TEXT NOT NULL REFERENCES public.artifacts(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    source_ref TEXT NOT NULL DEFAULT '',
    citation TEXT NOT NULL DEFAULT '',
    confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_artifact_evidence_artifact ON public.artifact_evidence(artifact_id);
CREATE TABLE IF NOT EXISTS public.artifact_lineage (
    artifact_id TEXT PRIMARY KEY REFERENCES public.artifacts(id) ON DELETE CASCADE,
    query_id TEXT NOT NULL DEFAULT '',
    semantic_version TEXT NOT NULL DEFAULT '',
    dataset_version TEXT NOT NULL DEFAULT '',
    cache_key TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS public.artifact_series (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('board_pack', 'monthly_close', 'data_health')),
    title TEXT NOT NULL,
    frequency TEXT NOT NULL DEFAULT 'monthly' CHECK (frequency IN ('monthly', 'quarterly')),
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    owner_user_id TEXT NOT NULL DEFAULT '',
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant ON public.artifact_series(tenant_id);
CREATE INDEX IF NOT EXISTS idx_artifact_series_tenant_enabled ON public.artifact_series(tenant_id, enabled);
CREATE TABLE IF NOT EXISTS public.artifact_series_run (
    id TEXT PRIMARY KEY,
    series_id TEXT NOT NULL REFERENCES public.artifact_series(id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    artifact_id TEXT REFERENCES public.artifacts(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'saved', 'failed', 'degraded')),
    data_as_of TIMESTAMPTZ,
    batch_id TEXT NOT NULL DEFAULT '',
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (series_id, period_key)
);
CREATE INDEX IF NOT EXISTS idx_artifact_series_run_series ON public.artifact_series_run(series_id);
CREATE INDEX IF NOT EXISTS idx_artifact_series_run_tenant ON public.artifact_series_run(tenant_id);
"""

_pg_tables_ensured = False


def _ensure_pg_tables(database_url: str) -> None:
    """Create artifact tables on Postgres if missing (idempotent, once/process)."""
    global _pg_tables_ensured
    if _pg_tables_ensured:
        return
    from postgres_pool import acquire_public
    with acquire_public(database_url) as conn:
        conn.execute(_PG_TABLES_SQL)
        conn.execute(
            f"""
DO $$
DECLARE
    rec RECORD;
BEGIN
    FOR rec IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.artifacts'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%type%'
    LOOP
        EXECUTE format('ALTER TABLE public.artifacts DROP CONSTRAINT %I', rec.conname);
    END LOOP;

    FOR rec IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.artifacts'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%status%'
    LOOP
        EXECUTE format('ALTER TABLE public.artifacts DROP CONSTRAINT %I', rec.conname);
    END LOOP;

    FOR rec IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'public.artifact_evidence'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%source_type%'
    LOOP
        EXECUTE format('ALTER TABLE public.artifact_evidence DROP CONSTRAINT %I', rec.conname);
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.artifacts'::regclass AND conname = 'artifacts_type_check'
    ) THEN
        ALTER TABLE public.artifacts
        ADD CONSTRAINT artifacts_type_check
        CHECK (type IN {ARTIFACT_TYPES!r});
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.artifacts'::regclass AND conname = 'artifacts_status_check'
    ) THEN
        ALTER TABLE public.artifacts
        ADD CONSTRAINT artifacts_status_check
        CHECK (status IN {ARTIFACT_STATUSES!r});
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.artifact_evidence'::regclass AND conname = 'artifact_evidence_source_type_check'
    ) THEN
        ALTER TABLE public.artifact_evidence
        ADD CONSTRAINT artifact_evidence_source_type_check
        CHECK (source_type IN {EVIDENCE_SOURCE_TYPES!r});
    END IF;
END$$;
"""
        )
    _pg_tables_ensured = True


def _connect_postgres():
    """Yield a pooled Postgres connection for artifact store (control-plane)."""
    from postgres_pool import acquire_public
    database_url = str(settings.DATABASE_URL or "").strip()
    if not database_url:
        raise RuntimeError("Artifact store requires DATABASE_URL for Postgres mode")
    _ensure_pg_tables(database_url)
    return acquire_public(database_url)


def _is_postgres() -> bool:
    return str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres"


def _validate_artifact_type(value: str) -> str:
    normalized = str(value or "").strip()
    if normalized not in ARTIFACT_TYPES:
        raise ValueError(f"Unsupported artifact type: {normalized}")
    return normalized


def _validate_artifact_status(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in ARTIFACT_STATUSES:
        raise ValueError(f"Unsupported artifact status: {normalized}")
    return normalized


# ---------------------------------------------------------------------------
# CRUD operations
# ---------------------------------------------------------------------------

def create_artifact(
    *,
    type: str,
    title: str,
    status: str = "saved",
    summary: str | None = None,
    content_json: dict[str, Any] | None = None,
    generated_by_capability: str = "",
    model: str = "",
    prompt_version: str = "",
    evidence: list[dict[str, Any]] | None = None,
    lineage: dict[str, Any] | None = None,
    tenant_id: str | None = None,
    created_by: str | None = None,
) -> Artifact:
    """Create an artifact with optional content, evidence, and lineage."""
    validated_type = _validate_artifact_type(type)
    validated_status = _validate_artifact_status(status)
    resolved_tenant = _current_tenant_id(tenant_id)
    resolved_creator = created_by or get_current_user_id("agent")
    artifact_id = _generate_id()
    now = _now_iso()

    if _is_postgres():
        result = _create_artifact_pg(
            artifact_id=artifact_id,
            tenant_id=resolved_tenant,
            type=validated_type,
            title=title,
            status=validated_status,
            summary=summary,
            content_json=content_json or {},
            generated_by_capability=generated_by_capability,
            model=model,
            prompt_version=prompt_version,
            evidence=evidence or [],
            lineage=lineage or {},
            created_by=resolved_creator,
            now=now,
        )
    else:
        result = _create_artifact_sqlite(
            artifact_id=artifact_id,
            tenant_id=resolved_tenant,
            type=validated_type,
            title=title,
            status=validated_status,
            summary=summary,
            content_json=content_json or {},
            generated_by_capability=generated_by_capability,
            model=model,
            prompt_version=prompt_version,
            evidence=evidence or [],
            lineage=lineage or {},
            created_by=resolved_creator,
            now=now,
        )

    # Proof instrumentation
    try:
        from proof_counters import artifact_created
        artifact_created(validated_type)
    except Exception:
        pass

    return result


def _create_artifact_sqlite(
    *,
    artifact_id: str,
    tenant_id: str,
    type: str,
    title: str,
    status: str,
    summary: str | None,
    content_json: dict,
    generated_by_capability: str,
    model: str,
    prompt_version: str,
    evidence: list[dict],
    lineage: dict,
    created_by: str,
    now: str,
) -> Artifact:
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        conn.execute(
            """INSERT INTO artifacts (id, tenant_id, type, title, status, summary, created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (artifact_id, tenant_id, type, title, status, summary, created_by, now, now),
        )
        conn.execute(
            """INSERT INTO artifact_content (artifact_id, content_json, generated_by_capability, model, prompt_version)
               VALUES (?, ?, ?, ?, ?)""",
            (artifact_id, json.dumps(content_json, ensure_ascii=False), generated_by_capability, model, prompt_version),
        )
        for ev in evidence:
            conn.execute(
                """INSERT INTO artifact_evidence (artifact_id, source_type, source_ref, citation, confidence)
                   VALUES (?, ?, ?, ?, ?)""",
                (artifact_id, ev.get("source_type", ""), ev.get("source_ref", ""), ev.get("citation", ""), ev.get("confidence")),
            )
        if lineage:
            conn.execute(
                """INSERT INTO artifact_lineage (artifact_id, query_id, semantic_version, dataset_version, cache_key, prompt_version)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (artifact_id, lineage.get("query_id", ""), lineage.get("semantic_version", ""),
                 lineage.get("dataset_version", ""), lineage.get("cache_key", ""), lineage.get("prompt_version", "")),
            )
        conn.commit()
    finally:
        conn.close()

    return Artifact(
        id=artifact_id, tenant_id=tenant_id, type=type, title=title,
        status=status, summary=summary, created_by=created_by,
        created_at=now, updated_at=now, content=content_json,
        evidence=evidence, lineage=lineage or None,
    )


def _create_artifact_pg(
    *,
    artifact_id: str,
    tenant_id: str,
    type: str,
    title: str,
    status: str,
    summary: str | None,
    content_json: dict,
    generated_by_capability: str,
    model: str,
    prompt_version: str,
    evidence: list[dict],
    lineage: dict,
    created_by: str,
    now: str,
) -> Artifact:
    with _connect_postgres() as conn:
        conn.execute(
            """INSERT INTO public.artifacts (id, tenant_id, type, title, status, summary, created_by, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s::timestamptz, %s::timestamptz)""",
            (artifact_id, tenant_id, type, title, status, summary, created_by, now, now),
        )
        conn.execute(
            """INSERT INTO public.artifact_content (artifact_id, content_json, generated_by_capability, model, prompt_version)
               VALUES (%s, %s::jsonb, %s, %s, %s)""",
            (artifact_id, json.dumps(content_json, ensure_ascii=False), generated_by_capability, model, prompt_version),
        )
        for ev in evidence:
            conn.execute(
                """INSERT INTO public.artifact_evidence (artifact_id, source_type, source_ref, citation, confidence)
                   VALUES (%s, %s, %s, %s, %s)""",
                (artifact_id, ev.get("source_type", ""), ev.get("source_ref", ""), ev.get("citation", ""), ev.get("confidence")),
            )
        if lineage:
            conn.execute(
                """INSERT INTO public.artifact_lineage (artifact_id, query_id, semantic_version, dataset_version, cache_key, prompt_version)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (artifact_id, lineage.get("query_id", ""), lineage.get("semantic_version", ""),
                 lineage.get("dataset_version", ""), lineage.get("cache_key", ""), lineage.get("prompt_version", "")),
            )

    return Artifact(
        id=artifact_id, tenant_id=tenant_id, type=type, title=title,
        status=status, summary=summary, created_by=created_by,
        created_at=now, updated_at=now, content=content_json,
        evidence=evidence, lineage=lineage or None,
    )


def update_artifact(
    artifact_id: str,
    *,
    tenant_id: str | None = None,
    title: str | None = None,
    status: str | None = None,
    summary: str | None = None,
    content_json: dict[str, Any] | None = None,
    generated_by_capability: str = "",
    model: str = "",
    prompt_version: str = "",
    evidence: list[dict[str, Any]] | None = None,
    lineage: dict[str, Any] | None = None,
) -> Artifact | None:
    current = get_artifact(artifact_id, tenant_id=tenant_id)
    if current is None:
        return None

    resolved_tenant = _current_tenant_id(tenant_id)
    next_title = title or current.title
    next_status = _validate_artifact_status(status or current.status)
    next_summary = summary if summary is not None else current.summary
    next_content = content_json if content_json is not None else (current.content or {})
    next_evidence = evidence if evidence is not None else list(current.evidence or [])
    next_lineage = lineage if lineage is not None else (current.lineage or {})
    now = _now_iso()

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """
                UPDATE public.artifacts
                SET title = %s, status = %s, summary = %s, updated_at = %s::timestamptz
                WHERE id = %s AND tenant_id = %s
                """,
                (next_title, next_status, next_summary, now, artifact_id, resolved_tenant),
            )
            conn.execute(
                """
                INSERT INTO public.artifact_content (artifact_id, content_json, generated_by_capability, model, prompt_version)
                VALUES (%s, %s::jsonb, %s, %s, %s)
                ON CONFLICT (artifact_id)
                DO UPDATE SET
                    content_json = EXCLUDED.content_json,
                    generated_by_capability = EXCLUDED.generated_by_capability,
                    model = EXCLUDED.model,
                    prompt_version = EXCLUDED.prompt_version
                """,
                (
                    artifact_id,
                    json.dumps(next_content, ensure_ascii=False),
                    generated_by_capability,
                    model,
                    prompt_version,
                ),
            )
            conn.execute("DELETE FROM public.artifact_evidence WHERE artifact_id = %s", (artifact_id,))
            for ev in next_evidence:
                conn.execute(
                    """
                    INSERT INTO public.artifact_evidence (artifact_id, source_type, source_ref, citation, confidence)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        artifact_id,
                        ev.get("source_type", ""),
                        ev.get("source_ref", ""),
                        ev.get("citation", ""),
                        ev.get("confidence"),
                    ),
                )
            conn.execute(
                """
                INSERT INTO public.artifact_lineage (artifact_id, query_id, semantic_version, dataset_version, cache_key, prompt_version)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (artifact_id)
                DO UPDATE SET
                    query_id = EXCLUDED.query_id,
                    semantic_version = EXCLUDED.semantic_version,
                    dataset_version = EXCLUDED.dataset_version,
                    cache_key = EXCLUDED.cache_key,
                    prompt_version = EXCLUDED.prompt_version
                """,
                (
                    artifact_id,
                    next_lineage.get("query_id", ""),
                    next_lineage.get("semantic_version", ""),
                    next_lineage.get("dataset_version", ""),
                    next_lineage.get("cache_key", ""),
                    next_lineage.get("prompt_version", ""),
                ),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_artifact_tables_sqlite(conn)
            conn.execute(
                """
                UPDATE artifacts
                SET title = ?, status = ?, summary = ?, updated_at = ?
                WHERE id = ? AND tenant_id = ?
                """,
                (next_title, next_status, next_summary, now, artifact_id, resolved_tenant),
            )
            conn.execute(
                """
                INSERT INTO artifact_content (artifact_id, content_json, generated_by_capability, model, prompt_version)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id)
                DO UPDATE SET
                    content_json = excluded.content_json,
                    generated_by_capability = excluded.generated_by_capability,
                    model = excluded.model,
                    prompt_version = excluded.prompt_version
                """,
                (
                    artifact_id,
                    json.dumps(next_content, ensure_ascii=False),
                    generated_by_capability,
                    model,
                    prompt_version,
                ),
            )
            conn.execute("DELETE FROM artifact_evidence WHERE artifact_id = ?", (artifact_id,))
            for ev in next_evidence:
                conn.execute(
                    """
                    INSERT INTO artifact_evidence (artifact_id, source_type, source_ref, citation, confidence)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        artifact_id,
                        ev.get("source_type", ""),
                        ev.get("source_ref", ""),
                        ev.get("citation", ""),
                        ev.get("confidence"),
                    ),
                )
            conn.execute(
                """
                INSERT INTO artifact_lineage (artifact_id, query_id, semantic_version, dataset_version, cache_key, prompt_version)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(artifact_id)
                DO UPDATE SET
                    query_id = excluded.query_id,
                    semantic_version = excluded.semantic_version,
                    dataset_version = excluded.dataset_version,
                    cache_key = excluded.cache_key,
                    prompt_version = excluded.prompt_version
                """,
                (
                    artifact_id,
                    next_lineage.get("query_id", ""),
                    next_lineage.get("semantic_version", ""),
                    next_lineage.get("dataset_version", ""),
                    next_lineage.get("cache_key", ""),
                    next_lineage.get("prompt_version", ""),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return get_artifact(artifact_id, tenant_id=resolved_tenant)


def get_artifact(artifact_id: str, *, tenant_id: str | None = None) -> Artifact | None:
    """Get a single artifact by ID, scoped to tenant."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        return _get_artifact_pg(artifact_id, resolved_tenant)
    return _get_artifact_sqlite(artifact_id, resolved_tenant)


def _get_artifact_sqlite(artifact_id: str, tenant_id: str) -> Artifact | None:
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        row = conn.execute(
            "SELECT * FROM artifacts WHERE id = ? AND tenant_id = ?",
            (artifact_id, tenant_id),
        ).fetchone()
        if not row:
            return None

        content_row = conn.execute(
            "SELECT * FROM artifact_content WHERE artifact_id = ?", (artifact_id,)
        ).fetchone()
        evidence_rows = conn.execute(
            "SELECT * FROM artifact_evidence WHERE artifact_id = ?", (artifact_id,)
        ).fetchall()
        lineage_row = conn.execute(
            "SELECT * FROM artifact_lineage WHERE artifact_id = ?", (artifact_id,)
        ).fetchone()
    finally:
        conn.close()

    content = None
    if content_row:
        try:
            content = json.loads(content_row["content_json"])
        except (json.JSONDecodeError, TypeError):
            content = {}

    evidence = [
        {"source_type": e["source_type"], "source_ref": e["source_ref"],
         "citation": e["citation"], "confidence": e["confidence"]}
        for e in evidence_rows
    ]

    lineage = None
    if lineage_row:
        lineage = {
            "query_id": lineage_row["query_id"],
            "semantic_version": lineage_row["semantic_version"],
            "dataset_version": lineage_row["dataset_version"],
            "cache_key": lineage_row["cache_key"],
            "prompt_version": lineage_row["prompt_version"],
        }

    return Artifact(
        id=row["id"], tenant_id=row["tenant_id"], type=row["type"],
        title=row["title"], status=row["status"], summary=row["summary"],
        created_by=row["created_by"], created_at=row["created_at"],
        updated_at=row["updated_at"], content=content,
        evidence=evidence, lineage=lineage,
    )


def _get_artifact_pg(artifact_id: str, tenant_id: str) -> Artifact | None:
    with _connect_postgres() as conn:
        row = conn.execute(
            "SELECT * FROM public.artifacts WHERE id = %s AND tenant_id = %s",
            (artifact_id, tenant_id),
        ).fetchone()
        if not row:
            return None

        content_row = conn.execute(
            "SELECT * FROM public.artifact_content WHERE artifact_id = %s", (artifact_id,)
        ).fetchone()
        evidence_rows = conn.execute(
            "SELECT * FROM public.artifact_evidence WHERE artifact_id = %s", (artifact_id,)
        ).fetchall()
        lineage_row = conn.execute(
            "SELECT * FROM public.artifact_lineage WHERE artifact_id = %s", (artifact_id,)
        ).fetchone()

    content = None
    if content_row:
        c = content_row.get("content_json") or content_row.get("content_json", {})
        content = c if isinstance(c, dict) else json.loads(c) if isinstance(c, str) else {}

    evidence = [
        {"source_type": e["source_type"], "source_ref": e["source_ref"],
         "citation": e["citation"], "confidence": e["confidence"]}
        for e in evidence_rows
    ]

    lineage = None
    if lineage_row:
        lineage = {
            "query_id": lineage_row["query_id"],
            "semantic_version": lineage_row["semantic_version"],
            "dataset_version": lineage_row["dataset_version"],
            "cache_key": lineage_row["cache_key"],
            "prompt_version": lineage_row["prompt_version"],
        }

    return Artifact(
        id=row["id"], tenant_id=row["tenant_id"], type=row["type"],
        title=row["title"], status=row["status"], summary=row.get("summary"),
        created_by=row["created_by"], created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]), content=content,
        evidence=evidence, lineage=lineage,
    )


def list_artifacts(*, type: str | None = None, tenant_id: str | None = None) -> list[dict[str, Any]]:
    """List artifacts for a tenant, optionally filtered by type."""
    resolved_tenant = _current_tenant_id(tenant_id)

    if _is_postgres():
        return _list_artifacts_pg(resolved_tenant, type)
    return _list_artifacts_sqlite(resolved_tenant, type)


def _list_artifacts_sqlite(tenant_id: str, type_filter: str | None) -> list[dict[str, Any]]:
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        if type_filter:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE tenant_id = ? AND type = ? ORDER BY created_at DESC",
                (tenant_id, type_filter),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE tenant_id = ? ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": r["id"], "type": r["type"], "title": r["title"],
            "status": r["status"], "summary": r["summary"],
            "created_by": r["created_by"], "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def _list_artifacts_pg(tenant_id: str, type_filter: str | None) -> list[dict[str, Any]]:
    with _connect_postgres() as conn:
        if type_filter:
            rows = conn.execute(
                "SELECT * FROM public.artifacts WHERE tenant_id = %s AND type = %s ORDER BY created_at DESC",
                (tenant_id, type_filter),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM public.artifacts WHERE tenant_id = %s ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()

    return [
        {
            "id": r["id"], "type": r["type"], "title": r["title"],
            "status": r["status"], "summary": r.get("summary"),
            "created_by": r["created_by"], "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]


def archive_artifact(artifact_id: str, *, tenant_id: str | None = None) -> bool:
    """Archive an artifact. Returns True if found and archived."""
    resolved_tenant = _current_tenant_id(tenant_id)
    now = _now_iso()

    if _is_postgres():
        return _archive_artifact_pg(artifact_id, resolved_tenant, now)
    return _archive_artifact_sqlite(artifact_id, resolved_tenant, now)


def _archive_artifact_sqlite(artifact_id: str, tenant_id: str, now: str) -> bool:
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        cur = conn.execute(
            "UPDATE artifacts SET status = 'archived', updated_at = ? WHERE id = ? AND tenant_id = ?",
            (now, artifact_id, tenant_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _archive_artifact_pg(artifact_id: str, tenant_id: str, now: str) -> bool:
    with _connect_postgres() as conn:
        cur = conn.execute(
            "UPDATE public.artifacts SET status = 'archived', updated_at = %s::timestamptz WHERE id = %s AND tenant_id = %s",
            (now, artifact_id, tenant_id),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Artifact series (recurring cadence) — data model + idempotency ledger
# ---------------------------------------------------------------------------
# `artifact_series` defines a recurring, durable deliverable (board_pack /
# monthly_close / data_health) on a period cadence. `artifact_series_run` is the
# per-period idempotency ledger (UNIQUE(series_id, period_key)) linking each
# period to the artifact it produced. Distinct from briefing_* (email digests
# keyed on a wall-clock slot): period-keyed, control-plane, artifact-linked.

def _generate_series_id() -> str:
    return f"ser_{uuid.uuid4().hex[:16]}"


def _generate_series_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:16]}"


def _validate_series_kind(value: str) -> str:
    normalized = str(value or "").strip()
    if normalized not in SERIES_KINDS:
        raise ValueError(f"Unsupported series kind: {normalized}")
    return normalized


def _validate_series_frequency(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in SERIES_FREQUENCIES:
        raise ValueError(f"Unsupported series frequency: {normalized}")
    return normalized


def _validate_series_run_status(value: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in SERIES_RUN_STATUSES:
        raise ValueError(f"Unsupported series run status: {normalized}")
    return normalized


def _series_row_to_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["enabled"] = bool(d.get("enabled"))
    cfg = d.pop("config_json", None)
    if isinstance(cfg, str):
        try:
            d["config"] = json.loads(cfg) if cfg else {}
        except (json.JSONDecodeError, TypeError):
            d["config"] = {}
    else:
        d["config"] = cfg or {}
    d["created_at"] = str(d.get("created_at") or "")
    d["updated_at"] = str(d.get("updated_at") or "")
    return d


def _series_run_row_to_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["created_at"] = str(d.get("created_at") or "")
    if d.get("data_as_of") is not None:
        d["data_as_of"] = str(d["data_as_of"])
    return d


def create_series(
    *,
    kind: str,
    title: str,
    frequency: str = "monthly",
    enabled: bool = False,
    owner_user_id: str = "",
    config: dict[str, Any] | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Create a recurring artifact series definition."""
    validated_kind = _validate_series_kind(kind)
    validated_freq = _validate_series_frequency(frequency)
    resolved_tenant = _current_tenant_id(tenant_id)
    series_id = _generate_series_id()
    now = _now_iso()
    config_str = json.dumps(config or {}, ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """INSERT INTO public.artifact_series
                       (id, tenant_id, kind, title, frequency, enabled, owner_user_id, config_json, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::timestamptz, %s::timestamptz)""",
                (series_id, resolved_tenant, validated_kind, title, validated_freq,
                 bool(enabled), owner_user_id, config_str, now, now),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_artifact_tables_sqlite(conn)
            conn.execute(
                """INSERT INTO artifact_series
                       (id, tenant_id, kind, title, frequency, enabled, owner_user_id, config_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (series_id, resolved_tenant, validated_kind, title, validated_freq,
                 int(bool(enabled)), owner_user_id, config_str, now, now),
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "id": series_id, "tenant_id": resolved_tenant, "kind": validated_kind,
        "title": title, "frequency": validated_freq, "enabled": bool(enabled),
        "owner_user_id": owner_user_id, "config": config or {},
        "created_at": now, "updated_at": now,
    }


def list_series(
    *,
    enabled_only: bool = False,
    tenant_id: str | None = None,
) -> list[dict[str, Any]]:
    """List recurring artifact series for a tenant."""
    resolved_tenant = _current_tenant_id(tenant_id)
    if _is_postgres():
        with _connect_postgres() as conn:
            if enabled_only:
                rows = conn.execute(
                    """SELECT * FROM public.artifact_series
                       WHERE tenant_id = %s AND enabled = TRUE
                       ORDER BY updated_at DESC, created_at DESC""",
                    (resolved_tenant,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM public.artifact_series
                       WHERE tenant_id = %s
                       ORDER BY updated_at DESC, created_at DESC""",
                    (resolved_tenant,),
                ).fetchall()
            return [_series_row_to_dict(row) for row in rows]
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        if enabled_only:
            rows = conn.execute(
                """SELECT * FROM artifact_series
                   WHERE tenant_id = ? AND enabled = 1
                   ORDER BY updated_at DESC, created_at DESC""",
                (resolved_tenant,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT * FROM artifact_series
                   WHERE tenant_id = ?
                   ORDER BY updated_at DESC, created_at DESC""",
                (resolved_tenant,),
            ).fetchall()
        return [_series_row_to_dict(row) for row in rows]
    finally:
        conn.close()


def get_series(series_id: str, *, tenant_id: str | None = None) -> dict[str, Any] | None:
    """Get a single series definition, scoped to tenant."""
    resolved_tenant = _current_tenant_id(tenant_id)
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT * FROM public.artifact_series WHERE id = %s AND tenant_id = %s",
                (series_id, resolved_tenant),
            ).fetchone()
            return _series_row_to_dict(row) if row else None
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        row = conn.execute(
            "SELECT * FROM artifact_series WHERE id = ? AND tenant_id = ?",
            (series_id, resolved_tenant),
        ).fetchone()
        return _series_row_to_dict(row) if row else None
    finally:
        conn.close()


def update_series(
    series_id: str,
    *,
    title: str | None = None,
    frequency: str | None = None,
    enabled: bool | None = None,
    config: dict[str, Any] | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any] | None:
    resolved_tenant = _current_tenant_id(tenant_id)
    now = _now_iso()
    existing = get_series(series_id, tenant_id=resolved_tenant)
    if not existing:
        return None

    next_title = str(title or existing["title"]).strip() or str(existing["title"])
    next_frequency = _validate_series_frequency(frequency or str(existing["frequency"]))
    next_enabled = bool(existing["enabled"] if enabled is None else enabled)
    next_config = config if config is not None else dict(existing.get("config") or {})
    config_str = json.dumps(next_config, ensure_ascii=False)

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """UPDATE public.artifact_series
                   SET title = %s,
                       frequency = %s,
                       enabled = %s,
                       config_json = %s::jsonb,
                       updated_at = %s::timestamptz
                   WHERE id = %s AND tenant_id = %s""",
                (next_title, next_frequency, next_enabled, config_str, now, series_id, resolved_tenant),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_artifact_tables_sqlite(conn)
            conn.execute(
                """UPDATE artifact_series
                   SET title = ?, frequency = ?, enabled = ?, config_json = ?, updated_at = ?
                   WHERE id = ? AND tenant_id = ?""",
                (next_title, next_frequency, int(next_enabled), config_str, now, series_id, resolved_tenant),
            )
            conn.commit()
        finally:
            conn.close()
    return get_series(series_id, tenant_id=resolved_tenant)


def delete_series(series_id: str, *, tenant_id: str | None = None) -> bool:
    resolved_tenant = _current_tenant_id(tenant_id)
    if _is_postgres():
        with _connect_postgres() as conn:
            cur = conn.execute(
                "DELETE FROM public.artifact_series WHERE id = %s AND tenant_id = %s",
                (series_id, resolved_tenant),
            )
            return cur.rowcount > 0
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        cur = conn.execute(
            "DELETE FROM artifact_series WHERE id = ? AND tenant_id = ?",
            (series_id, resolved_tenant),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_series_runs(
    *,
    series_id: str,
    tenant_id: str | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    resolved_tenant = _current_tenant_id(tenant_id)
    bounded_limit = max(min(int(limit or 12), 50), 1)
    if _is_postgres():
        with _connect_postgres() as conn:
            rows = conn.execute(
                """SELECT * FROM public.artifact_series_run
                   WHERE series_id = %s AND tenant_id = %s
                   ORDER BY created_at DESC
                   LIMIT %s""",
                (series_id, resolved_tenant, bounded_limit),
            ).fetchall()
            return [_series_run_row_to_dict(row) for row in rows]
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        rows = conn.execute(
            """SELECT * FROM artifact_series_run
               WHERE series_id = ? AND tenant_id = ?
               ORDER BY created_at DESC
               LIMIT ?""",
            (series_id, resolved_tenant, bounded_limit),
        ).fetchall()
        return [_series_run_row_to_dict(row) for row in rows]
    finally:
        conn.close()


def find_series_run_for_period(*, series_id: str, period_key: str) -> dict[str, Any] | None:
    """Idempotency primitive — the existing run for (series, period) or None.

    Keyed exactly on the UNIQUE(series_id, period_key) constraint so the cadence
    engine can do `find_series_run_for_period(...) or create_series_run(...)`.
    """
    if _is_postgres():
        with _connect_postgres() as conn:
            row = conn.execute(
                "SELECT * FROM public.artifact_series_run WHERE series_id = %s AND period_key = %s LIMIT 1",
                (series_id, period_key),
            ).fetchone()
            return _series_run_row_to_dict(row) if row else None
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        row = conn.execute(
            "SELECT * FROM artifact_series_run WHERE series_id = ? AND period_key = ? LIMIT 1",
            (series_id, period_key),
        ).fetchone()
        return _series_run_row_to_dict(row) if row else None
    finally:
        conn.close()


def create_series_run(
    *,
    series_id: str,
    period_key: str,
    tenant_id: str | None = None,
    batch_id: str = "",
) -> dict[str, Any]:
    """Create a pending run for a period. Raises on UNIQUE(series_id, period_key).

    Callers guard with find_series_run_for_period first for idempotency.
    """
    resolved_tenant = _current_tenant_id(tenant_id)
    run_id = _generate_series_run_id()
    now = _now_iso()

    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """INSERT INTO public.artifact_series_run
                       (id, series_id, tenant_id, period_key, status, batch_id, created_at)
                   VALUES (%s, %s, %s, %s, 'pending', %s, %s::timestamptz)""",
                (run_id, series_id, resolved_tenant, period_key, batch_id, now),
            )
    else:
        conn = _connect_sqlite()
        try:
            _ensure_artifact_tables_sqlite(conn)
            conn.execute(
                """INSERT INTO artifact_series_run
                       (id, series_id, tenant_id, period_key, status, batch_id, created_at)
                   VALUES (?, ?, ?, ?, 'pending', ?, ?)""",
                (run_id, series_id, resolved_tenant, period_key, batch_id, now),
            )
            conn.commit()
        finally:
            conn.close()

    return {
        "id": run_id, "series_id": series_id, "tenant_id": resolved_tenant,
        "period_key": period_key, "artifact_id": None, "status": "pending",
        "data_as_of": None, "batch_id": batch_id, "error": None, "created_at": now,
    }


def finalize_series_run(
    *,
    run_id: str,
    status: str,
    artifact_id: str | None = None,
    data_as_of: str | None = None,
    error: str | None = None,
) -> None:
    """Finalize a run — saved (clean) / degraded (held) / failed. Fail-loud status gate."""
    validated_status = _validate_series_run_status(status)
    if _is_postgres():
        with _connect_postgres() as conn:
            conn.execute(
                """UPDATE public.artifact_series_run
                   SET status = %s, artifact_id = %s, data_as_of = %s::timestamptz, error = %s
                   WHERE id = %s""",
                (validated_status, artifact_id, data_as_of, error, run_id),
            )
        return
    conn = _connect_sqlite()
    try:
        _ensure_artifact_tables_sqlite(conn)
        conn.execute(
            """UPDATE artifact_series_run
               SET status = ?, artifact_id = ?, data_as_of = ?, error = ?
               WHERE id = ?""",
            (validated_status, artifact_id, data_as_of, error, run_id),
        )
        conn.commit()
    finally:
        conn.close()


def export_artifact_html(artifact_id: str, *, tenant_id: str | None = None) -> str | None:
    """Generate a simple HTML export for an artifact (board-ready PDF source)."""
    artifact = get_artifact(artifact_id, tenant_id=tenant_id)
    if not artifact:
        return None

    evidence_html = ""
    if artifact.evidence:
        items = "".join(
            f"<li><strong>[{e['source_type']}]</strong> {e.get('citation', '')} "
            f"<em>(confidence: {e.get('confidence', 'N/A')})</em></li>"
            for e in artifact.evidence
        )
        evidence_html = f"<h2>Evidence</h2><ul>{items}</ul>"

    lineage_html = ""
    if artifact.lineage:
        lineage_items = "".join(
            f"<li><strong>{k}:</strong> {v}</li>"
            for k, v in artifact.lineage.items() if v
        )
        lineage_html = f"<h2>Lineage</h2><ul>{lineage_items}</ul>"

    content_html = ""
    if artifact.content:
        # Render content as structured sections
        findings = artifact.content.get("findings", [])
        if findings:
            finding_items = "".join(f"<li>{f}</li>" for f in findings)
            content_html += f"<h2>Findings</h2><ul>{finding_items}</ul>"
        narrative = artifact.content.get("narrative", "")
        if narrative:
            content_html += f"<h2>Analysis</h2><p>{narrative}</p>"
        recommendations = artifact.content.get("recommendations", [])
        if recommendations:
            rec_items = "".join(f"<li>{r}</li>" for r in recommendations)
            content_html += f"<h2>Recommendations</h2><ul>{rec_items}</ul>"
        # Fallback: render raw JSON for unknown structures
        if not findings and not narrative and not recommendations:
            content_html = f"<h2>Content</h2><pre>{json.dumps(artifact.content, indent=2, ensure_ascii=False)}</pre>"

    html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <title>{artifact.title}</title>
    <style>
        body {{ font-family: 'Segoe UI', Tahoma, sans-serif; max-width: 800px; margin: 40px auto; padding: 20px; color: #333; }}
        h1 {{ color: #1a56db; border-bottom: 2px solid #1a56db; padding-bottom: 8px; }}
        h2 {{ color: #374151; margin-top: 24px; }}
        .meta {{ color: #6b7280; font-size: 0.9em; margin-bottom: 24px; }}
        .meta span {{ margin-right: 16px; }}
        ul {{ line-height: 1.8; }}
        pre {{ background: #f3f4f6; padding: 16px; border-radius: 8px; overflow-x: auto; }}
        .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.8em; font-weight: 600; }}
        .badge-investigation {{ background: #dbeafe; color: #1e40af; }}
        .badge-data_health {{ background: #d1fae5; color: #065f46; }}
        .badge-import_plan {{ background: #fef3c7; color: #92400e; }}
        .badge-web_fusion {{ background: #ede9fe; color: #5b21b6; }}
    </style>
</head>
<body>
    <h1>{artifact.title}</h1>
    <div class="meta">
        <span class="badge badge-{artifact.type}">{artifact.type}</span>
        <span>Created: {artifact.created_at}</span>
        <span>By: {artifact.created_by}</span>
        <span>Status: {artifact.status}</span>
    </div>
    {f'<p><strong>Summary:</strong> {artifact.summary}</p>' if artifact.summary else ''}
    {content_html}
    {evidence_html}
    {lineage_html}
    <hr>
    <p style="font-size:0.8em;color:#9ca3af;">Generated by ORCA AI Platform</p>
</body>
</html>"""
    return html
