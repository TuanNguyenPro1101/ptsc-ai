from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from config import settings
from rag_embeddings import (
    embed_query,
    embed_texts,
    embedding_dim,
    embedding_model_name,
    to_pgvector,
)
from request_context import get_current_org_id


@dataclass(frozen=True)
class DocumentChunk:
    content: str
    page: int | None = None
    section: str = ""


@dataclass(frozen=True)
class IngestedDocument:
    doc_id: str
    title: str
    chunks: int
    source_path: str
    doc_type: str


def rag_database_url() -> str:
    return str(settings.RAG_DATABASE_URL or settings.LEARNING_DATABASE_URL or settings.DATABASE_URL or "").strip()


def _connect():
    """Yield a pooled Postgres connection for the RAG document store."""
    from postgres_pool import acquire
    database_url = rag_database_url()
    if not database_url:
        raise RuntimeError("RAG requires RAG_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")
    return acquire(database_url)


def _current_tenant_id(tenant_id: str | None = None) -> str:
    resolved = str(tenant_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


def ensure_document_tables() -> None:
    dim = embedding_dim()
    ddl = f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE IF NOT EXISTS documents (
        doc_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        title TEXT NOT NULL,
        source_path TEXT NOT NULL,
        doc_type TEXT NOT NULL,
        doc_date DATE,
        allowed_departments JSONB NOT NULL DEFAULT '[]'::jsonb,
        project_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
        metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE INDEX IF NOT EXISTS idx_documents_doc_type ON documents(doc_type);
    CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents(tenant_id);
    CREATE INDEX IF NOT EXISTS idx_documents_allowed_departments ON documents USING gin (allowed_departments);
    CREATE INDEX IF NOT EXISTS idx_documents_project_ids ON documents USING gin (project_ids);

    CREATE TABLE IF NOT EXISTS document_chunks (
        chunk_id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
        chunk_index INTEGER NOT NULL,
        content TEXT NOT NULL,
        content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
        page INTEGER,
        section TEXT,
        embedding vector({dim}) NOT NULL,
        embedding_model TEXT NOT NULL DEFAULT 'local-hash-v1',
        metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    );

    CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks(doc_id);
    CREATE INDEX IF NOT EXISTS idx_document_chunks_tenant ON document_chunks(tenant_id);
    CREATE INDEX IF NOT EXISTS idx_document_chunks_tsv ON document_chunks USING gin (content_tsv);
    CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
        ON document_chunks USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64);
    """
    with _connect() as conn:
        conn.execute(ddl)


def _doc_id_for_path(path: Path) -> str:
    digest = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:16]
    return f"doc_{digest}"


def infer_doc_type(path: Path) -> str:
    normalized = path.name.lower()
    if "hop dong" in normalized or "hop_dong" in normalized or "contract" in normalized:
        return "contract"
    if "quy che" in normalized or "quy_che" in normalized or "policy" in normalized:
        return "policy"
    if "quy dinh" in normalized or "quy_dinh" in normalized or "regulation" in normalized:
        return "regulation"
    if "cong van" in normalized or "cong_van" in normalized or "official" in normalized:
        return "official_letter"
    if "kiem toan" in normalized or "kiem_toan" in normalized or "audit" in normalized:
        return "audit"
    return "document"


def _read_text(path: Path) -> list[DocumentChunk]:
    text = path.read_text(encoding="utf-8")
    return [DocumentChunk(content=text, page=None, section=path.stem)]


def _read_pdf(path: Path) -> list[DocumentChunk]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF ingestion requires pypdf. Install backend requirements first.") from exc
    reader = PdfReader(str(path))
    pdf_tables = _extract_pdf_tables_by_page(path)
    chunks: list[DocumentChunk] = []
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        table_text = pdf_tables.get(index, "")
        combined = text.strip()
        if table_text:
            combined = f"{combined}\n\n[BẢNG DỮ LIỆU]\n{table_text}" if combined else table_text
        if combined:
            chunks.append(DocumentChunk(content=combined, page=index, section=f"p.{index}"))
    return chunks


def _format_pdf_table(table: list[list[Any]]) -> str:
    rows = []
    for row in table:
        cells = [str(cell or "").strip() for cell in row]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _extract_pdf_tables_by_page(path: Path) -> dict[int, str]:
    """Extract PDF tables once per file using pdfplumber when available."""
    try:
        import pdfplumber
    except ImportError:
        return {}

    try:
        result: dict[int, str] = {}
        with pdfplumber.open(str(path)) as pdf:
            for page_index, page in enumerate(pdf.pages, start=1):
                parts = [
                    formatted
                    for table in (page.extract_tables() or [])
                    if table and (formatted := _format_pdf_table(table))
                ]
                if parts:
                    result[page_index] = "\n\n".join(parts)
        return result
    except Exception:
        return {}


def _read_docx(path: Path) -> list[DocumentChunk]:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("DOCX ingestion requires python-docx. Install backend requirements first.") from exc
    doc = Document(str(path))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    return [DocumentChunk(content="\n\n".join(paragraphs), section=path.stem)]


def read_document(path: str | Path) -> list[DocumentChunk]:
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix in {".txt", ".md"}:
        return _read_text(source)
    if suffix == ".pdf":
        return _read_pdf(source)
    if suffix == ".docx":
        return _read_docx(source)
    raise ValueError("Supported RAG document formats: .txt, .md, .pdf, .docx")


def split_chunks(raw_chunks: list[DocumentChunk], *, max_chars: int = 1200, overlap: int = 150) -> list[DocumentChunk]:
    """Split raw chunks into smaller pieces for embedding.

    P3 #13: Uses semantic boundary detection — splits on section headers,
    article markers (Điều X, Mục X), numbered lists, and paragraph breaks
    before falling back to fixed-size splitting. This keeps logical units
    (e.g., a contract article, a policy section) intact.
    """
    output: list[DocumentChunk] = []
    for raw in raw_chunks:
        text = re.sub(r"\n{3,}", "\n\n", raw.content.strip())
        if not text:
            continue
        sections = _split_by_semantic_boundaries(text)
        buffer = ""
        for section_text in sections:
            candidate = f"{buffer}\n\n{section_text}".strip() if buffer else section_text
            if len(candidate) <= max_chars:
                buffer = candidate
                continue
            if buffer:
                output.append(DocumentChunk(content=buffer, page=raw.page, section=raw.section))
            if len(section_text) > max_chars:
                output.extend(
                    DocumentChunk(content=part, page=raw.page, section=raw.section)
                    for part in _split_large_text(section_text, max_chars=max_chars, overlap=overlap)
                )
                buffer = ""
            else:
                buffer = section_text
        if buffer:
            output.append(DocumentChunk(content=buffer, page=raw.page, section=raw.section))
    return output


def _split_large_text(text: str, *, max_chars: int, overlap: int) -> list[str]:
    parts: list[str] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    buffer = ""
    for paragraph in paragraphs:
        candidate = f"{buffer}\n\n{paragraph}".strip() if buffer else paragraph
        if len(candidate) <= max_chars:
            buffer = candidate
            continue
        if buffer:
            parts.append(buffer)
            buffer = ""
        while len(paragraph) > max_chars:
            parts.append(paragraph[:max_chars])
            paragraph = paragraph[max(1, max_chars - overlap):]
        buffer = paragraph
    if buffer:
        parts.append(buffer)
    return parts


# Vietnamese semantic boundary patterns for contract/policy documents
_SEMANTIC_BOUNDARY_PATTERN = re.compile(
    r"(?=(?:^|\n)\s*(?:"
    r"(?:Điều|Dieu|ĐIỀU)\s+\d+|"                  # Điều 1, Điều 2 (articles)
    r"(?:Mục|Muc|MỤC)\s+\d+|"                     # Mục 1 (sections)
    r"(?:Chương|Chuong|CHƯƠNG)\s+[IVXLCDM\d]+|"   # Chương I, Chương 2
    r"(?:Phụ lục|Phu luc|PHỤ LỤC)\s*[A-Z\d]|"    # Phụ lục A
    r"\d+\.\s+[A-ZĐ]|"                            # 1. Heading (numbered sections)
    r"[A-Z]{2,}[:\.]"                              # ALL CAPS HEADING: or HEADING.
    r"))",
    flags=re.IGNORECASE | re.MULTILINE,
)


def _split_by_semantic_boundaries(text: str) -> list[str]:
    """Split text on semantic boundaries (Vietnamese section markers).

    Returns the text split at article/section/chapter headings while keeping
    each heading with its content. Falls back to paragraph-level splitting if
    no semantic markers are found.
    """
    splits = _SEMANTIC_BOUNDARY_PATTERN.split(text)
    if len(splits) <= 1:
        # No semantic markers found — split by double-newline paragraphs
        return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return [s.strip() for s in splits if s.strip()]


class RagDocLimitError(RuntimeError):
    """Raised when indexing a new RAG document would exceed the org's tier limit."""


def _enforce_rag_doc_limit(tenant_id: str, doc_id: str) -> None:
    """Block NEW RAG docs past the tier limit. Re-indexing an existing doc (replace)
    and unprovisioned/demo orgs are always allowed."""
    try:
        from plan_enforcement import rag_doc_limit_status
    except Exception:
        return
    status = rag_doc_limit_status(tenant_id)
    if status.get("allowed", True):
        return
    # Replacing an already-indexed doc does not add to the count.
    try:
        with _connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM documents WHERE tenant_id = %s AND doc_id = %s LIMIT 1",
                (tenant_id, doc_id),
            ).fetchone()
        if row:
            return
    except Exception:
        pass
    raise RagDocLimitError(
        status.get("message")
        or f"RAG document limit reached ({status.get('current')}/{status.get('limit')}) for this plan."
    )


