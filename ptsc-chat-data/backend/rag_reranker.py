"""LLM-based reranker for RAG hits.

After vector search returns top-K chunks, this module calls a lightweight LLM
(RAG_RERANKER_MODEL, default gpt-5.4-nano) to score each chunk's relevance to
the query and returns them in ranked order, keeping only the top-N results.

The reranker prompt asks the model to return a JSON list of chunk indices
(0-based) sorted from most to least relevant. This is cheaper than synthesis
(no answer generation) and more accurate than cosine similarity alone for
Vietnamese document questions where keyword overlap is weak.

Disabled when RAG_RERANKER_ENABLED=false — callers receive the original
vector-scored list unchanged.
"""

from __future__ import annotations

import json
import logging

import openai as _openai

from config import settings

logger = logging.getLogger(__name__)

_DOC_TYPE_VI = {
    "contract": "Hợp đồng",
    "policy": "Quy chế/Chính sách",
    "regulation": "Quy định",
    "official_letter": "Công văn",
    "audit": "Báo cáo kiểm toán",
    "document": "Tài liệu",
}

_SYSTEM_PROMPT = (
    "Bạn là chuyên gia đánh giá độ liên quan tài liệu nội bộ doanh nghiệp dầu khí (PTSC). "
    "Nhiệm vụ duy nhất: xếp hạng các đoạn tài liệu theo mức độ trả lời được câu hỏi của người dùng. "
    "Chỉ trả về JSON array gồm các index (0-based), từ liên quan nhất đến ít nhất. Không giải thích."
)

_RERANK_PROMPT = """\
Câu hỏi: {question}

Các đoạn tài liệu (tổng {n} đoạn):
{chunks_text}

Trả về JSON array các index 0-based, xếp từ liên quan nhất đến ít nhất.
Ví dụ nếu có 3 đoạn: [2, 0, 1]

JSON array:"""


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


def rerank(question: str, hits: list[dict], top_n: int | None = None) -> list[dict]:
    """Return hits reranked by LLM relevance score.

    Falls back to original order on any error (LLM unavailable, parse failure).
    """
    if not settings.RAG_RERANKER_ENABLED or len(hits) <= 1:
        return hits

    n = top_n if top_n is not None else settings.RAG_RERANKER_TOP_N
    if len(hits) <= n and len(hits) == 1:
        return hits

    try:
        client = _openai.OpenAI(api_key=settings.OPENAI_API_KEY)

        chunks_text = _format_chunks(hits)
        user_prompt = _RERANK_PROMPT.format(
            question=question, chunks_text=chunks_text, n=len(hits)
        )

        response = client.chat.completions.create(
            model=settings.RAG_RERANKER_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=256,
        )
        raw = (response.choices[0].message.content or "").strip()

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
        return reranked[:n] if n < len(reranked) else reranked

    except Exception as exc:
        logger.warning("RAG reranker failed, using original order: %s", exc)
        return hits[:n] if n < len(hits) else hits
