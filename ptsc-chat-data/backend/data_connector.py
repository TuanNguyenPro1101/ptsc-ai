from __future__ import annotations

import asyncio
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import aiosqlite

from config import settings


class DataConnector(Protocol):
    async def execute(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        ...

    async def get_schema(self) -> dict[str, list[str]]:
        ...

    async def test_connection(self) -> bool:
        ...


@dataclass
class SQLiteConnector:
    db_path: str

    async def execute(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        timeout_seconds = max(float(settings.SQL_TIMEOUT_SECONDS), 0.1)
        progress_steps = max(int(settings.SQL_PROGRESS_HANDLER_STEPS or 10000), 1)
        connect_uri = self.db_path.startswith("file:")

        async with aiosqlite.connect(self.db_path, uri=connect_uri) as db:
            db.row_factory = aiosqlite.Row
            deadline = time.monotonic() + timeout_seconds if timeout_seconds > 0 else None

            def _progress_handler() -> int:
                if deadline is None:
                    return 0
                return 1 if time.monotonic() > deadline else 0

            await db.set_progress_handler(_progress_handler, progress_steps)
            async with db.execute(sql) as cursor:
                fetched = await cursor.fetchmany(settings.MAX_RESULT_ROWS + 1)
                rows = [dict(row) for row in fetched[:settings.MAX_RESULT_ROWS]]
                columns = [col[0] for col in cursor.description] if cursor.description else []
                await db.set_progress_handler(None, 0)
                return rows, columns

    async def get_schema(self) -> dict[str, list[str]]:
        async with aiosqlite.connect(self.db_path, uri=self.db_path.startswith("file:")) as db:
            async with db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") as cursor:
                tables = [str(row[0]) for row in await cursor.fetchall()]
            schema: dict[str, list[str]] = {}
            for table in tables:
                async with db.execute(f"PRAGMA table_info({table})") as cursor:
                    schema[table] = [str(row[1]) for row in await cursor.fetchall()]
            return schema

    async def test_connection(self) -> bool:
        async with aiosqlite.connect(self.db_path, uri=self.db_path.startswith("file:")) as db:
            async with db.execute("SELECT 1") as cursor:
                row = await cursor.fetchone()
                return bool(row and row[0] == 1)


@dataclass
class DuckDBConnector:
    db_path: str

    def _connect(self):
        try:
            import duckdb
        except ImportError as exc:
            raise RuntimeError("DATA_CONNECTOR=duckdb requires duckdb package. Install with: pip install duckdb") from exc

        suffix = Path(self.db_path).suffix.lower()
        if suffix in {".sqlite", ".sqlite3", ".db"}:
            conn = duckdb.connect(":memory:")
            sqlite_path = self.db_path.replace("'", "''")
            conn.execute("INSTALL sqlite")
            conn.execute("LOAD sqlite")
            conn.execute(f"ATTACH '{sqlite_path}' AS sqlite_db (TYPE sqlite, READ_ONLY)")
            conn.execute("USE sqlite_db")
            return conn
        return duckdb.connect(self.db_path, read_only=True)

    async def execute(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        return await asyncio.to_thread(self._execute_sync, sql)

    def _execute_sync(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        conn = self._connect()
        try:
            cursor = conn.execute(sql)
            columns = [col[0] for col in (cursor.description or [])]
            fetched = cursor.fetchmany(settings.MAX_RESULT_ROWS + 1)
            rows = [dict(zip(columns, row)) for row in fetched[: settings.MAX_RESULT_ROWS]]
            return rows, columns
        finally:
            conn.close()

    async def get_schema(self) -> dict[str, list[str]]:
        return await asyncio.to_thread(self._get_schema_sync)

    def _get_schema_sync(self) -> dict[str, list[str]]:
        conn = self._connect()
        try:
            tables = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
            schema: dict[str, list[str]] = {}
            for table in tables:
                schema[str(table)] = [row[1] for row in conn.execute(f"PRAGMA table_info('{table}')").fetchall()]
            return schema
        finally:
            conn.close()

    async def test_connection(self) -> bool:
        return await asyncio.to_thread(self._test_connection_sync)

    def _test_connection_sync(self) -> bool:
        conn = self._connect()
        try:
            return conn.execute("SELECT 1").fetchone()[0] == 1
        finally:
            conn.close()


def build_data_connector(db_path: str, connector_type: str | None = None) -> DataConnector:
    normalized = str(connector_type or settings.DATA_CONNECTOR or "sqlite").strip().lower()
    if normalized == "sqlite":
        return SQLiteConnector(db_path=db_path)
    if normalized == "duckdb":
        return DuckDBConnector(db_path=db_path)
    raise RuntimeError("DATA_CONNECTOR must be one of: sqlite, duckdb")
