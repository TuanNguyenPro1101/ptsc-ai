"""Reranker for RAG hits — cross-encoder first, LLM fallback.

P1 #5: Prefers a local cross-encoder model (ms-marco-MiniLM-L-6-v2 or similar)
for fast, cheap reranking (~50ms vs 500ms for LLM). Falls back to the
LLM-based reranker if sentence-transformers/cross-encoder is not installed.

After vector search returns top-K chunks, this module scores each chunk's
relevance to the query and returns them in ranked order, keeping only the
top-N results.

Disabled when RAG_RERANKER_ENABLED=false — callers receive the original
vector-scored list unchanged.
"""

from __future__ import annotations

import json
import logging
import threading

from config import settings
from llm import generate_text_sync

logger = logging.getLogger(__name__)

_DOC_TYPE_VI = {
    "contract": "Hợp đồng",
    "policy": "Quy chế/Chính sách",
    "regulation": "Quy định",
    "official_letter": "Công văn",
    "audit": "Báo cáo kiểm toán",
    "document": "Tài liệu",
}

from prompts.rag import (  # noqa: F401
    RAG_RERANK_PROMPT_VERSION,
    RAG_RERANK_SYSTEM_PROMPT as _SYSTEM_PROMPT,
    RAG_RERANK_USER_PROMPT as _RERANK_PROMPT,
)


def _format_chunks(hits: list[dict]) -> str:
    parts = []
    for i, h in enumerate(hits):
        title = h.get("title", "")
        doc_type_raw = h.get("doc_type") or "document"
        doc_type_vi = _DOC_TYPE_VI.get(doc_type_raw, doc_type_raw)
        section = h.get("section") or ""
        content = str(h.get("content") or "")[:800]
        header = f"[{i}] [{doc_type_vi}] {title}"
        if section:
            header += f" — {section}"
        parts.append(f"{header}\n{content}")
    return "\n\n---\n\n".join(parts)


def _annotate_hits(
    hits: list[dict],
    *,
    rerank_mode: str,
    reranker_applied: bool,
    reranker_scores: list[float | None] | None = None,
) -> list[dict]:
    annotated: list[dict] = []
    ordered_scores = list(reranker_scores or [])
    for index, hit in enumerate(hits):
        payload = dict(hit)
        payload["rerank_mode"] = rerank_mode
        payload["reranker_applied"] = reranker_applied
        score = ordered_scores[index] if index < len(ordered_scores) else None
        payload["reranker_score"] = round(float(score), 6) if score is not None else None
        annotated.append(payload)
    return annotated


def _slice_hits(hits: list[dict], top_n: int) -> list[dict]:
    trimmed = hits[:top_n] if top_n < len(hits) else list(hits)
    return _annotate_hits(trimmed, rerank_mode="slice", reranker_applied=False)


def rerank(question: str, hits: list[dict], top_n: int | None = None) -> list[dict]:
    """Return hits reranked by relevance score.

    Strategy:
    1. Try cross-encoder reranking (fast, local, no API cost) if enabled
    2. Try LLM reranking if RAG_LLM_RERANKER_ENABLED=true
    3. Fall back to deterministic score-based sort (no extra LLM call)
    """
    if not settings.RAG_RERANKER_ENABLED:
        return _annotate_hits(list(hits), rerank_mode="disabled", reranker_applied=False)

    n = top_n if top_n is not None else settings.RAG_RERANKER_TOP_N
    if len(hits) <= 1:
        return _annotate_hits(list(hits), rerank_mode="single", reranker_applied=False)

    if getattr(settings, "RAG_CROSS_ENCODER_RERANKER_ENABLED", False) is True:
        cross_result = _rerank_cross_encoder(question, hits, n)
        if cross_result is not None:
            return cross_result
        # Cross-encoder enabled but failed — try LLM if enabled, else deterministic
        if getattr(settings, "RAG_LLM_RERANKER_ENABLED", False):
            return _rerank_llm(question, hits, n)
        return _slice_hits(hits, n)

    # No cross-encoder — use LLM reranker only if explicitly enabled
    if getattr(settings, "RAG_LLM_RERANKER_ENABLED", False):
        return _rerank_llm(question, hits, n)

    # Default production path: deterministic score sort (no extra LLM call)
    # Hits are already sorted by hybrid_score from search_documents, just trim
    return _slice_hits(hits, n)