def ingest_document(
    path: str | Path,
    *,
    title: str | None = None,
    doc_type: str | None = None,
    doc_date: date | str | None = None,
    allowed_departments: list[str] | None = None,
    project_ids: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    tenant_id: str | None = None,
) -> IngestedDocument:
    ensure_document_tables()
    source = Path(path)
    raw_chunks = read_document(source)
    chunks = split_chunks(raw_chunks)
    resolved_doc_id = _doc_id_for_path(source)
    resolved_title = title or source.stem.replace("_", " ").replace("-", " ")
    resolved_type = doc_type or infer_doc_type(source)
    departments = allowed_departments or []
    projects = project_ids or []
    meta = metadata or {}
    resolved_tenant_id = _current_tenant_id(tenant_id)
    _enforce_rag_doc_limit(resolved_tenant_id, resolved_doc_id)

    # Batch-embed chunks once (cheaper than per-chunk for OpenAI/E5).
    chunk_texts = [c.content for c in chunks]
    chunk_vectors = embed_texts(chunk_texts) if chunk_texts else []
    embed_model = embedding_model_name()

    with _connect() as conn:
        conn.execute("DELETE FROM documents WHERE doc_id = %s", (resolved_doc_id,))
        conn.execute(
            """
            INSERT INTO documents (
                doc_id, tenant_id, title, source_path, doc_type, doc_date, allowed_departments, project_ids, metadata
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
            """,
            (
                resolved_doc_id,
                resolved_tenant_id,
                resolved_title,
                str(source),
                resolved_type,
                doc_date,
                json.dumps(departments, ensure_ascii=False),
                json.dumps(projects, ensure_ascii=False),
                json.dumps(meta, ensure_ascii=False),
            ),
        )
        for index, (chunk, vector) in enumerate(zip(chunks, chunk_vectors)):
            chunk_id = f"{resolved_doc_id}_chunk_{index:04d}"
            conn.execute(
                """
                INSERT INTO document_chunks (
                    chunk_id, tenant_id, doc_id, chunk_index, content, page, section, embedding, embedding_model, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s::jsonb)
                """,
                (
                    chunk_id,
                    resolved_tenant_id,
                    resolved_doc_id,
                    index,
                    chunk.content,
                    chunk.page,
                    chunk.section,
                    to_pgvector(vector),
                    embed_model,
                    json.dumps({}, ensure_ascii=False),
                ),
            )
    return IngestedDocument(
        doc_id=resolved_doc_id,
        title=resolved_title,
        chunks=len(chunks),
        source_path=str(source),
        doc_type=resolved_type,
    )


