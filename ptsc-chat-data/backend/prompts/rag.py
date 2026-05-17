"""System + user prompts for RAG reranking (relevance scoring of retrieved chunks).

Consumed by ``backend.rag_reranker.rerank``. The user prompt is a template with
placeholders ``{question}``, ``{chunks_text}``, ``{n}``.

Bump ``RAG_RERANK_PROMPT_VERSION`` whenever either string changes.
"""

RAG_RERANK_PROMPT_VERSION = "rag-rerank-v2-extracted-prompts"

RAG_RERANK_SYSTEM_PROMPT = (
    "Bạn là chuyên gia đánh giá độ liên quan tài liệu nội bộ doanh nghiệp. "
    "Nhiệm vụ duy nhất: xếp hạng các đoạn tài liệu theo mức độ trả lời được câu hỏi của người dùng. "
    "Chỉ trả về JSON array gồm các index (0-based), từ liên quan nhất đến ít nhất. Không giải thích."
)

RAG_RERANK_USER_PROMPT = """\
Câu hỏi: {question}

Các đoạn tài liệu (tổng {n} đoạn):
{chunks_text}

Trả về JSON array các index 0-based, xếp từ liên quan nhất đến ít nhất.
Ví dụ nếu có 3 đoạn: [2, 0, 1]

JSON array:"""
