"""Postgres-only import safety regressions.

These tests guard behavior SQLite cannot expose, especially FK cascades in the
tenant schema. They auto-skip when a local Postgres lane is not available.
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

pytestmark = pytest.mark.postgres


def _database_url() -> str:
    return (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"
    ).strip()


@pytest.fixture()
def pg_url(monkeypatch) -> str:
    url = _database_url()
    if not url.startswith("postgres"):
        pytest.skip("no Postgres DATABASE_URL for the postgres lane")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Postgres not reachable ({exc}); `docker compose up -d postgres`")
    from config import settings

    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    return url


def _write_workbook(path: Path, sheets: dict[str, list[list[object]]]) -> None:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for sheet_name, rows in sheets.items():
        sheet = workbook.create_sheet(title=sheet_name)
        for row in rows:
            sheet.append(row)
    workbook.save(path)


def _count_rows(database_url: str, org_id: str, table_name: str) -> int:
    import psycopg

    schema = f"org_{org_id}"
    with psycopg.connect(database_url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}"')
            cur.execute(f"SELECT COUNT(*) FROM {table_name}")
            row = cur.fetchone()
            return int(row[0] if row else 0)


def _invoice_state(database_url: str, org_id: str) -> tuple[list[str], list[str]]:
    import psycopg

    schema = f"org_{org_id}"
    with psycopg.connect(database_url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema}"')
            cur.execute("SELECT invoice_id FROM fact_invoice ORDER BY invoice_id")
            invoices = [str(row[0]) for row in cur.fetchall()]
            cur.execute("SELECT invoice_id FROM fact_ar_aging ORDER BY invoice_id")
            aging = [str(row[0]) for row in cur.fetchall()]
    return invoices, aging


def _mechanical_invoice_sheets(*, invoice_id: str, include_aging: bool) -> dict[str, list[list[object]]]:
    sheets: dict[str, list[list[object]]] = {
        "dim_customer": [
            ["customer_code", "customer_name", "industry", "channel"],
            ["CUS-001", "Honda Viet Nam", "automotive", "oem"],
        ],
        "fact_invoice": [
            [
                "invoice_id",
                "order_id",
                "customer_code",
                "invoice_date",
                "due_date",
                "gross_amount",
                "vat_amount",
                "net_amount",
                "paid_amount",
                "status",
            ],
            [invoice_id, "SO-001", "CUS-001", "2026-05-02", "2026-05-30", 1000, 100, 1100, 200, "partial"],
        ],
    }
    if include_aging:
        sheets["fact_ar_aging"] = [
            ["customer_code", "invoice_id", "snapshot_date", "days_outstanding", "outstanding_amount", "bucket"],
            ["CUS-001", invoice_id, "2026-05-31", 29, 900, "1-30"],
        ]
    return sheets


def _column_exists(database_url: str, org_id: str, table_name: str, column_name: str) -> bool:
    import psycopg

    schema = f"org_{org_id}"
    with psycopg.connect(database_url, connect_timeout=10) as conn:
        row = conn.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = %s
              AND table_name = %s
              AND column_name = %s
            LIMIT 1
            """,
            (schema, table_name, column_name),
        ).fetchone()
    return row is not None