_VI_STOPWORDS = {
    "là", "gì", "của", "có", "về", "và", "cho", "với", "theo", "trong",
    "nói", "được", "các", "một", "từ", "đến", "hay", "hoặc", "như", "thế",
    "nào", "khi", "để", "tại", "ra", "đã", "sẽ", "đang", "bị", "được",
    "không", "cũng", "chỉ", "đó", "này", "đây", "rằng", "mà", "vì",
    "nhưng", "tuy", "dù", "nên", "thì", "lại", "cả", "ai", "gồm",
}


def list_documents(tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Return all documents for a tenant, ordered newest first."""
    ensure_document_tables()
    resolved_tenant_id = _current_tenant_id(tenant_id)
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT doc_id, title, doc_type, created_at, metadata
            FROM documents
            WHERE tenant_id = %s
            ORDER BY created_at DESC
            """,
            (resolved_tenant_id,),
        ).fetchall()
    result = []
    for row in rows:
        meta = row.get("metadata") or {}
        if isinstance(meta, str):
            try:
                import json as _json
                meta = _json.loads(meta)
            except Exception:
                meta = {}
        result.append(
            {
                "doc_id": row["doc_id"],
                "title": row["title"],
                "doc_type": row["doc_type"],
                "created_at": str(row["created_at"]) if row.get("created_at") else None,
                "size": meta.get("file_size_bytes"),
            }
        )
    return result


