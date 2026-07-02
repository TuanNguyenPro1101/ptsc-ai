from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from data_connector import build_data_connector
from postgres_pool import close_all_pools
from request_context import RequestContext, request_context_scope
from tenant_provisioner import drop_tenant, provision_tenant


pytestmark = pytest.mark.postgres


@pytest.fixture()
def pg_url() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("PTSC_TEST_POSTGRES_URL") or ""
    if not url.startswith("postgres"):
        pytest.skip("Postgres lane requires DATABASE_URL/PTSC_TEST_POSTGRES_URL")
    return url


def _raw_connect(pg_url: str):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(pg_url, row_factory=dict_row)


def test_tenant_data_queries_do_not_fall_through_to_public(pg_url: str) -> None:
    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    close_all_pools()

    org_id = "scope_gap_org"
    shadow_table_created = False
    marker = "PUBLIC-FALLTHROUGH-BU"

    with _raw_connect(pg_url) as conn:
        existing = conn.execute("SELECT to_regclass('public.dim_business_unit') AS reg").fetchone()
        if not existing or existing["reg"] is None:
            conn.execute(
                """
                CREATE TABLE public.dim_business_unit (
                    business_unit_id TEXT PRIMARY KEY,
                    unit_code TEXT NOT NULL UNIQUE,
                    unit_name TEXT NOT NULL,
                    operation_zone TEXT NOT NULL,
                    manager_name TEXT,
                    established_date DATE
                )
                """
            )
            shadow_table_created = True
        conn.execute(
            """
            INSERT INTO public.dim_business_unit (
                business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date
            ) VALUES (%s, 'PFB', 'Public Fallback Unit', 'South', 'Verifier', DATE '2024-01-01')
            """,
            (marker,),
        )
        conn.execute(f'CREATE SCHEMA IF NOT EXISTS "org_{org_id}"')
        conn.commit()

    try:
        connector = build_data_connector(pg_url, connector_type="postgres")
        with request_context_scope(RequestContext(org_id=org_id, role="admin")):
            with pytest.raises(RuntimeError, match="does not exist"):
                asyncio.run(
                    connector.execute(
                        "SELECT COUNT(*) AS n FROM dim_business_unit WHERE business_unit_id = 'PUBLIC-FALLTHROUGH-BU'"
                    )
                )
    finally:
        with _raw_connect(pg_url) as conn:
            conn.execute("DELETE FROM public.dim_business_unit WHERE business_unit_id = %s", (marker,))
            if shadow_table_created:
                conn.execute("DROP TABLE public.dim_business_unit")
            conn.execute(f'DROP SCHEMA IF EXISTS "org_{org_id}" CASCADE')
            conn.commit()
        close_all_pools()


def test_tenants_remain_isolated_from_each_other(pg_url: str) -> None:
    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    close_all_pools()

    org_a = "tenant_iso_a"
    org_b = "tenant_iso_b"

    try:
        provision_tenant(org_a, industry="heavy_industry", database_url=pg_url)
        provision_tenant(org_b, industry="heavy_industry", database_url=pg_url)

        with _raw_connect(pg_url) as conn:
            conn.execute(
                """
                INSERT INTO "org_tenant_iso_b".dim_business_unit (
                    business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date
                ) VALUES ('BU-B', 'BUB', 'Tenant B Unit', 'South', 'Owner B', DATE '2024-01-01')
                ON CONFLICT (business_unit_id) DO NOTHING
                """
            )
            conn.commit()

        connector = build_data_connector(pg_url, connector_type="postgres")

        with request_context_scope(RequestContext(org_id=org_a, role="admin")):
            rows_a, cols_a = asyncio.run(
                connector.execute(
                    "SELECT COUNT(*) AS n FROM dim_business_unit WHERE business_unit_id = 'BU-B'"
                )
            )

        with request_context_scope(RequestContext(org_id=org_b, role="admin")):
            rows_b, cols_b = asyncio.run(
                connector.execute(
                    "SELECT COUNT(*) AS n FROM dim_business_unit WHERE business_unit_id = 'BU-B'"
                )
            )

        assert cols_a == ["n"]
        assert cols_b == ["n"]
        assert rows_a == [{"n": 0}]
        assert rows_b == [{"n": 1}]
    finally:
        drop_tenant(org_a, database_url=pg_url)
        drop_tenant(org_b, database_url=pg_url)
        close_all_pools()
