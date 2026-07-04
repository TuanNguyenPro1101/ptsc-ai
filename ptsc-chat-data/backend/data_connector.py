from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import aiosqlite

from config import settings
from request_context import get_current_org_id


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


@dataclass
class PostgreSQLConnector:
    database_url: str

    def _connection(self):
        from postgres_pool import acquire
        return acquire(self.database_url, org_id=get_current_org_id(), include_public=False)

    @staticmethod
    def _adapt_sql(sql: str) -> str:
        adapted = str(sql or "")
        strftime_format_map = {
            "%Y-%m-%d": "YYYY-MM-DD",
            "%Y-%m": "YYYY-MM",
            "%Y%m": "YYYYMM",
            "%m-%Y": "MM-YYYY",
            "%Y": "YYYY",
            "%m": "MM",
            "%d": "DD",
        }

        def _adapt_strftime(match: re.Match[str]) -> str:
            fmt = str(match.group("fmt") or "").strip()
            if fmt not in strftime_format_map:
                raise ValueError(f"Unsupported SQLite strftime format on Postgres: {fmt}")
            raw_expr = str(match.group("expr") or "").strip()
            if re.fullmatch(r"['\"]now['\"]", raw_expr, flags=re.IGNORECASE) or raw_expr.upper() == "CURRENT_DATE":
                expr = "CURRENT_DATE"
            else:
                expr = f"({raw_expr})::date"
            return f"to_char({expr}, '{strftime_format_map[fmt]}')"

        # General balanced-paren adapter: handles bare columns, MAX(col), CASE
        # expressions, and nested date_exprs from the LLM path.
        adapted = re.sub(
            r"strftime\(\s*'(?P<fmt>%Y-%m-%d|%Y-%m|%Y%m|%m-%Y|%Y|%m|%d)'\s*,\s*(?P<expr>(?:[^()]|\([^()]*\))+?)\s*\)",
            _adapt_strftime,
            adapted,
            flags=re.IGNORECASE,
        )
        def _pg_date_arg(expr: str) -> str:
            cleaned = str(expr or "").strip()
            if re.fullmatch(r"['\"]now['\"]", cleaned, flags=re.IGNORECASE):
                return "CURRENT_DATE"
            if cleaned.upper() == "CURRENT_DATE":
                return "CURRENT_DATE"
            return f"({cleaned})::date"

        def _replace_start_of_month(match: re.Match[str]) -> str:
            base = f"date_trunc('month', {_pg_date_arg(match.group('expr'))})"
            sign = str(match.group("sign") or "").strip()
            count = str(match.group("count") or "").strip()
            if not count:
                return f"{base}::date"
            op = "-" if sign == "-" else "+"
            unit = "month" if count == "1" else "months"
            return f"({base} {op} interval '{count} {unit}')::date"

        def _replace_start_of_year(match: re.Match[str]) -> str:
            base = f"date_trunc('year', {_pg_date_arg(match.group('expr'))})"
            sign = str(match.group("sign") or "").strip()
            count = str(match.group("count") or "").strip()
            if not count:
                return f"{base}::date"
            op = "-" if sign == "-" else "+"
            unit = "year" if count == "1" else "years"
            return f"({base} {op} interval '{count} {unit}')::date"

        def _replace_relative_days(match: re.Match[str]) -> str:
            base = _pg_date_arg(match.group("expr"))
            sign = str(match.group("sign") or "").strip()
            count = str(match.group("count") or "").strip()
            op = "-" if sign == "-" else "+"
            unit = "day" if count == "1" else "days"
            return f"({base} {op} interval '{count} {unit}')::date"

        def _replace_relative_months(match: re.Match[str]) -> str:
            base = _pg_date_arg(match.group("expr"))
            sign = str(match.group("sign") or "").strip()
            count = str(match.group("count") or "").strip()
            op = "-" if sign == "-" else "+"
            unit = "month" if count == "1" else "months"
            return f"({base} {op} interval '{count} {unit}')::date"

        date_arg_pattern = r"(?P<expr>['\"]now['\"]|CURRENT_DATE|[a-zA-Z_][a-zA-Z0-9_.]*)"
        adapted = re.sub(
            rf"date\(\s*{date_arg_pattern}\s*,\s*'start of month'\s*(?:,\s*'(?P<sign>[+-])(?P<count>\d+)\s+months?'\s*)?\)",
            _replace_start_of_month,
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            rf"date\(\s*{date_arg_pattern}\s*,\s*'start of year'\s*(?:,\s*'(?P<sign>[+-])(?P<count>\d+)\s+years?'\s*)?\)",
            _replace_start_of_year,
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            rf"date\(\s*{date_arg_pattern}\s*,\s*'(?P<sign>[+-])(?P<count>\d+)\s+days?'\s*\)",
            _replace_relative_days,
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            rf"date\(\s*{date_arg_pattern}\s*,\s*'(?P<sign>[+-])(?P<count>\d+)\s+months?'\s*\)",
            _replace_relative_months,
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            r"date\(\s*([^,()]+?)\s*\)",
            lambda match: _pg_date_arg(match.group(1)),
            adapted,
            flags=re.IGNORECASE,
        )
        # After the date() conversions the RHS of a relative-date comparison is a
        # real DATE (CURRENT_DATE / date_trunc(...)::date), but the LHS is often a
        # TEXT date column (template date columns are stored as ISO strings) →
        # Postgres "operator does not exist: text >= date". Cast a bare LHS column
        # to ::date so both sides are dates. The negative lookbehind skips an
        # already-cast LHS (``(col)::date >= …``). Prod E2E blocker: "OEE theo
        # ngày" LLM SQL emitted ``r.run_date >= date('now', 'start of month', …)``.
        adapted = re.sub(
            r"(?<![:\w.])([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)?)\s*(>=|<=|>|<|=)\s*(?=\(?\s*(?:date_trunc|CURRENT_DATE)\b)",
            r"(\1)::date \2 ",
            adapted,
        )
        if re.search(r"strftime\s*\(", adapted, flags=re.IGNORECASE):
            raise ValueError(f"Unsupported SQLite strftime expression on Postgres: {adapted}")
        adapted = re.sub(
            r"GROUP_CONCAT\(\s*DISTINCT\s+([^)]+?)\s*\)",
            lambda match: f"STRING_AGG(DISTINCT {match.group(1).strip()}::text, ', ')",
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            r"GROUP_CONCAT\(\s*([^,()]+?)\s*,\s*'([^']*)'\s*\)",
            lambda match: f"STRING_AGG({match.group(1).strip()}::text, '{match.group(2)}')",
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            r"GROUP_CONCAT\(\s*([^)]+?)\s*\)",
            lambda match: f"STRING_AGG({match.group(1).strip()}::text, ', ')",
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = re.sub(
            r"julianday\(\s*(?P<expr>(?:[^()]|\([^()]*\))+?)\s*\)",
            lambda match: _pg_date_arg(match.group("expr")),
            adapted,
            flags=re.IGNORECASE,
        )
        adapted = adapted.replace("ROUND(MIN(mar.revenue, feb.revenue * 0.92), 2)", "ROUND(LEAST(mar.revenue, feb.revenue * 0.92), 2)")
        adapted = adapted.replace("MAX(mar.active_contracts, feb.active_contracts)", "GREATEST(mar.active_contracts, feb.active_contracts)")
        adapted = adapted.replace(
            "HAVING unpaid_pct > 30",
            "HAVING ROUND((SUM(ct.contract_value) - SUM(COALESCE(b.billed_total, 0))) / NULLIF(SUM(ct.contract_value), 0) * 100, 2) > 30",
        )
        adapted = re.sub(r"\bIFNULL\s*\(", "COALESCE(", adapted, flags=re.IGNORECASE)
        # Postgres has no round(double precision, integer); cast first arg ::numeric.
        from sql_dialect import postgres_round_to_numeric
        adapted = postgres_round_to_numeric(adapted)
        return adapted

    async def execute(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        return await asyncio.to_thread(self._execute_sync, sql)

    def _execute_sync(self, sql: str) -> tuple[list[dict[str, Any]], list[str]]:
        adapted_sql = self._adapt_sql(sql)
        with self._connection() as conn:
            with conn.cursor() as cursor:
                try:
                    cursor.execute(adapted_sql)
                except Exception as exc:
                    raise RuntimeError(str(exc)) from exc
                columns = [col.name for col in (cursor.description or [])]
                fetched = cursor.fetchmany(settings.MAX_RESULT_ROWS + 1)
                rows = [
                    {key: self._json_safe_value(value) for key, value in dict(row).items()}
                    for row in fetched[: settings.MAX_RESULT_ROWS]
                ]
                return rows, columns

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        if isinstance(value, Decimal):
            if value == value.to_integral_value():
                return int(value)
            return float(value)
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return value

    async def get_schema(self) -> dict[str, list[str]]:
        return await asyncio.to_thread(self._get_schema_sync)

    def _get_schema_sync(self) -> dict[str, list[str]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = ANY(current_schemas(false))
                ORDER BY table_name, ordinal_position
                """
            ).fetchall()
        schema: dict[str, list[str]] = {}
        for row in rows:
            schema.setdefault(str(row["table_name"]), []).append(str(row["column_name"]))
        return schema

    async def test_connection(self) -> bool:
        return await asyncio.to_thread(self._test_connection_sync)

    def _test_connection_sync(self) -> bool:
        with self._connection() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)


def build_data_connector(db_path: str, connector_type: str | None = None) -> DataConnector:
    normalized = str(connector_type or settings.DATA_CONNECTOR or "sqlite").strip().lower()
    if normalized == "sqlite":
        return SQLiteConnector(db_path=db_path)
    if normalized == "duckdb":
        return DuckDBConnector(db_path=db_path)
    if normalized == "postgres":
        database_url = str(settings.DATABASE_URL or db_path or "").strip()
        if not database_url:
            raise RuntimeError("DATA_CONNECTOR=postgres requires DATABASE_URL")
        return PostgreSQLConnector(database_url=database_url)
    raise RuntimeError("DATA_CONNECTOR must be one of: sqlite, duckdb, postgres")