def delete_document(tenant_id: str | None = None, doc_id: str = "") -> bool:
    """Delete a document + chunks for a tenant. Returns True if found and deleted."""
    ensure_document_tables()
    resolved_tenant_id = _current_tenant_id(tenant_id)
    resolved_doc_id = str(doc_id or "").strip()
    if not resolved_doc_id:
        return False
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM documents WHERE tenant_id = %s AND doc_id = %s LIMIT 1",
            (resolved_tenant_id, resolved_doc_id),
        ).fetchone()
        if not row:
            return False
        # document_chunks.doc_id has ON DELETE CASCADE, so deleting the parent is enough.
        conn.execute(
            "DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
            (resolved_tenant_id, resolved_doc_id),
        )
    return True


def delete_sample_corpus_docs(tenant_id: str | None = None) -> int:
    """Delete bootstrap sample-corpus docs (+chunks) for a tenant. Returns count.

    Called on activation so paid workspaces start with an empty RAG corpus —
    sample docs are a trial-only demo aid; activated users upload their own docs.
    No-op when RAG is disabled. Best-effort: callers should not block on failure.
    """
    if not settings.ENABLE_RAG:
        return 0
    ensure_document_tables()
    resolved_tenant_id = _current_tenant_id(tenant_id)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT doc_id FROM documents WHERE tenant_id = %s AND metadata->>'bootstrap' = 'sample_corpus'",
            (resolved_tenant_id,),
        ).fetchall()
        doc_ids = [r["doc_id"] for r in rows]
        if not doc_ids:
            return 0
        # Defensive (independent of cascade): clear chunks then parents, scoped to tenant.
        conn.execute(
            "DELETE FROM document_chunks WHERE tenant_id = %s AND doc_id = ANY(%s)",
            (resolved_tenant_id, doc_ids),
        )
        conn.execute(
            "DELETE FROM documents WHERE tenant_id = %s AND metadata->>'bootstrap' = 'sample_corpus'",
            (resolved_tenant_id,),
        )
    return len(doc_ids)


def _segment_vietnamese(text: str) -> list[str]:
    """Segment Vietnamese text into compound words using underthesea if available.

    Falls back to whitespace splitting if underthesea is not installed.
    Vietnamese compound words like "báo giá", "hợp đồng", "doanh thu" are
    preserved as single tokens for better BM25 matching.
    """
    try:
        from underthesea import word_tokenize
        segmented = word_tokenize(text, format="list")
        return [w.replace(" ", "_") for w in segmented if w.strip()]
    except ImportError:
        return text.split()
    except Exception:
        return text.split()


def _build_tsquery_or(query: str) -> str:
    """Convert a natural-language query to a tsquery OR expression.

    Uses OR instead of AND so partial keyword matches contribute BM25 signal.
    Vietnamese stop words and tokens < 3 chars are filtered out.
    P2 #11: Uses Vietnamese word segmentation when underthesea is available,
    generating both compound and individual tokens for broader recall.
    """
    cleaned = re.sub(r"[^\w\s]", " ", query.lower())
    # Try Vietnamese segmentation for compound words
    segmented = _segment_vietnamese(cleaned)
    # Also include raw whitespace tokens for fallback matching
    raw_tokens = cleaned.split()
    all_tokens = list(dict.fromkeys(segmented + raw_tokens))  # dedupe, preserve order
    meaningful = [t for t in all_tokens if len(t) >= 3 and t not in _VI_STOPWORDS]
    if not meaningful:
        return ""
    return " | ".join(meaningful)


