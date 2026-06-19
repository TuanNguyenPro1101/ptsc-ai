import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlite_migrations import run_migrations


def _columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def test_sqlite_multi_tenant_migration_is_idempotent(tmp_path) -> None:
    db_path = tmp_path / "tenant_migration.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE documents (doc_id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE document_chunks (chunk_id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE few_shot_examples (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        conn.execute("CREATE TABLE semantic_sql_cache (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        for table_name in (
            "fact_production_run",
            "fact_downtime",
            "fact_inventory_on_hand",
            "fact_sales_order",
            "fact_invoice",
            "fact_ar_aging",
        ):
            conn.execute(f"CREATE TABLE {table_name} (id INTEGER PRIMARY KEY AUTOINCREMENT)")
        conn.commit()
    finally:
        conn.close()

    _ALL = [
        "001_tenant_id", "002_org_identity", "003_org_billing", "004_org_profile",
        "005_org_dataset", "006_semantic_and_retention", "007_tenant_semantic_overrides",
        # Phase 2 — VAS overlay
        "008_orgs_vas_extension", "009_orgs_vat_rate_to_real",
        "010_vas_overlay_tables", "011_vas_views",
        # F-GTM.1 email lifecycle
        "012_email_lifecycle",
        # F-SEM.2 metric approval fields
        "013_metric_approval_fields",
        # P0 pre-launch
        "014_pilot_tracking", "015_trial_upfront_card", "016_welcome_trigger",
        "017_member_invite_tracking",
        # Activation key model (VN Year 1)
        "018_activation_keys", "019_org_activation", "020_trial_role",
        # Scheduled executive briefing
        "021_email_briefing",
        # Excel onboarding wizard state
        "022_onboarding_setup_state",
        # Feedback triage export fields
        "023_feedback_review_fields",
        # Session ownership reset
        "024_chat_sessions_owner_scope",
        # v9 — Control Plane
        "025_artifacts",
        "026_org_memory",
        "027_import_mapping_plans",
        "028_org_feature_settings",
        # sprint/partial-import-capability — product_id nullable marker
        "029_mech_product_id_nullable",
        "030_mech_optional_pilot_columns",
        "031_import_mapping_plan_source_signature",
        "032_org_memory_seed_state",
        # Phase 1 M1 — per-user private memory (capture-only)
        "033_user_memory",
        # Operating-loop provenance
        "034_mechanical_fact_batch_id",
    ]
    assert run_migrations(db_path) == _ALL
    assert run_migrations(db_path) == []

    conn = sqlite3.connect(db_path)
    try:
        assert "tenant_id" in _columns(conn, "audit_log")
        assert "tenant_id" in _columns(conn, "feedback")
        assert "tenant_id" in _columns(conn, "documents")
        assert "tenant_id" in _columns(conn, "document_chunks")
        assert "tenant_id" in _columns(conn, "few_shot_examples")
        assert "tenant_id" in _columns(conn, "semantic_sql_cache")
        assert "org_id" in _columns(conn, "orgs")
        assert "user_id" in _columns(conn, "org_members")
        assert "billing_status" in _columns(conn, "orgs")
        assert "stripe_customer_id" in _columns(conn, "orgs")
        assert "company_size" in _columns(conn, "orgs")
        assert "country" in _columns(conn, "orgs")
        assert "phone" in _columns(conn, "orgs")
        assert "onboarding_completed_at" in _columns(conn, "orgs")
        assert "active_import_batch_id" in _columns(conn, "orgs")
        assert "active_sqlite_db_path" in _columns(conn, "orgs")
        assert "active_import_source_path" in _columns(conn, "orgs")
        assert "active_imported_at" in _columns(conn, "orgs")
        assert "setup_step" in _columns(conn, "orgs")
        assert "setup_template" in _columns(conn, "orgs")
        assert "setup_updated_at" in _columns(conn, "orgs")
        # C4.3 + C7.6
        assert "semantic_version" in _columns(conn, "orgs")
        assert "audit_retention_days" in _columns(conn, "orgs")
        # C4.1
        assert "org_id" in _columns(conn, "tenant_semantic_overrides")
        assert "version" in _columns(conn, "tenant_semantic_overrides")
        assert "override_yaml" in _columns(conn, "tenant_semantic_overrides")
        # Phase 2 — VAS overlay
        assert "vsic_code" in _columns(conn, "orgs")
        assert "ke_toan_chuan" in _columns(conn, "orgs")
        assert "fiscal_year_start" in _columns(conn, "orgs")
        assert "base_currency" in _columns(conn, "orgs")
        assert "loai_hinh_dn" in _columns(conn, "orgs")
        assert "account_no" in _columns(conn, "dim_account")
        assert "date" in _columns(conn, "dim_date")
        # F-GTM.1 email lifecycle columns
        assert "marketing_opt_in" in _columns(conn, "org_members")
        assert "discount_code" in _columns(conn, "orgs")
        # F-SEM.2 metric approval columns
        assert "approved_by" in _columns(conn, "tenant_semantic_overrides")
        assert "approved_at" in _columns(conn, "tenant_semantic_overrides")
        # P0 pre-launch columns/tables
        assert "discount_applied_at" in _columns(conn, "orgs")
        assert "pilot_expires_at" in _columns(conn, "orgs")
        assert "payment_method_added_at" in _columns(conn, "orgs")
        assert "trial_started_at" in _columns(conn, "orgs")
        assert "action" in _columns(conn, "audit_log")
        assert "source" in _columns(conn, "audit_log")
        assert "template_id" in _columns(conn, "audit_log")
        assert _columns(conn, "org_usage_counters") >= {"org_id", "trial_query_count", "updated_at"}
        assert "welcome_email_sent_at" in _columns(conn, "org_members")
        assert "invite_token" in _columns(conn, "org_members")
        assert "invited_at" in _columns(conn, "org_members")
        assert _columns(conn, "chat_sessions") >= {"org_id", "user_id", "id", "updated_at"}
        assert _columns(conn, "import_mapping_plans") >= {
            "id", "org_id", "template_slug", "source_signature", "file_hashes_json", "plan_json",
            "status", "created_by", "created_at", "expires_at", "applied_at",
        }
        assert _columns(conn, "org_feature_settings") >= {
            "org_id", "feature_key", "enabled", "updated_by", "updated_at",
        }
        assert _columns(conn, "org_memory_seed_state") >= {
            "tenant_id", "template_slug", "seed_version", "seeded_at",
        }
        for table_name in (
            "fact_production_run",
            "fact_downtime",
            "fact_inventory_on_hand",
            "fact_sales_order",
            "fact_invoice",
            "fact_ar_aging",
        ):
            assert "batch_id" in _columns(conn, table_name)

        # 018 — activation_keys table
        assert "key" in _columns(conn, "activation_keys")
        assert "tier" in _columns(conn, "activation_keys")
        assert "seat_limit" in _columns(conn, "activation_keys")
        assert "issued_to_email" in _columns(conn, "activation_keys")
        assert "issued_by" in _columns(conn, "activation_keys")
        assert "redeemed_by_org_id" in _columns(conn, "activation_keys")
        assert "redeemed_by_user_id" in _columns(conn, "activation_keys")
        assert "redeemed_at" in _columns(conn, "activation_keys")

        # 019 — org tier + activation columns
        assert "activation_key" in _columns(conn, "orgs")
        assert "tier" in _columns(conn, "orgs")
        assert "seat_limit" in _columns(conn, "orgs")
        assert "activated_at" in _columns(conn, "orgs")
        # 021 — briefing control-plane tables
        assert _columns(conn, "briefing_schedule") >= {
            "org_id", "owner_user_id", "frequency", "send_time",
            "timezone", "enabled", "kpi_set", "sections", "recipients",
        }
        assert _columns(conn, "briefing_run") >= {
            "briefing_id", "org_id", "scheduled_at", "generated_at",
            "status", "error", "delivery_count",
        }
        assert _columns(conn, "briefing_delivery") >= {
            "briefing_run_id", "recipient_email", "recipient_user_id",
            "status", "provider_message_id", "retry_count",
        }

        applied = conn.execute(
            "SELECT name FROM _schema_migrations ORDER BY name"
        ).fetchall()
        assert [row[0] for row in applied] == sorted(_ALL)
    finally:
        conn.close()


def test_m018_activation_keys_idempotent(tmp_path) -> None:
    """Migration 018: activation_keys table created and re-run is a no-op."""
    db_path = tmp_path / "m018.db"
    run_migrations(db_path)
    # Re-run must not raise
    run_migrations(db_path)

    conn = sqlite3.connect(db_path)
    try:
        cols = _columns(conn, "activation_keys")
        assert cols >= {"key", "tier", "seat_limit", "issued_to_email", "issued_by",
                        "issued_at", "redeemed_by_org_id", "redeemed_by_user_id",
                        "redeemed_at", "notes"}
    finally:
        conn.close()


def test_m019_org_activation_backfill(tmp_path) -> None:
    """Migration 019: adds tier/seat_limit/activated_at; backfills orgs with admin."""
    db_path = tmp_path / "m019.db"
    # Apply up through 017 first so orgs + org_members exist
    from sqlite_migrations import _MIGRATIONS
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
        )
        conn.commit()
        # Run 001-017 only
        for name, fn in _MIGRATIONS:
            if name in ("018_activation_keys", "019_org_activation", "020_trial_role"):
                break
            fn(conn)
            conn.execute("INSERT OR IGNORE INTO _schema_migrations (name) VALUES (?)", (name,))
        conn.commit()
        # Insert a test org with an admin member
        conn.execute("INSERT INTO orgs (org_id, org_name, industry, plan, billing_status, created_at, updated_at) VALUES ('org_test', 'Test', 'heavy_industry', 'trial', 'trialing', datetime('now'), datetime('now'))")
        conn.execute("INSERT INTO org_members (org_id, user_id, user_email, role, joined_at) VALUES ('org_test', 'u1', 'a@b.com', 'admin', datetime('now'))")
        conn.commit()
    finally:
        conn.close()

    # Now run all migrations (018, 019, 020 will apply)
    run_migrations(db_path)

    conn = sqlite3.connect(db_path)
    try:
        assert "tier" in _columns(conn, "orgs")
        assert "seat_limit" in _columns(conn, "orgs")
        assert "activated_at" in _columns(conn, "orgs")
        assert "activation_key" in _columns(conn, "orgs")

        row = conn.execute("SELECT tier, seat_limit, activated_at FROM orgs WHERE org_id='org_test'").fetchone()
        assert row is not None
        assert row[0] == "starter"
        assert row[1] == 3
        assert row[2] is not None  # backfilled
    finally:
        conn.close()


