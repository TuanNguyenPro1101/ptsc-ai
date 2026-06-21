"""RAG answer synthesis — generate a grounded answer from retrieved chunks.

When the document_lookup path retrieves relevant chunks, this module calls a
lightweight LLM to synthesize a coherent Vietnamese answer that cites the source
documents. This replaces the Phase 2 "retrieval-only" behavior where users had
to click through raw citations manually.

Disabled when RAG_SYNTHESIS_ENABLED=false — callers receive the legacy static
message unchanged.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from llm import generate_text_sync
from pii import mask as _pii_mask
from config import settings
from cache import get_named_cache, set_named_cache
from prompts.rag import (  # noqa: F401
    RAG_SYNTHESIS_PROMPT_VERSION,
    RAG_SYNTHESIS_SYSTEM_PROMPT as _SYNTHESIS_SYSTEM_PROMPT,
    RAG_SYNTHESIS_USER_PROMPT as _SYNTHESIS_USER_TEMPLATE,
)

logger = logging.getLogger(__name__)
_GROUNDING_VERSION = "rag-grounding-v1"


def _effective_max_output_tokens() -> int:
    # Honour the configured budget — no artificial latency clamp. The
    # anti-truncation budget (>= 1000) is deliberate; see commit e4ac3e0.
    return max(int(getattr(settings, "RAG_SYNTHESIS_MAX_TOKENS", 1200) or 1200), 1)


def _format_chunks_for_synthesis(hits: list[dict[str, Any]]) -> str:
    """Format retrieved chunks into a numbered text block for the LLM."""
    parts = []
    chunk_char_limit = max(int(getattr(settings, "RAG_SYNTHESIS_CHUNK_CHAR_LIMIT", 900) or 900), 1)
    source_limit = max(int(getattr(settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4) or 4), 1)
    for i, h in enumerate(hits[:source_limit], 1):
        title = h.get("title", "Tài liệu")
        page = h.get("page")
        section = h.get("section") or ""
        loc = f"trang {page}" if page else (section if section else "")
        content = str(h.get("content") or "").strip()[:chunk_char_limit]
        header = f"[{i}] {title}"
        if loc:
            header += f" ({loc})"
        parts.append(f"{header}\n{content}")
    return "\n\n---\n\n".join(parts)


def _synthesis_cache_key(question: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a cache key payload for RAG synthesis results."""
    from request_context import get_current_org_id
    org_id = str(get_current_org_id() or "default").strip()
    normalized_q = question.strip().lower()
    source_fingerprints: list[dict[str, str]] = []
    for h in hits[:5]:
        content_hash = hashlib.sha1(str(h.get("content") or "").encode("utf-8")).hexdigest()[:16]
        source_fingerprints.append(
            {
                "chunk_id": str(h.get("chunk_id") or ""),
                "doc_id": str(h.get("doc_id") or ""),
                "page": str(h.get("page") or ""),
                "content_hash": content_hash,
            }
        )
    return {
        "org_id": org_id,
        "question": normalized_q,
        "sources": source_fingerprints,
        "prompt_version": RAG_SYNTHESIS_PROMPT_VERSION,
        "grounding_version": _GROUNDING_VERSION,
        "max_tokens": _effective_max_output_tokens(),
        "chunk_char_limit": max(int(getattr(settings, "RAG_SYNTHESIS_CHUNK_CHAR_LIMIT", 900) or 900), 1),
        "source_limit": max(int(getattr(settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4) or 4), 1),
    }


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

    cache_payload = _synthesis_cache_key(question, hits)
    cached = get_named_cache("rag_synthesis", cache_payload)
    if cached and isinstance(cached, str):
        from rag_grounding import verify_rag_answer

        verified = verify_rag_answer(cached, hits[: max(int(getattr(settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4) or 4), 1)])
        if verified.ok:
            return cached

    try:
        source_limit = max(int(getattr(settings, "RAG_SYNTHESIS_SOURCE_LIMIT", 4) or 4), 1)
        chunks_text = _format_chunks_for_synthesis(hits[:source_limit])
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
            max_output_tokens=_effective_max_output_tokens(),
            timeout=settings.RAG_SYNTHESIS_TIMEOUT_SECONDS,
        ).strip()

        if answer:
            from rag_grounding import verify_rag_answer

            verified = verify_rag_answer(answer, hits[:source_limit])
            if not verified.ok:
                logger.warning(
                    "RAG synthesis rejected by grounding checks: citations=%s unknown_numbers=%s",
                    verified.invalid_citations,
                    verified.unknown_numbers,
                )
                return None
            ttl = int(getattr(settings, "RAG_SYNTHESIS_CACHE_TTL_SECONDS", 3600) or 3600)
            set_named_cache("rag_synthesis", cache_payload, answer, ttl=ttl)
            return answer
        return None
    except Exception as exc:
        logger.warning("RAG synthesis failed, falling back to retrieval-only: %s", exc)
        return None
