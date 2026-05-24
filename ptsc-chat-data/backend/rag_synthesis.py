"""RAG answer synthesis — generate a grounded answer from retrieved chunks.

When the document_lookup path retrieves relevant chunks, this module calls a
lightweight LLM to synthesize a coherent Vietnamese answer that cites the source
documents. This replaces the Phase 2 "retrieval-only" behavior where users had
to click through raw citations manually.

Disabled when RAG_SYNTHESIS_ENABLED=false — callers receive the legacy static
message unchanged.
"""

from __future__ import annotations

import logging
from typing import Any

from llm import generate_text_sync
from pii import mask as _pii_mask
from config import settings
from prompts.rag import (  # noqa: F401
    RAG_SYNTHESIS_PROMPT_VERSION,
    RAG_SYNTHESIS_SYSTEM_PROMPT as _SYNTHESIS_SYSTEM_PROMPT,
    RAG_SYNTHESIS_USER_PROMPT as _SYNTHESIS_USER_TEMPLATE,
)

logger = logging.getLogger(__name__)

def _format_chunks_for_synthesis(hits: list[dict[str, Any]]) -> str:
    """Format retrieved chunks into a numbered text block for the LLM."""
    parts = []
    for i, h in enumerate(hits, 1):
        title = h.get("title", "Tài liệu")
        page = h.get("page")
        section = h.get("section") or ""
        loc = f"trang {page}" if page else (section if section else "")
        content = str(h.get("content") or "").strip()[:1200]
        header = f"[{i}] {title}"
        if loc:
            header += f" ({loc})"
        parts.append(f"{header}\n{content}")
    return "\n\n---\n\n".join(parts)


def synthesize_answer(question: str, hits: list[dict[str, Any]]) -> str | None:
    """Generate a grounded answer from RAG hits.

    Returns the synthesized answer string, or None if synthesis is disabled,
    no hits are available, or the LLM call fails.
    """
    if not settings.RAG_SYNTHESIS_ENABLED:
        return None
    if not hits:
        return None
    if not str(getattr(settings, "OPENAI_API_KEY", "") or "").strip().startswith("sk-"):
        return None

    try:
        chunks_text = _format_chunks_for_synthesis(hits[:5])
        user_prompt = _SYNTHESIS_USER_TEMPLATE.format(
            question=_pii_mask(question),
            chunks_text=chunks_text,
        )

        answer = generate_text_sync(
            kind="rag_synthesis",
            system_prompt=_SYNTHESIS_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.1,
            force_model=settings.RAG_SYNTHESIS_MODEL,
            max_output_tokens=settings.RAG_SYNTHESIS_MAX_TOKENS,
            timeout=settings.RAG_SYNTHESIS_TIMEOUT_SECONDS,
        ).strip()

        return answer if answer else None
    except Exception as exc:
        logger.warning("RAG synthesis failed, falling back to retrieval-only: %s", exc)
        return None
