import sqlite3
import sys
from pathlib import Path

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

        applied = conn.execute(
            "SELECT name FROM _schema_migrations ORDER BY name"
        ).fetchall()
        assert [row[0] for row in applied] == _ALL
    finally:
        conn.close()
