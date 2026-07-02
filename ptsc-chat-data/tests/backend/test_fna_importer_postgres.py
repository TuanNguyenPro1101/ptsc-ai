"""Postgres-gated integration test for the F&A Excel importer (P1/C2).

The importer (`backend/fna_excel_importer.py`) writes to SQLite by default.
For pilot we want a sanity check that the same workbook → DataConnector flow
also works when `DATA_CONNECTOR=postgres`. Because spinning Postgres up in
unit-test sandboxes is costly and not always available, this test is gated
behind the `PTSC_TEST_POSTGRES_URL` env var:

    PTSC_TEST_POSTGRES_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai_test \\
        pytest tests/backend/test_fna_importer_postgres.py

The docker-compose stack (`ptsc-chat-data/docker-compose.yml`) already provides
a Postgres + pgvector service the test can reuse. CI runs only when the env is
present.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


pytestmark = pytest.mark.postgres


@pytest.fixture()
def pg_url() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("PTSC_TEST_POSTGRES_URL") or ""
    if not url.startswith("postgres"):
        pytest.skip("Postgres lane requires DATABASE_URL/PTSC_TEST_POSTGRES_URL")
    return url


def _seed_pg_with_script(pg_url: str) -> None:
    """Run the existing `scripts/seed_postgres_fna.py` against the test URL."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_seed_postgres_fna_test_module",
        ROOT / "scripts" / "seed_postgres_fna.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    # Most seed scripts expose a `main()` accepting a database URL kwarg or
    # parsing argv. Fall back gracefully if the script signature differs.
    if hasattr(module, "seed"):
        asyncio.run(module.seed(pg_url))  # type: ignore[func-returns-value]
    elif hasattr(module, "main"):
        sys_argv_backup = list(sys.argv)
        sys.argv = ["seed_postgres_fna.py", "--database-url", pg_url]
        try:
            module.main()
        finally:
            sys.argv = sys_argv_backup
    else:
        pytest.skip("seed_postgres_fna.py does not expose a callable entry point.")


def test_fna_data_connector_round_trips_against_postgres(pg_url: str) -> None:
    """Smoke test: connect via the application's PostgreSQLConnector and
    verify the seeded F&A schema is queryable end-to-end."""
    from config import settings
    from data_connector import build_data_connector
    from fna_data_contract import FNA_EXCEL_IMPORT_CONTRACT, validate_fna_schema
    from postgres_pool import close_all_pools

    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    _seed_pg_with_script(pg_url)

    connector = build_data_connector(pg_url, connector_type="postgres")
    schema = asyncio.run(connector.get_schema())
    errors = validate_fna_schema(schema, contract=FNA_EXCEL_IMPORT_CONTRACT)
    # The seed script uses the mart shape (with `profit`); Excel contract is a
    # subset, so it must validate. If anything is missing we surface the
    # specific table/column the seed forgot.
    assert errors == [], errors

    rows, cols = asyncio.run(
        connector.execute(
            "SELECT COUNT(*) AS n FROM dim_business_unit"
        )
    )
    assert rows and int(next(iter(rows[0].values())) or 0) >= 1, (rows, cols)
    close_all_pools()


def test_postgres_pool_handles_concurrent_queries(pg_url: str) -> None:
    """E3 — pool stress test. Fires N concurrent reads through the same
    `PostgreSQLConnector` and asserts no `OperationalError` and that the
    connection pool stays bounded by `POSTGRES_POOL_MAX`."""
    import psycopg
    from config import settings
    from data_connector import build_data_connector
    from postgres_pool import close_all_pools, get_pool

    settings.DATABASE_URL = pg_url
    settings.DATA_CONNECTOR = "postgres"
    settings.POSTGRES_POOL_MIN = 2
    settings.POSTGRES_POOL_MAX = 10
    close_all_pools()  # ensure pool is rebuilt with the test sizing

    _seed_pg_with_script(pg_url)
    connector = build_data_connector(pg_url, connector_type="postgres")

    async def _one_query(idx: int) -> int:
        rows, _cols = await connector.execute(
            f"SELECT {idx} AS marker, COUNT(*) AS n FROM dim_business_unit"
        )
        return int(rows[0].get("marker") if rows else -1)

    async def _run() -> list[int]:
        return await asyncio.gather(*[_one_query(i) for i in range(50)])

    try:
        results = asyncio.run(_run())
    except psycopg.OperationalError as exc:
        pytest.fail(f"Pool exhausted under concurrent load: {exc}")

    assert sorted(results) == list(range(50))
    pool = get_pool(pg_url)
    assert pool.max_size <= 10
    close_all_pools()