def test_postgres_import_converges_missing_template_column_before_copy(pg_url: str, tmp_path: Path, monkeypatch) -> None:
    """Old tenant schemas missing a current template column are patched before import copy."""
    import psycopg
    from config import settings
    from data_uploader import import_excel_to_postgres
    from postgres_pool import close_all_pools
    from tenant_provisioner import drop_tenant, provision_tenant

    org_id = f"pg_schema_{uuid.uuid4().hex[:8]}"
    source_path = tmp_path / "mechanical_schema_convergence.xlsx"
    _write_workbook(
        source_path,
        {
            "dim_product": [
                ["sku", "product_name", "category", "unit_cost", "unit_price"],
                ["SKU-GEAR-02", "Gear housing", "finished_good", 128000, 198000],
            ],
            "dim_customer": [
                ["customer_code", "customer_name", "industry", "channel"],
                ["CUS-001", "Samsung Supplier Center", "electronics", "oem"],
            ],
            "fact_sales_order": [
                [
                    "order_id",
                    "sku",
                    "customer_code",
                    "order_date",
                    "promised_date",
                    "actual_ship_date",
                    "qty",
                    "unit_price",
                    "revenue",
                    "cogs",
                    "status",
                ],
                [
                    "SO-001",
                    "SKU-GEAR-02",
                    "CUS-001",
                    "2026-05-01",
                    "2026-05-04",
                    "2026-05-05",
                    10,
                    198000,
                    1980000,
                    1280000,
                    "shipped",
                ],
            ],
        },
    )

    monkeypatch.setattr(settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    close_all_pools()

    try:
        provision_tenant(org_id, industry="mechanical_manufacturing", database_url=pg_url)
        with psycopg.connect(pg_url, connect_timeout=10) as conn:
            conn.execute(f'ALTER TABLE "org_{org_id}".fact_sales_order DROP COLUMN actual_ship_date')
            conn.commit()
        close_all_pools()

        assert _column_exists(pg_url, org_id, "fact_sales_order", "actual_ship_date") is False

        result = import_excel_to_postgres(
            source_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
        )

        assert result.tables["fact_sales_order"] == 1
        assert _column_exists(pg_url, org_id, "fact_sales_order", "actual_ship_date") is True

        with psycopg.connect(pg_url, connect_timeout=10) as conn:
            row = conn.execute(
                f'SELECT actual_ship_date FROM "org_{org_id}".fact_sales_order WHERE order_id = %s',
                ("SO-001",),
            ).fetchone()
        assert str(row[0]) == "2026-05-05"
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass


def test_import_route_returns_structured_409_for_unresolved_schema_drift(monkeypatch, tmp_path: Path) -> None:
    """A real schema-level import exception must stay a structured 409, not leak as 500."""
    import main
    import routers.orgs as orgs_router

    captured_events: list[dict[str, object]] = []
    monkeypatch.setitem(
        sys.modules,
        "sentry_sdk",
        type("_FakeSentry", (), {"capture_event": staticmethod(captured_events.append)}),
    )
    monkeypatch.setattr(main.settings, "DB_PATH", str(tmp_path / "schema_drift_route.db"))
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "APP_API_KEY", "local-secret")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(main.settings, "DATABASE_URL", "postgresql://unit-test/not-used")
    monkeypatch.setattr(
        orgs_router,
        "get_org",
        lambda _org_id: {
            "org_id": "schema-drift-org",
            "org_name": "Schema Drift Org",
            "industry": "mechanical_manufacturing",
            "plan": "growth",
        },
    )
    monkeypatch.setattr(
        orgs_router,
        "build_preview_payload",
        lambda **_: {
            "summary": {"committable_tables_count": 1},
            "notes": [],
        },
    )

    def _raise_schema_drift(**_kwargs):
        raise RuntimeError('UndefinedColumn: column "legacy_only" of relation "fact_sales_order" does not exist')

    monkeypatch.setattr(orgs_router, "commit_with_mapping", _raise_schema_drift)

    with TestClient(main.app) as client:
        response = client.post(
            "/api/orgs/current/data/import",
            headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "schema-drift-org", "X-PTSC-Role": "Admin"},
            files={"file": ("sales.csv", b"order_id,sku\nSO-001,SKU-001\n", "text/csv")},
        )

    assert response.status_code == 409
    payload = response.json()
    assert payload["detail"]["code"] == "tenant_schema_mismatch"
    assert captured_events
    assert captured_events[-1]["message"] == "workspace_import_failure:tenant_schema_mismatch"
    assert captured_events[-1]["tags"]["status_code"] == "409"
    assert payload["detail"]["template_slug"] == "mechanical_manufacturing"


def test_postgres_partial_dim_reimport_does_not_cascade_delete_mechanical_facts(pg_url: str, tmp_path: Path) -> None:
    """A dim-only reimport must fail loudly, not CASCADE-delete dependent facts."""
    from data_uploader import import_excel_to_postgres
    from postgres_pool import close_all_pools
    from tenant_provisioner import drop_tenant

    org_id = f"pg_import_{uuid.uuid4().hex[:8]}"
    full_path = tmp_path / "mechanical_full.xlsx"
    dim_product_path = tmp_path / "dim_product_only.xlsx"
    _write_workbook(
        full_path,
        {
            "dim_machine": [
                ["machine_code", "machine_name", "machine_type", "production_line", "capacity_per_hour"],
                ["MC-CNC-01", "Haas ST-20", "cnc_lathe", "LINE-A", 42],
            ],
            "dim_product": [
                ["sku", "product_name", "category", "unit_cost", "unit_price"],
                ["SKU-GEAR-02", "Gear housing", "finished_good", 128000, 198000],
            ],
            "dim_customer": [
                ["customer_code", "customer_name", "industry", "channel"],
                ["CUS-001", "Samsung Supplier Center", "electronics", "oem"],
            ],
            "fact_production_run": [
                ["run_id", "machine_code", "sku", "run_date", "shift", "planned_qty", "actual_qty", "defect_qty"],
                ["RUN-001", "MC-CNC-01", "SKU-GEAR-02", "2026-05-01", "day", 100, 92, 2],
            ],
            "fact_sales_order": [
                ["order_id", "sku", "customer_code", "order_date", "qty", "unit_price", "revenue", "cogs", "status"],
                ["SO-001", "SKU-GEAR-02", "CUS-001", "2026-05-03", 10, 198000, 1980000, 1280000, "shipped"],
            ],
        },
    )
    _write_workbook(
        dim_product_path,
        {
            "dim_product": [
                ["sku", "product_name", "category", "unit_cost", "unit_price"],
                ["SKU-GEAR-02", "Gear housing updated", "finished_good", 130000, 199000],
            ],
        },
    )

    try:
        import_excel_to_postgres(
            full_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
        )
        before_sales = _count_rows(pg_url, org_id, "fact_sales_order")
        before_runs = _count_rows(pg_url, org_id, "fact_production_run")
        assert before_sales == 1
        assert before_runs == 1

        with pytest.raises(Exception):
            import_excel_to_postgres(
                dim_product_path,
                database_url=pg_url,
                org_id=org_id,
                template="mechanical_manufacturing",
                replace=True,
                tables_to_replace={"dim_product"},
            )
        close_all_pools()

        assert _count_rows(pg_url, org_id, "fact_sales_order") == before_sales
        assert _count_rows(pg_url, org_id, "fact_production_run") == before_runs
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass


