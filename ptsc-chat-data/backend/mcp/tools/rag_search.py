"""MCP tool handler: orca.rag.search — document corpus search."""
from __future__ import annotations

from typing import Any

from config import settings


async def handle(input_data: dict[str, Any], *, org_id: str, db_path: str) -> dict[str, Any]:
    """Dispatch orca.rag.search tool call to the RAG retrieval pipeline."""
    if not settings.ENABLE_RAG:
        return {"error": "RAG is not enabled for this deployment", "hits": []}

    query = str(input_data.get("query") or "").strip()
    top_k = int(input_data.get("top_k") or settings.RAG_TOP_K)
    if not query:
        return {"error": "query is required", "hits": []}

    try:
        from document_store import search_documents
        hits = await search_documents(query=query, org_id=org_id, top_k=top_k)
        return {
            "hits": hits,
            "hit_count": len(hits),
            "query": query,
        }
    except Exception as exc:
        return {"error": str(exc), "hits": []}