# ---------------------------------------------------------------------------
# Cross-encoder reranker (P1 #5)
# ---------------------------------------------------------------------------

_cross_encoder_lock = threading.Lock()
_cross_encoder_model = None
_cross_encoder_attempted = False


def _get_cross_encoder():
    """Lazy-load cross-encoder model. Returns None if not available."""
    global _cross_encoder_model, _cross_encoder_attempted
    with _cross_encoder_lock:
        if _cross_encoder_attempted:
            return _cross_encoder_model
        _cross_encoder_attempted = True
        try:
            from sentence_transformers import CrossEncoder
            model_name = str(settings.RAG_CROSS_ENCODER_MODEL or "cross-encoder/ms-marco-MiniLM-L-6-v2")
            _cross_encoder_model = CrossEncoder(model_name)
            logger.info("Cross-encoder reranker loaded: %s", model_name)
        except ImportError:
            logger.info("sentence-transformers not available, using LLM reranker")
        except Exception as exc:
            logger.warning("Failed to load cross-encoder: %s", exc)
        return _cross_encoder_model


def _rerank_cross_encoder(question: str, hits: list[dict], top_n: int) -> list[dict] | None:
    """Rerank using cross-encoder model. Returns None if unavailable."""
    model = _get_cross_encoder()
    if model is None:
        return None

    try:
        pairs = [(question, str(h.get("content") or "")[:512]) for h in hits]
        scores = model.predict(pairs)
        scored_hits = [(float(score), hit) for score, hit in zip(scores, hits)]
        scored_hits.sort(key=lambda x: x[0], reverse=True)
        top_hits = scored_hits[:top_n]
        ordered_scores = [score for score, _ in top_hits]
        ordered_hits = [hit for _, hit in top_hits]
        return _annotate_hits(
            ordered_hits,
            rerank_mode="cross_encoder",
            reranker_applied=True,
            reranker_scores=ordered_scores,
        )
    except Exception as exc:
        logger.warning("Cross-encoder rerank failed, falling back to LLM: %s", exc)
        return None


# ---------------------------------------------------------------------------
# LLM reranker (fallback)
# ---------------------------------------------------------------------------

def _rerank_llm(question: str, hits: list[dict], top_n: int) -> list[dict]:
    """LLM-based reranking fallback."""
    try:
        chunks_text = _format_chunks(hits)
        user_prompt = _RERANK_PROMPT.format(
            question=question, chunks_text=chunks_text, n=len(hits)
        )

        raw = generate_text_sync(
            kind="rag_reranker",
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.0,
            force_model=settings.RAG_RERANKER_MODEL,
            max_output_tokens=256,
        )

        # Extract JSON array from response (handle markdown code blocks)
        if "```" in raw:
            raw = raw.split("```")[1].lstrip("json").strip()
        ranked_indices: list[int] = json.loads(raw)

        if not isinstance(ranked_indices, list):
            raise ValueError("Reranker did not return a list")

        valid = [i for i in ranked_indices if isinstance(i, int) and 0 <= i < len(hits)]
        seen = set(valid)
        # Append any indices the model omitted (keep all hits, just reordered)
        for i in range(len(hits)):
            if i not in seen:
                valid.append(i)

        reranked = [hits[i] for i in valid]
        ordered = reranked[:top_n] if top_n < len(reranked) else reranked
        # LLM reranking returns order only, not calibrated logits; keep this as
        # an ordinal telemetry signal instead of pretending it is comparable to
        # vector/text/fusion scores.
        ordinal_scores = [1.0 / float(rank + 1) for rank in range(len(ordered))]
        return _annotate_hits(
            ordered,
            rerank_mode="llm",
            reranker_applied=True,
            reranker_scores=ordinal_scores,
        )

    except Exception as exc:
        logger.warning("RAG LLM reranker failed, using original order: %s", exc)
        return _slice_hits(hits, top_n)
