"""Lightweight SQLite schema migration runner.

Runs a fixed ordered list of migrations against the operational SQLite DB.
Each migration is idempotent — safe to run multiple times.

Called once at application startup (or from scripts) after init_db().
"""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Callable

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SHARED_DIR = _PROJECT_ROOT / "templates" / "_shared"


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _add_column_if_missing(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    if _table_exists(conn, table) and not _column_exists(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


# ─── Migration list ───────────────────────────────────────────────────────────

def _m001_tenant_id(conn: sqlite3.Connection) -> None:
    """Add tenant_id column to multi-tenant-aware tables."""
    tables = [
        "audit_log",
        "feedback",
        "document_chunks",
        "documents",
        "few_shot_examples",
        "semantic_sql_cache",
    ]
    for table in tables:
        _add_column_if_missing(conn, table, "tenant_id", "TEXT NOT NULL DEFAULT 'default'")

    # Indexes (CREATE INDEX IF NOT EXISTS is safe to rerun)
    for table in ("audit_log", "feedback"):
        if _table_exists(conn, table) and _column_exists(conn, table, "created_at"):
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant_created "
                f"ON {table} (tenant_id, created_at)"
            )
    for table in ("document_chunks", "documents", "few_shot_examples", "semantic_sql_cache"):
        if _table_exists(conn, table):
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_tenant "
                f"ON {table} (tenant_id)"
            )


