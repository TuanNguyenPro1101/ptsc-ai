"""Tests for tenant_provisioner.py.

SQLite-mode tests run without Postgres. Postgres-mode tests are skipped
unless a DATABASE_URL is available (CI with real Postgres or testcontainers).
"""
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_settings(connector: str = "sqlite", database_url: str = "") -> types.SimpleNamespace:
    return types.SimpleNamespace(DATA_CONNECTOR=connector, DATABASE_URL=database_url)


# ---------------------------------------------------------------------------
# org_id validation
# ---------------------------------------------------------------------------

class TestOrgIdValidation:
    def _provisioner(self):
        import tenant_provisioner
        return tenant_provisioner

    def test_valid_ids(self):
        tp = self._provisioner()
        for ok in ("acme", "acme-corp", "acme_corp_123", "a" * 63):
            assert tp._safe_org_id(ok) == ok

    def test_invalid_ids(self):
        tp = self._provisioner()
        for bad in ("", "acme corp", "acme/corp", "a" * 64, "org!id"):
            with pytest.raises(ValueError):
                tp._safe_org_id(bad)

    def test_split_sql_ignores_semicolons_inside_comments(self):
        tp = self._provisioner()
        ddl = """
        -- mock_data.py + data importers seed data INTO these tables; they no longer declare structure.
        /* block comment; should also be ignored */
        CREATE TABLE demo_one (id INTEGER PRIMARY KEY);
        CREATE TABLE demo_two (id INTEGER PRIMARY KEY);
        """

        statements = tp._split_sql(ddl)

        assert statements == [
            "CREATE TABLE demo_one (id INTEGER PRIMARY KEY)",
            "CREATE TABLE demo_two (id INTEGER PRIMARY KEY)",
        ]

    def test_template_columns_parser_tracks_mechanical_runtime_columns(self):
        """R2-4 guardrail: tenant schema convergence must derive new columns from
        the actual template DDL, not from a stale hand-written list.
        """
        tp = self._provisioner()

        columns = tp._template_columns("mechanical_manufacturing")

        assert columns["dim_product"]["standard_cycle_min"] == "DOUBLE PRECISION"
        assert columns["dim_customer"]["credit_limit"] == "DOUBLE PRECISION"
        assert columns["fact_downtime"]["duration_minutes"] == "DOUBLE PRECISION"
        assert columns["fact_production_run"]["run_time_minutes"] == "DOUBLE PRECISION"


# ---------------------------------------------------------------------------
# SQLite no-op path
# ---------------------------------------------------------------------------

class TestSQLiteNoOp:
    """provision/drop/exists must be no-ops in SQLite mode."""

    def _call_with_sqlite(self, fn_name: str, org_id: str = "test_org"):
        import tenant_provisioner
        fake_settings = _make_settings(connector="sqlite")
        with patch.object(
            sys.modules.get("config", types.SimpleNamespace(settings=fake_settings)),
            "settings",
            fake_settings,
            create=True,
        ):
            # Patch config.settings inside the module
            with patch("tenant_provisioner.provision_tenant.__globals__") as _:
                pass  # can't patch globals easily; use importlib approach instead

        # Direct: monkeypatch the settings import inside the function
        import config as cfg_module
        original = cfg_module.settings
        try:
            cfg_module.settings = fake_settings
            fn = getattr(tenant_provisioner, fn_name)
            return fn(org_id)
        finally:
            cfg_module.settings = original

    def test_provision_sqlite_is_noop(self, caplog):
        import logging
        import tenant_provisioner
        import config as cfg_module
        original = cfg_module.settings
        try:
            cfg_module.settings = _make_settings(connector="sqlite")
            with caplog.at_level(logging.WARNING, logger="tenant_provisioner"):
                tenant_provisioner.provision_tenant("acme")
            assert "skipped" in caplog.text.lower()
        finally:
            cfg_module.settings = original

    def test_drop_sqlite_is_noop(self, caplog):
        import logging
        import tenant_provisioner
        import config as cfg_module
        original = cfg_module.settings
        try:
            cfg_module.settings = _make_settings(connector="sqlite")
            with caplog.at_level(logging.WARNING, logger="tenant_provisioner"):
                tenant_provisioner.drop_tenant("acme")
            assert "skipped" in caplog.text.lower()
        finally:
            cfg_module.settings = original

    def test_tenant_exists_sqlite_returns_false(self):
        import tenant_provisioner
        import config as cfg_module
        original = cfg_module.settings
        try:
            cfg_module.settings = _make_settings(connector="sqlite")
            assert tenant_provisioner.tenant_exists("acme") is False
        finally:
            cfg_module.settings = original

    def test_provision_sqlite_validates_org_id(self):
        """Even in SQLite mode, invalid org_id raises ValueError."""
        import tenant_provisioner
        import config as cfg_module
        original = cfg_module.settings
        try:
            cfg_module.settings = _make_settings(connector="sqlite")
            with pytest.raises(ValueError):
                tenant_provisioner.provision_tenant("bad org!")
        finally:
            cfg_module.settings = original