def search_documents(
    query: str,
    *,
    top_k: int | None = None,
    doc_types: list[str] | None = None,
    department: str = "",
    project_ids: list[str] | None = None,
    threshold: float | None = None,
    tenant_id: str | None = None,
) -> list[dict[str, Any]]:
    ensure_document_tables()
    limit = top_k or settings.RAG_TOP_K
    min_score = settings.RAG_SIMILARITY_THRESHOLD if threshold is None else threshold
    query_vector = to_pgvector(embed_query(query))
    tsquery_or = _build_tsquery_or(query)
    projects = project_ids or []
    types = [item for item in (doc_types or []) if item]
    resolved_tenant_id = _current_tenant_id(tenant_id)
    where_params: list[Any] = []
    filters = [
        "(1 - (c.embedding <=> %s::vector)) >= %s",
        "c.tenant_id = %s",
        "d.tenant_id = %s",
    ]
    where_params.extend([query_vector, min_score, resolved_tenant_id, resolved_tenant_id])

    if types:
        filters.append("d.doc_type = ANY(%s)")
        where_params.append(types)
    if department:
        filters.append("(d.allowed_departments = '[]'::jsonb OR d.allowed_departments ? %s)")
        where_params.append(department)
    if projects:
        filters.append("(d.project_ids = '[]'::jsonb OR d.project_ids ?| %s)")
        where_params.append(projects)

    where_clause = " AND ".join(filters)

    # Hybrid scoring: 70% vector cosine + 30% BM25 (OR-token tsquery).
    # ts_rank_cd normalization=1 → rank/(rank+1), bounded [0,1].
    # OR-token query gives partial BM25 credit when only some query words appear.
    if tsquery_or:
        sql = f"""
            SELECT
                d.doc_id, d.title, d.doc_type, d.source_path, d.doc_date,
                c.chunk_id, c.chunk_index, c.content, c.page, c.section,
                (1 - (c.embedding <=> %s::vector)) AS vector_score,
                ts_rank_cd(c.content_tsv, to_tsquery('simple', %s), 1) AS text_score,
                (1 - (c.embedding <=> %s::vector)) * 0.7
                    + LEAST(ts_rank_cd(c.content_tsv, to_tsquery('simple', %s), 1), 1.0) * 0.3
                    AS hybrid_score
            FROM document_chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE {where_clause}
            ORDER BY hybrid_score DESC
            LIMIT %s
        """
        params: list[Any] = [query_vector, tsquery_or, query_vector, tsquery_or, *where_params, limit]
    else:
        sql = f"""
            SELECT
                d.doc_id, d.title, d.doc_type, d.source_path, d.doc_date,
                c.chunk_id, c.chunk_index, c.content, c.page, c.section,
                (1 - (c.embedding <=> %s::vector)) AS vector_score,
                0.0::float AS text_score,
                (1 - (c.embedding <=> %s::vector)) AS hybrid_score
            FROM document_chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE {where_clause}
            ORDER BY hybrid_score DESC
            LIMIT %s
        """
        params = [query_vector, query_vector, *where_params, limit]

    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        page = row.get("page")
        citation = f"{row['title']}"
        if page:
            citation += f", p.{page}"
        elif row.get("section"):
            citation += f", {row['section']}"
        results.append(
            {
                "doc_id": row["doc_id"],
                "chunk_id": row["chunk_id"],
                "title": row["title"],
                "doc_type": row["doc_type"],
                "source_path": row["source_path"],
                "doc_date": str(row["doc_date"]) if row.get("doc_date") else None,
                "page": page,
                "section": row.get("section") or "",
                "content": row["content"],
                "score": round(float(row.get("hybrid_score") or 0.0), 4),
                "vector_score": round(float(row.get("vector_score") or 0.0), 4),
                "text_score": round(float(row.get("text_score") or 0.0), 4),
                "citation": citation,
            }
        )
    return results