def _m002_org_identity(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orgs (
            org_id TEXT PRIMARY KEY,
            org_name TEXT NOT NULL,
            industry TEXT NOT NULL DEFAULT 'heavy_industry',
            plan TEXT NOT NULL DEFAULT 'trial',
            trial_ends_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS org_members (
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            user_email TEXT,
            role TEXT NOT NULL,
            invited_by TEXT,
            joined_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (org_id, user_id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_org_role ON org_members (org_id, role)")


def _m003_org_billing(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "billing_status": "TEXT NOT NULL DEFAULT 'trialing'",
        "billing_currency": "TEXT",
        "stripe_customer_id": "TEXT",
        "stripe_subscription_id": "TEXT",
        "billing_email": "TEXT",
        "plan_updated_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m004_org_profile(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "company_size": "TEXT",
        "country": "TEXT",
        "phone": "TEXT",
        "onboarding_completed_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m005_org_dataset(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "active_import_batch_id": "TEXT",
        "active_sqlite_db_path": "TEXT",
        "active_import_source_path": "TEXT",
        "active_imported_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m007_tenant_semantic_overrides(conn: sqlite3.Connection) -> None:
    """C4.1 — versioned tenant semantic overrides table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_semantic_overrides (
            org_id      TEXT NOT NULL,
            template    TEXT NOT NULL,
            version     INTEGER NOT NULL DEFAULT 1,
            override_yaml TEXT NOT NULL,
            updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
            updated_by  TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (org_id, version)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tso_org_version "
        "ON tenant_semantic_overrides (org_id, version DESC)"
    )


def _m006_org_semantic_and_retention(conn: sqlite3.Connection) -> None:
    """C4.3: semantic_version for cache-key invalidation on override change.
    C7.6: audit_retention_days for per-org audit log retention policy.
    """
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "semantic_version": "INTEGER NOT NULL DEFAULT 0",
        "audit_retention_days": "INTEGER NOT NULL DEFAULT 90",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m008_orgs_vas_extension(conn: sqlite3.Connection) -> None:
    """Phase 2 — VAS overlay extension columns on orgs table.

    Adds VSIC industry code, accounting standard preference, fiscal year start,
    base currency, and Vietnamese legal entity type fields.
    """
    if not _table_exists(conn, "orgs"):
        return
    for column_name, definition in {
        "vsic_code": "TEXT",
        "ke_toan_chuan": "TEXT NOT NULL DEFAULT 'TT200'",
        "fiscal_year_start": "TEXT NOT NULL DEFAULT '01-01'",
        "base_currency": "TEXT NOT NULL DEFAULT 'VND'",
        "loai_hinh_dn": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)


def _m009_orgs_vat_rate_to_real(conn: sqlite3.Connection) -> None:
    """Phase 2 — migrate orgs.vn_vat_rate from INTEGER (10) → REAL fraction (0.10).

    Per locked decision 2026-05-16 #2: store VAT rate as a fraction so view
    arithmetic simplifies to (1 + vn_vat_rate) instead of (1 + vn_vat_rate/100).

    Strategy (safe under SQLite 3.25+):
      1. Rename existing vn_vat_rate → vn_vat_rate_int_legacy (preserves data).
      2. ADD new vn_vat_rate REAL with default 0.10.
      3. UPDATE rows: vn_vat_rate = vn_vat_rate_int_legacy / 100.0 (where legacy not NULL).

    The legacy column is kept for one release cycle for safe rollback; drop in a
    later migration once we're confident no consumer reads from it.
    """
    if not _table_exists(conn, "orgs"):
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(orgs)").fetchall()}
    # Already migrated if legacy column exists OR vn_vat_rate is REAL type
    if "vn_vat_rate_int_legacy" in cols:
        return
    if "vn_vat_rate" not in cols:
        # No existing column to migrate — fresh DB: just add as REAL
        _add_column_if_missing(conn, "orgs", "vn_vat_rate", "REAL NOT NULL DEFAULT 0.10")
        return

    # Rename existing column (SQLite 3.25+; widely supported)
    try:
        conn.execute("ALTER TABLE orgs RENAME COLUMN vn_vat_rate TO vn_vat_rate_int_legacy")
    except sqlite3.OperationalError:
        # Older SQLite or unexpected — leave existing column alone and just add new alongside
        # with a suffix; downstream consumers should update gradually.
        _add_column_if_missing(conn, "orgs", "vn_vat_rate_real", "REAL NOT NULL DEFAULT 0.10")
        conn.execute(
            "UPDATE orgs SET vn_vat_rate_real = COALESCE(vn_vat_rate, 10) / 100.0"
        )
        return

    _add_column_if_missing(conn, "orgs", "vn_vat_rate", "REAL NOT NULL DEFAULT 0.10")
    conn.execute(
        """
        UPDATE orgs
           SET vn_vat_rate = COALESCE(vn_vat_rate_int_legacy, 10) / 100.0
         WHERE vn_vat_rate_int_legacy IS NOT NULL
        """
    )


def _m010_vas_overlay_tables(conn: sqlite3.Connection) -> None:
    """Phase 2 — create dim_account + dim_date and seed TT200/calendar data."""
    overlay_sql_path = _SHARED_DIR / "vas_overlay.sql"
    if not overlay_sql_path.exists():
        return
    conn.executescript(overlay_sql_path.read_text(encoding="utf-8"))

    # Seed dim_account from TT200 CSV (idempotent via INSERT OR IGNORE)
    accounts_csv = _SHARED_DIR / "seed" / "tt200_accounts.csv"
    if accounts_csv.exists():
        with accounts_csv.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO dim_account (
                        account_no, account_name_vi, account_name_en,
                        parent_account_no, level, account_type, normal_balance,
                        is_leaf, chuan, notes
                    )
                    VALUES (
                        :account_no, :account_name_vi, :account_name_en,
                        NULLIF(:parent_account_no, ''), :level, :account_type,
                        :normal_balance, :is_leaf, :chuan, NULLIF(:notes, '')
                    )
                    """,
                    row,
                )

    # Seed dim_date (idempotent — INSERT OR IGNORE on PK)
    dim_date_csv = _SHARED_DIR / "seed" / "dim_date_2020_2030.csv"
    if dim_date_csv.exists():
        with dim_date_csv.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            batch: list[dict] = []
            for row in reader:
                batch.append(row)
                if len(batch) >= 500:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO dim_date (
                            date, day_of_week, day_of_month, day_of_year,
                            week_of_year, month, quarter, year,
                            fiscal_year, fiscal_period, is_weekend, is_holiday,
                            ten_le, ngay_am
                        )
                        VALUES (
                            :date, :day_of_week, :day_of_month, :day_of_year,
                            :week_of_year, :month, :quarter, :year,
                            :fiscal_year, :fiscal_period, :is_weekend, :is_holiday,
                            NULLIF(:ten_le, ''), NULLIF(:ngay_am, '')
                        )
                        """,
                        batch,
                    )
                    batch.clear()
            if batch:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO dim_date (
                        date, day_of_week, day_of_month, day_of_year,
                        week_of_year, month, quarter, year,
                        fiscal_year, fiscal_period, is_weekend, is_holiday,
                        ten_le, ngay_am
                    )
                    VALUES (
                        :date, :day_of_week, :day_of_month, :day_of_year,
                        :week_of_year, :month, :quarter, :year,
                        :fiscal_year, :fiscal_period, :is_weekend, :is_holiday,
                        NULLIF(:ten_le, ''), NULLIF(:ngay_am, '')
                    )
                    """,
                    batch,
                )


def _m011_vas_views(conn: sqlite3.Connection) -> None:
    """Phase 2 — install per-template journal-entry VIEW that matches the
    tenant's industry, plus a thin `v_journal_entry_active` alias.

    Single-tenant-per-DB (locked decision #3) means each DB has fact tables for
    exactly ONE template. We therefore only create the matching view + alias —
    NOT all three — because cross-template views would reference tables that
    don't exist in this tenant's DB.

    DROP + CREATE pattern makes this safe to re-run. Re-running on a tenant
    whose industry changed (unusual) will also flip the alias correctly.
    """
    views_sql_path = _SHARED_DIR / "vas_views.sql"
    if not views_sql_path.exists():
        return

    # Detect tenant's industry. Single-tenant-per-DB: pick the latest org row.
    industry = "heavy_industry"  # safe default
    if _table_exists(conn, "orgs"):
        row = conn.execute(
            "SELECT industry FROM orgs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if row and row[0]:
            industry = str(row[0]).strip()

    # Parse vas_views.sql and extract only the CREATE VIEW we need plus the alias.
    full_sql = views_sql_path.read_text(encoding="utf-8")

    # Always drop everything first (safe re-run).
    for view_name in (
        "v_journal_entry_heavy_industry",
        "v_journal_entry_commerce_logistics",
        "v_journal_entry_real_estate_services",
        "v_journal_entry_mechanical_manufacturing",
        "v_journal_entry_active",
    ):
        conn.execute(f"DROP VIEW IF EXISTS {view_name}")

    # Pull the CREATE VIEW block for the tenant's industry only.
    view_name = f"v_journal_entry_{industry}"
    target_marker_start = f"CREATE VIEW IF NOT EXISTS {view_name} AS"
    if target_marker_start not in full_sql:
        # Unknown industry — skip view creation; ALLOWED_TABLES will simply
        # find the views absent at query time and short-circuit gracefully.
        return

    start_idx = full_sql.index(target_marker_start)
    # Block ends at the next standalone semicolon-terminated CREATE VIEW or at
    # the end of file. We assume each CREATE VIEW block ends with a single
    # semicolon on its own line followed by another CREATE VIEW or EOF.
    end_marker = "\n\n\n-- "
    end_search = full_sql.find(end_marker, start_idx)
    block = full_sql[start_idx:end_search] if end_search != -1 else full_sql[start_idx:]
    conn.executescript(block)

    # Alias view for tenant-agnostic metric SQL (templates/_shared/vas_metrics.yml).
    conn.execute(f"CREATE VIEW IF NOT EXISTS v_journal_entry_active AS SELECT * FROM {view_name}")


def _m012_email_lifecycle(conn: sqlite3.Connection) -> None:
    """F-GTM.1: marketing opt-in on org_members + discount_code on orgs."""
    _add_column_if_missing(conn, "org_members", "marketing_opt_in", "INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "orgs", "discount_code", "TEXT")
    if _column_exists(conn, "org_members", "marketing_opt_in"):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_org_members_marketing "
            "ON org_members (org_id, marketing_opt_in)"
        )


def _m013_metric_approval_fields(conn: sqlite3.Connection) -> None:
    """F-SEM.2: add approval provenance columns to tenant_semantic_overrides."""
    _add_column_if_missing(conn, "tenant_semantic_overrides", "approved_by", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "tenant_semantic_overrides", "approved_at", "TEXT")


def _m014_pilot_tracking(conn: sqlite3.Connection) -> None:
    """P0/A: pilot discount tracking on orgs + richer audit fields."""
    for column_name, definition in {
        "discount_applied_at": "TEXT",
        "pilot_expires_at": "TEXT",
    }.items():
        _add_column_if_missing(conn, "orgs", column_name, definition)

    for column_name, definition in {
        "action": "TEXT NOT NULL DEFAULT ''",
        "source": "TEXT NOT NULL DEFAULT ''",
        "template_id": "TEXT",
    }.items():
        _add_column_if_missing(conn, "audit_log", column_name, definition)

    if _column_exists(conn, "audit_log", "action"):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_tenant_action_created "
            "ON audit_log (tenant_id, action, created_at)"
        )


def _m015_trial_upfront_card(conn: sqlite3.Connection) -> None:
    """P0/C: trial counter storage + card-added timestamp."""
    _add_column_if_missing(conn, "orgs", "payment_method_added_at", "TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS org_usage_counters (
            org_id TEXT PRIMARY KEY,
            trial_query_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )


def _m016_welcome_trigger(conn: sqlite3.Connection) -> None:
    """P0/D: welcome-email idempotency marker on org_members."""
    _add_column_if_missing(conn, "org_members", "welcome_email_sent_at", "TEXT")


def _m017_member_invite_tracking(conn: sqlite3.Connection) -> None:
    """Admin/member orchestration v2 foundations.

    Adds trial_started_at to orgs and invite tracking columns to org_members.
    Uses additive schema changes only to preserve existing composite-key rows.
    """
    _add_column_if_missing(conn, "orgs", "trial_started_at", "TEXT")
    _add_column_if_missing(conn, "org_members", "invite_token", "TEXT")
    _add_column_if_missing(conn, "org_members", "invited_at", "TEXT")
    _add_column_if_missing(conn, "org_members", "welcome_email_sent_at", "TEXT")
    if _table_exists(conn, "org_members"):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_org_members_email_user ON org_members (user_email, user_id)"
        )


def _m018_activation_keys(conn: sqlite3.Connection) -> None:
    """Activation key model — VN Year 1 direct sales flow.

    Creates activation_keys table for manual key issuance + redemption.
    One key redeems into one org (1:1), no Stripe required.
    """
    if not _table_exists(conn, "activation_keys"):
        conn.execute(
            """
            CREATE TABLE activation_keys (
                key TEXT PRIMARY KEY,
                tier TEXT NOT NULL,
                seat_limit INTEGER NOT NULL,
                issued_to_email TEXT,
                issued_by TEXT NOT NULL,
                issued_at TEXT NOT NULL,
                redeemed_by_org_id TEXT,
                redeemed_by_user_id TEXT,
                redeemed_at TEXT,
                notes TEXT,
                CHECK (tier IN ('starter', 'growth', 'business'))
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_activation_keys_email ON activation_keys(issued_to_email)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_activation_keys_redeemed ON activation_keys(redeemed_by_org_id)"
        )


def _m019_org_activation(conn: sqlite3.Connection) -> None:
    """Extend orgs with activation tier + seat_limit columns.

    Backfills existing orgs that already have an admin member as legacy-starter
    so they are grandfathered with tier='starter', seat_limit=3.
    """
    _add_column_if_missing(conn, "orgs", "activation_key", "TEXT")
    _add_column_if_missing(conn, "orgs", "tier", "TEXT")
    _add_column_if_missing(conn, "orgs", "seat_limit", "INTEGER")
    _add_column_if_missing(conn, "orgs", "activated_at", "TEXT")

    # Backfill: orgs that have an admin member and no activated_at yet
    if _table_exists(conn, "orgs") and _table_exists(conn, "org_members"):
        conn.execute(
            """
            UPDATE orgs
            SET tier = 'starter',
                seat_limit = 3,
                activated_at = datetime('now')
            WHERE activated_at IS NULL
              AND org_id IN (
                  SELECT DISTINCT org_id FROM org_members WHERE role = 'admin'
              )
            """
        )


def _m020_trial_role(conn: sqlite3.Connection) -> None:
    """Add 'trial' to allowed org_members.role values.

    SQLite does not enforce CHECK constraints added via ALTER TABLE on existing
    rows, so this migration is primarily a schema documentation marker and
    creates no data changes.  New signups will receive role='trial' from the
    auth provisioning code.
    """
    # SQLite CHECK constraints on existing tables cannot be altered in place.
    # We record this migration as applied so the runner marks it done; the
    # application-layer already validates roles before writes.
    pass


def _m021_email_briefing(conn: sqlite3.Connection) -> None:
    """Email scheduled executive briefing control-plane tables."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS briefing_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            frequency TEXT NOT NULL DEFAULT 'daily' CHECK (frequency IN ('daily')),
            send_time TEXT NOT NULL DEFAULT '07:30',
            timezone TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
            enabled INTEGER NOT NULL DEFAULT 1,
            kpi_set TEXT NOT NULL DEFAULT '[]',
            sections TEXT NOT NULL DEFAULT '{}',
            recipients TEXT NOT NULL DEFAULT '[]',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS briefing_run (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            briefing_id INTEGER NOT NULL,
            org_id TEXT NOT NULL,
            scheduled_at TEXT NOT NULL,
            generated_at TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'sent', 'partial', 'failed')),
            error TEXT,
            delivery_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS briefing_delivery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            briefing_run_id INTEGER NOT NULL,
            recipient_email TEXT NOT NULL,
            recipient_user_id TEXT,
            status TEXT NOT NULL DEFAULT 'sent'
                CHECK (status IN ('sent', 'bounced', 'failed')),
            provider_message_id TEXT,
            retry_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (briefing_run_id, recipient_email)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefing_schedule_org_owner "
        "ON briefing_schedule (org_id, owner_user_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefing_schedule_org_enabled "
        "ON briefing_schedule (org_id, enabled)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefing_run_briefing_scheduled "
        "ON briefing_run (briefing_id, scheduled_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefing_delivery_run_status "
        "ON briefing_delivery (briefing_run_id, status)"
    )


def _m022_onboarding_setup_state(conn: sqlite3.Connection) -> None:
    """Persist Excel onboarding wizard state on orgs."""
    _add_column_if_missing(conn, "orgs", "setup_step", "TEXT")
    _add_column_if_missing(conn, "orgs", "setup_template", "TEXT")
    _add_column_if_missing(conn, "orgs", "setup_updated_at", "TEXT")


def _m023_feedback_review_fields(conn: sqlite3.Connection) -> None:
    """Add feedback review fields used by dislike triage exports."""
    _add_column_if_missing(conn, "feedback", "user_email", "TEXT")
    _add_column_if_missing(conn, "feedback", "user_role", "TEXT")
    _add_column_if_missing(conn, "feedback", "query_mode", "TEXT")
    _add_column_if_missing(conn, "feedback", "answer_preview", "TEXT")


def _m024_chat_sessions_owner_scope(conn: sqlite3.Connection) -> None:
    """Reset legacy chat sessions into owner-scoped storage.

    Existing chat history belonged to test accounts only, so we intentionally
    drop legacy rows rather than guessing ownership.
    """
    conn.execute("DROP INDEX IF EXISTS idx_chat_sessions_updated")
    cols = {row[1] for row in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()} if _table_exists(conn, "chat_sessions") else set()
    if {"org_id", "user_id", "id"}.issubset(cols):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated "
            "ON chat_sessions (org_id, user_id, updated_at DESC)"
        )
        return

    if _table_exists(conn, "chat_sessions"):
        conn.execute("DROP TABLE chat_sessions")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_sessions (
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            id TEXT NOT NULL,
            title TEXT NOT NULL,
            first_question TEXT,
            messages TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (org_id, user_id, id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated "
        "ON chat_sessions (org_id, user_id, updated_at DESC)"
    )


def _m025_artifacts(conn: sqlite3.Connection) -> None:
    """W1 — Artifact system tables (control-plane, tenant-scoped)."""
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
    """)


def _m026_org_memory(conn: sqlite3.Connection) -> None:
    """W2 — Organization Memory tables (control-plane, tenant-scoped)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_memory (
            id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            category TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL DEFAULT '',
            aliases_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'proposed',
            confidence REAL,
            source TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL DEFAULT '',
            approved_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant ON org_memory(tenant_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_cat ON org_memory(tenant_id, category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_memory_tenant_status ON org_memory(tenant_id, status)")


def _m027_import_mapping_plans(conn: sqlite3.Connection) -> None:
    """Schema-import mapping plans (control-plane, tenant-scoped)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS import_mapping_plans (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            template_slug TEXT NOT NULL,
            file_hashes_json TEXT NOT NULL DEFAULT '[]',
            plan_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'draft',
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            applied_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org ON import_mapping_plans(org_id);
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_status ON import_mapping_plans(org_id, status);
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template ON import_mapping_plans(org_id, template_slug);
        """
    )


def _m028_org_feature_settings(conn: sqlite3.Connection) -> None:
    """Workspace feature settings (control-plane, tenant-scoped)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS org_feature_settings (
            org_id TEXT NOT NULL,
            feature_key TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_by TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (org_id, feature_key)
        );
        CREATE INDEX IF NOT EXISTS idx_org_feature_settings_org ON org_feature_settings(org_id);
        """
    )


def _m029_mech_product_id_nullable(conn: sqlite3.Connection) -> None:
    """fact_production_run.product_id — nullable FK for partial mechanical import.

    SQLite does not support ALTER COLUMN to drop NOT NULL directly (requires
    12-step table-rebuild). This migration is a MARKER ONLY.

    Schema.sql already declares product_id nullable (sprint/partial-import-capability).
    - Fresh SQLite DBs (created from schema.sql after this change): already nullable, no action needed.
    - Existing dev/test DBs: delete the DB file and restart to pick up schema.sql changes.
      The demo DB (ptsc_demo.db) is frozen per CLAUDE.md — not affected by this migration.
    - Postgres tenant schemas: handled by infra/postgres/init/018_product_id_nullable.sql
      and apply_postgres_tenant_patches() called at startup.
    """
    # No structural change — SQLite tenant data lives in single DB file using schema.sql
    # which already has the nullable declaration. Marker ensures version tracking.
    pass


def _m030_mech_optional_pilot_columns(conn: sqlite3.Connection) -> None:
    """Mechanical pilot optional columns for OTD + defect Pareto."""
    _add_column_if_missing(conn, "fact_sales_order", "actual_ship_date", "TEXT")
    _add_column_if_missing(conn, "fact_production_run", "defect_reason", "TEXT")


def _m031_import_mapping_plan_source_signature(conn: sqlite3.Connection) -> None:
    """Add reusable-header signature support to import_mapping_plans."""
    _add_column_if_missing(conn, "import_mapping_plans", "source_signature", "TEXT NOT NULL DEFAULT ''")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_import_mapping_plans_org_template_signature
            ON import_mapping_plans(org_id, template_slug, source_signature)
        """
    )


def _m032_org_memory_seed_state(conn: sqlite3.Connection) -> None:
    """Track one-time template seed application so deleted seed entries stay deleted."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS org_memory_seed_state (
            tenant_id TEXT NOT NULL,
            template_slug TEXT NOT NULL,
            seed_version TEXT NOT NULL,
            seeded_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (tenant_id, template_slug, seed_version)
        );
        CREATE INDEX IF NOT EXISTS idx_org_memory_seed_state_tenant
            ON org_memory_seed_state(tenant_id, template_slug);
        """
    )


def _m033_user_memory(conn: sqlite3.Connection) -> None:
    """Per-user private memory store (Phase 1 M1, capture-only)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_memory (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('question_pattern','kpi_affinity','dimension_affinity','persona_lens','followup_style')),
            key TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            hits INTEGER NOT NULL DEFAULT 1,
            last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_user_memory_uq
            ON user_memory(org_id, user_id, kind, key);
        CREATE INDEX IF NOT EXISTS idx_user_memory_user
            ON user_memory(org_id, user_id);
        """
    )


def _m034_org_memory_dictionary(conn: sqlite3.Connection) -> None:
    """Moat #2: unified company-metric-dictionary columns on org_memory.

    Additive; guarded by _add_column_if_missing (no-op if the runtime
    ensure in org_memory_store already added them or the table is absent).
    """
    _add_column_if_missing(conn, "org_memory", "formula_expression", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "org_memory", "value_type", "TEXT NOT NULL DEFAULT 'kpi_key'")


def _m035_artifact_series(conn: sqlite3.Connection) -> None:
    """Moat #3: recurring artifact series + per-period run ledger (control-plane).

    Mirrors artifact_store._ensure_artifact_tables_sqlite (belt-and-suspenders, as
    025_artifacts does). period-keyed idempotency via UNIQUE(series_id, period_key).
    """
    conn.executescript("""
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


_MIGRATIONS: list[tuple[str, Callable[[sqlite3.Connection], None]]] = [
    ("001_tenant_id", _m001_tenant_id),
    ("002_org_identity", _m002_org_identity),
    ("003_org_billing", _m003_org_billing),
    ("004_org_profile", _m004_org_profile),
    ("005_org_dataset", _m005_org_dataset),
    ("006_semantic_and_retention", _m006_org_semantic_and_retention),
    ("007_tenant_semantic_overrides", _m007_tenant_semantic_overrides),
    ("008_orgs_vas_extension", _m008_orgs_vas_extension),
    ("009_orgs_vat_rate_to_real", _m009_orgs_vat_rate_to_real),
    ("010_vas_overlay_tables", _m010_vas_overlay_tables),
    ("011_vas_views", _m011_vas_views),
    ("012_email_lifecycle", _m012_email_lifecycle),
    ("013_metric_approval_fields", _m013_metric_approval_fields),
    ("014_pilot_tracking", _m014_pilot_tracking),
    ("015_trial_upfront_card", _m015_trial_upfront_card),
    ("016_welcome_trigger", _m016_welcome_trigger),
    ("017_member_invite_tracking", _m017_member_invite_tracking),
    ("018_activation_keys", _m018_activation_keys),
    ("019_org_activation", _m019_org_activation),
    ("020_trial_role", _m020_trial_role),
    ("021_email_briefing", _m021_email_briefing),
    ("022_onboarding_setup_state", _m022_onboarding_setup_state),
    ("023_feedback_review_fields", _m023_feedback_review_fields),
    ("024_chat_sessions_owner_scope", _m024_chat_sessions_owner_scope),
    ("025_artifacts", _m025_artifacts),
    ("026_org_memory", _m026_org_memory),
    ("027_import_mapping_plans", _m027_import_mapping_plans),
    ("028_org_feature_settings", _m028_org_feature_settings),
    ("029_mech_product_id_nullable", _m029_mech_product_id_nullable),
    ("030_mech_optional_pilot_columns", _m030_mech_optional_pilot_columns),
    ("031_import_mapping_plan_source_signature", _m031_import_mapping_plan_source_signature),
    ("032_org_memory_seed_state", _m032_org_memory_seed_state),
    ("033_user_memory", _m033_user_memory),
    ("034_org_memory_dictionary", _m034_org_memory_dictionary),
    ("035_artifact_series", _m035_artifact_series),
]


# ─── Runner ──────────────────────────────────────────────────────────────────

def run_migrations(db_path: str | Path) -> list[str]:
    """Run all pending migrations against the SQLite database at db_path.

    Returns a list of migration names that were applied.
    """
    conn = sqlite3.connect(str(db_path))
    applied: list[str] = []
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS _schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.commit()

        done = {
            row[0]
            for row in conn.execute("SELECT name FROM _schema_migrations").fetchall()
        }

        for name, fn in _MIGRATIONS:
            if name in done:
                continue
            fn(conn)
            conn.execute(
                "INSERT OR IGNORE INTO _schema_migrations (name) VALUES (?)", (name,)
            )
            conn.commit()
            applied.append(name)

    finally:
        conn.close()

    return applied
