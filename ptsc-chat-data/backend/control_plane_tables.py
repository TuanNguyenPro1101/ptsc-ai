"""Single source of truth for control-plane table names.

Control-plane tables (artifacts, org-memory, audit, briefings, RAG documents,
feature settings, chat sessions, …) live ONLY in the ``public`` schema and are
tenant-scoped by a ``tenant_id`` / ``org_id`` column — NOT by a per-tenant
``org_<tenant>`` schema. They must be accessed via
``postgres_pool.acquire_public`` (pins ``search_path = public``) and qualified
``public.<table>`` in Postgres SQL.

This tuple is the authoritative list consumed by:
- ``tests/backend/test_no_unqualified_control_plane_reads.py`` (static CI guard),
- ``control_plane_guard.detect_control_plane_shadows`` (runtime fail-loud detector),
- ``infra/postgres/init/024_block_control_plane_shadows.sql`` + the startup
  installer (the DDL event-trigger structural lock),
- ``scripts/sweep_control_plane_shadows.py`` (ops sweep/drop).

**When you add a new control-plane store/table, add the table name here** — every
other layer reads from this list, so one edit keeps them in sync. See ADR-019.
"""

from __future__ import annotations

CONTROL_PLANE_TABLES: tuple[str, ...] = (
    # RAG document store
    "documents",
    "document_chunks",
    # Learning store
    "few_shot_examples",
    "semantic_sql_cache",
    # Artifacts (control plane v9)
    "artifacts",
    "artifact_content",
    "artifact_evidence",
    "artifact_lineage",
    # Recurring artifact series (cadence) + per-period run ledger
    "artifact_series",
    "artifact_series_run",
    # Operational store
    "audit_log",
    "feedback",
    "pilot_user_policy",
    "demo_ip_usage",
    # Briefings
    "briefing_schedule",
    "briefing_run",
    "briefing_delivery",
    # Organization + user memory
    "org_memory",
    "org_memory_seed_state",
    "user_memory",
    # Import mapping plans
    "import_mapping_plans",
    # Workspace feature toggles
    "org_feature_settings",
    # Chat history
    "chat_sessions",
    # Dashboard AI summary
    "org_dashboard_summary",
)