def test_m019_org_activation_new_org_not_backfilled(tmp_path) -> None:
    """New orgs with no admin member are NOT backfilled (tier stays NULL)."""
    db_path = tmp_path / "m019_new.db"
    run_migrations(db_path)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO orgs (org_id, org_name, industry, plan, billing_status, created_at, updated_at) VALUES ('org_new', 'New', 'heavy_industry', 'trial', 'trialing', datetime('now'), datetime('now'))"
        )
        # No org_members row → not backfilled
        conn.commit()
        row = conn.execute("SELECT tier, seat_limit, activated_at FROM orgs WHERE org_id='org_new'").fetchone()
        assert row is not None
        assert row[0] is None   # tier not backfilled
        assert row[1] is None   # seat_limit not backfilled
    finally:
        conn.close()


def test_m021_briefing_delivery_unique_constraint_blocks_duplicates(tmp_path) -> None:
    db_path = tmp_path / "m021.db"
    run_migrations(db_path)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO briefing_schedule (
                org_id, owner_user_id, name, created_by
            ) VALUES ('org_test', 'user_1', 'Daily Exec', 'user_1')
            """
        )
        briefing_id = conn.execute("SELECT id FROM briefing_schedule").fetchone()[0]
        conn.execute(
            """
            INSERT INTO briefing_run (
                briefing_id, org_id, scheduled_at, generated_at, status, delivery_count
            ) VALUES (?, 'org_test', datetime('now'), datetime('now'), 'pending', 0)
            """,
            (briefing_id,),
        )
        run_id = conn.execute("SELECT id FROM briefing_run").fetchone()[0]
        conn.execute(
            """
            INSERT INTO briefing_delivery (
                briefing_run_id, recipient_email, recipient_user_id, status
            ) VALUES (?, 'user@example.com', 'user_1', 'sent')
            """,
            (run_id,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO briefing_delivery (
                    briefing_run_id, recipient_email, recipient_user_id, status
                ) VALUES (?, 'user@example.com', 'user_1', 'sent')
                """,
                (run_id,),
            )
    finally:
        conn.close()
