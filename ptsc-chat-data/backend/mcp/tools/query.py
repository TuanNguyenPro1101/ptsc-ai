"""MCP tool handler: orca.query — SQL analytics query."""
from __future__ import annotations

from typing import Any

from config import settings
from sql_engine import run_pipeline


async def handle(input_data: dict[str, Any], *, org_id: str, db_path: str) -> dict[str, Any]:
    """Dispatch orca.query tool call to sql_engine.run_pipeline.

    Returns a subset of the full pipeline response safe for external agents:
    sql, rows (PII-masked by gateway), columns, tables_used.
    """
    question = str(input_data.get("question") or "").strip()
    if not question:
        return {"error": "question is required", "rows": [], "sql": ""}

    result = await run_pipeline(question, db_path)
    return {
        "sql": str(result.get("sql") or ""),
        "rows": result.get("rows") or [],
        "columns": result.get("columns") or [],
        "tables_used": result.get("tables_used") or [],
        "row_count": len(result.get("rows") or []),
        "intent": result.get("request_intent") or "",
    }