# ---------------------------------------------------------------------------
# Postgres path (skipped if no DATABASE_URL)
# ---------------------------------------------------------------------------

def _postgres_url():
    import os
    return os.environ.get("DATABASE_URL", "")


@pytest.mark.skipif(not _postgres_url(), reason="DATABASE_URL not set — skip Postgres tests")
class TestPostgresProvisioning:
    """Requires a real Postgres instance. Run with DATABASE_URL env var."""

    def setup_method(self):
        import config as cfg_module
        self._original_settings = cfg_module.settings
        cfg_module.settings = _make_settings(
            connector="postgres", database_url=_postgres_url()
        )

    def teardown_method(self):
        import config as cfg_module
        cfg_module.settings = self._original_settings

    def test_provision_creates_schema(self):
        import tenant_provisioner
        org_id = "test_ci_tenant_abc"
        try:
            tenant_provisioner.provision_tenant(org_id, database_url=_postgres_url())
            assert tenant_provisioner.tenant_exists(org_id, database_url=_postgres_url())
        finally:
            tenant_provisioner.drop_tenant(org_id, database_url=_postgres_url())

    def test_provision_is_idempotent(self):
        import tenant_provisioner
        org_id = "test_ci_idem_abc"
        try:
            tenant_provisioner.provision_tenant(org_id, database_url=_postgres_url())
            tenant_provisioner.provision_tenant(org_id, database_url=_postgres_url())  # second call should not raise
            assert tenant_provisioner.tenant_exists(org_id, database_url=_postgres_url())
        finally:
            tenant_provisioner.drop_tenant(org_id, database_url=_postgres_url())

    def test_drop_removes_schema(self):
        import tenant_provisioner
        org_id = "test_ci_drop_abc"
        tenant_provisioner.provision_tenant(org_id, database_url=_postgres_url())
        tenant_provisioner.drop_tenant(org_id, database_url=_postgres_url())
        assert not tenant_provisioner.tenant_exists(org_id, database_url=_postgres_url())

    def test_exists_returns_false_for_unknown(self):
        import tenant_provisioner
        assert not tenant_provisioner.tenant_exists(
            "nonexistent_tenant_xyz", database_url=_postgres_url()
        )

    @pytest.mark.parametrize(
        ("industry", "expected_table"),
        [
            ("heavy_industry", "dim_project"),
            ("commerce_logistics", "dim_product"),
            ("real_estate_services", "dim_property"),
            ("mechanical_manufacturing", "dim_machine"),
        ],
    )
    def test_provision_supports_all_templates(self, industry: str, expected_table: str):
        import tenant_provisioner
        from postgres_pool import get_pool

        org_id = f"test_{industry}_tenant"
        try:
            tenant_provisioner.provision_tenant(org_id, industry=industry, database_url=_postgres_url())
            assert tenant_provisioner.tenant_exists(org_id, database_url=_postgres_url())

            pool = get_pool(_postgres_url())
            with pool.connection() as conn:
                row = conn.execute(
                    """
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema = %s AND table_name = %s
                    """,
                    (f"org_{org_id}", expected_table),
                ).fetchone()
            assert row is not None
        finally:
            tenant_provisioner.drop_tenant(org_id, database_url=_postgres_url())

    def test_mechanical_provision_includes_batch_id_columns(self):
        import tenant_provisioner
        from postgres_pool import get_pool

        org_id = "test_mechanical_batch_id"
        try:
            tenant_provisioner.provision_tenant(
                org_id,
                industry="mechanical_manufacturing",
                database_url=_postgres_url(),
            )
            pool = get_pool(_postgres_url())
            with pool.connection() as conn:
                rows = conn.execute(
                    """
                    SELECT table_name, column_name
                    FROM information_schema.columns
                    WHERE table_schema = %s
                      AND table_name IN (
                          'fact_production_run',
                          'fact_downtime',
                          'fact_inventory_on_hand',
                          'fact_sales_order',
                          'fact_invoice',
                          'fact_ar_aging'
                      )
                      AND column_name = 'batch_id'
                    ORDER BY table_name
                    """,
                    (f"org_{org_id}",),
                ).fetchall()
            assert len(rows) == 6
        finally:
            tenant_provisioner.drop_tenant(org_id, database_url=_postgres_url())