def test_postgres_partial_invoice_import_is_fail_closed_and_rolls_back(
    pg_url: str,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Invoice-only replace is rejected; full replace works; mid-copy failure rolls back."""
    import data_uploader
    from data_uploader import ImportDependencyConflict, import_excel_to_postgres
    from postgres_pool import close_all_pools
    from tenant_provisioner import drop_tenant

    org_id = f"pg_invoice_{uuid.uuid4().hex[:8]}"
    baseline_path = tmp_path / "invoice_baseline.xlsx"
    invoice_only_path = tmp_path / "invoice_only.xlsx"
    full_replacement_path = tmp_path / "invoice_full_replacement.xlsx"
    rollback_path = tmp_path / "invoice_rollback.xlsx"
    _write_workbook(
        baseline_path,
        _mechanical_invoice_sheets(invoice_id="INV-BASE", include_aging=True),
    )
    _write_workbook(
        invoice_only_path,
        _mechanical_invoice_sheets(invoice_id="INV-PARTIAL", include_aging=False),
    )
    _write_workbook(
        full_replacement_path,
        _mechanical_invoice_sheets(invoice_id="INV-FULL", include_aging=True),
    )
    _write_workbook(
        rollback_path,
        _mechanical_invoice_sheets(invoice_id="INV-ROLLBACK", include_aging=True),
    )

    try:
        import_excel_to_postgres(
            baseline_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
        )
        assert _invoice_state(pg_url, org_id) == (["INV-BASE"], ["INV-BASE"])

        with pytest.raises(ImportDependencyConflict) as exc_info:
            import_excel_to_postgres(
                invoice_only_path,
                database_url=pg_url,
                org_id=org_id,
                template="mechanical_manufacturing",
                replace=True,
                tables_to_replace={"fact_invoice"},
            )
        assert exc_info.value.parent_table == "fact_invoice"
        assert exc_info.value.child_table == "fact_ar_aging"
        assert _invoice_state(pg_url, org_id) == (["INV-BASE"], ["INV-BASE"])

        result = import_excel_to_postgres(
            full_replacement_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
            tables_to_replace={"dim_customer", "fact_invoice", "fact_ar_aging"},
        )
        assert result.tables["fact_invoice"] == 1
        assert result.tables["fact_ar_aging"] == 1
        assert _invoice_state(pg_url, org_id) == (["INV-FULL"], ["INV-FULL"])

        real_copy = data_uploader._copy_table_sqlite_to_postgres

        def _fail_during_invoice_copy(sqlite_conn, pg_conn, table_name):
            if table_name == "fact_invoice":
                raise RuntimeError("injected mid-commit failure")
            return real_copy(sqlite_conn, pg_conn, table_name)

        monkeypatch.setattr(data_uploader, "_copy_table_sqlite_to_postgres", _fail_during_invoice_copy)
        with pytest.raises(RuntimeError, match="injected mid-commit failure"):
            import_excel_to_postgres(
                rollback_path,
                database_url=pg_url,
                org_id=org_id,
                template="mechanical_manufacturing",
                replace=True,
                tables_to_replace={"dim_customer", "fact_invoice", "fact_ar_aging"},
            )
        close_all_pools()
        assert _invoice_state(pg_url, org_id) == (["INV-FULL"], ["INV-FULL"])
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass


def test_import_route_returns_409_for_fk_dependency_without_mutation(
    pg_url: str,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The real upload endpoint surfaces the FK guard as a Vietnamese 409 payload."""
    import main
    from data_uploader import import_excel_to_postgres
    from org_store import create_org_with_admin
    from postgres_pool import close_all_pools
    from tenant_provisioner import drop_tenant

    org_id = f"pg_route_{uuid.uuid4().hex[:8]}"
    baseline_path = tmp_path / "route_invoice_baseline.xlsx"
    invoice_only_path = tmp_path / "route_invoice_only.xlsx"
    _write_workbook(
        baseline_path,
        _mechanical_invoice_sheets(invoice_id="INV-BASE", include_aging=True),
    )
    _write_workbook(
        invoice_only_path,
        {"fact_invoice": _mechanical_invoice_sheets(invoice_id="INV-NEW", include_aging=False)["fact_invoice"]},
    )

    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "route_control_plane.db"))
    monkeypatch.setattr(main.settings, "DB_PATH", str(tmp_path / "route_control_plane.db"))
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "APP_API_KEY", "local-secret")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "DATA_CONNECTOR", "postgres")
    monkeypatch.setattr(main.settings, "DATABASE_URL", pg_url)
    close_all_pools()

    try:
        create_org_with_admin(
            user_id="owner@fk-import.test",
            user_email="owner@fk-import.test",
            org_id=org_id,
            org_name="FK Import Org",
            industry="mechanical_manufacturing",
            role="admin",
            plan="active",
        )
        import_excel_to_postgres(
            baseline_path,
            database_url=pg_url,
            org_id=org_id,
            template="mechanical_manufacturing",
            replace=True,
        )
        before = _invoice_state(pg_url, org_id)

        with TestClient(main.app) as client:
            response = client.post(
                "/api/orgs/current/data/import",
                headers={
                    "X-App-Key": "local-secret",
                    "X-PTSC-Org-Id": org_id,
                    "X-PTSC-Role": "Admin",
                },
                files={
                    "file": (
                        "invoice-only.xlsx",
                        invoice_only_path.read_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )

        assert response.status_code == 409, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "import_fk_dependency_conflict"
        assert detail["parent_table"] == "fact_invoice"
        assert detail["child_table"] == "fact_ar_aging"
        assert "Hãy import kèm" in detail["message"]
        assert _invoice_state(pg_url, org_id) == before
    finally:
        close_all_pools()
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass


def _column_type(database_url: str, org_id: str, table_name: str, column_name: str) -> str | None:
    import psycopg

    schema = f"org_{org_id}"
    with psycopg.connect(database_url, connect_timeout=10) as conn:
        row = conn.execute(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s AND column_name = %s
            """,
            (schema, table_name, column_name),
        ).fetchone()
    return row[0] if row else None


def test_postgres_actual_ship_date_drift_is_normalized_to_text(pg_url: str, monkeypatch) -> None:
    """Prod SQL-07 root cause: a tenant whose actual_ship_date was added as DATE by
    the historical patch drifts from promised_date (TEXT) → an uncast OTD comparison
    `actual_ship_date <= promised_date` raises 'operator does not exist: date <= text'
    on Postgres. apply_postgres_tenant_patches must normalize the column back to TEXT
    (matching schema.sql) so the comparison is text<=text again."""
    import uuid as _uuid

    import psycopg
    from config import settings
    from tenant_provisioner import apply_postgres_tenant_patches, drop_tenant, provision_tenant

    monkeypatch.setattr(settings, "DATABASE_URL", pg_url)
    org_id = f"otddrift_{_uuid.uuid4().hex[:8]}"
    schema = f"org_{org_id}"
    try:
        provision_tenant(org_id, industry="mechanical_manufacturing", database_url=pg_url)
        # Reproduce the drift the historical DATE patch produced.
        with psycopg.connect(pg_url, connect_timeout=10) as conn:
            conn.execute(
                f'ALTER TABLE "{schema}".fact_sales_order '
                "ALTER COLUMN actual_ship_date TYPE DATE USING actual_ship_date::date"
            )
            conn.commit()
        assert _column_type(pg_url, org_id, "fact_sales_order", "actual_ship_date") == "date"

        # The fix: patches normalize it back to TEXT (idempotent).
        apply_postgres_tenant_patches(database_url=pg_url)
        assert _column_type(pg_url, org_id, "fact_sales_order", "actual_ship_date") == "text"
        assert _column_type(pg_url, org_id, "fact_sales_order", "promised_date") == "text"

        # The exact prod OTD comparison must now run without a type error.
        with psycopg.connect(pg_url, connect_timeout=10) as conn:
            conn.execute(f'SET search_path TO "{schema}", public')
            conn.execute(
                "SELECT SUM(CASE WHEN o.actual_ship_date <= o.promised_date THEN 1 ELSE 0 END) "
                "FROM fact_sales_order o"
            ).fetchone()
    finally:
        try:
            drop_tenant(org_id, database_url=pg_url)
        except Exception:
            pass
