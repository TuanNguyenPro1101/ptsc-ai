from __future__ import annotations

import hashlib
import json
import logging
import re
import csv
from contextlib import contextmanager
from dataclasses import dataclass, field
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

_log = logging.getLogger(__name__)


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
    telemetry: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentReadResult:
    chunks: list[DocumentChunk]
    parser_used: str
    conversion_status: str = ""
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class DocumentExtractionError(ValueError):
    """Raised when a document cannot be extracted into meaningful RAG chunks."""


STRUCTURED_DATA_NUDGE_MESSAGE = (
    "Tệp này trông giống dữ liệu bảng — nhập như bộ dữ liệu "
    "(số liệu chính xác) thay vì tài liệu (tham khảo)?"
)
STRUCTURED_DATA_IMPORT_ROUTE = "/workspace?hub=data&import=1"
TABULAR_NUMERIC_MIN_ROWS = 5
TABULAR_NUMERIC_MIN_COLS = 3
TABULAR_NUMERIC_RATIO = 0.60
TABULAR_NUMERIC_MAX_SCAN_ROWS = 200


def rag_database_url() -> str:
    return str(settings.RAG_DATABASE_URL or settings.LEARNING_DATABASE_URL or settings.DATABASE_URL or "").strip()


@contextmanager
def _connect(tenant_id: str | None = None):
    """Yield a pooled Postgres connection pinned to the public schema.

    The RAG document store (``documents`` / ``document_chunks``) is control-plane
    and lives ONLY in ``public``. A pooled connection acquired inside a tenant
    request resolves to ``search_path = 'org_<tenant>', public``; since the tenant
    schema carries EMPTY ``documents`` / ``document_chunks`` shadow tables (created
    at provisioning), an unqualified RAG query resolves to those empty tables and
    silently returns/writes nothing. Forcing ``search_path = public`` makes every
    RAG read/write hit the real rows regardless of the caller's tenant context.
    Tenant isolation is enforced by the explicit ``tenant_id`` filter in each query.
    """
    from postgres_pool import acquire
    database_url = rag_database_url()
    if not database_url:
        raise RuntimeError("RAG requires RAG_DATABASE_URL, LEARNING_DATABASE_URL, or DATABASE_URL")
    with acquire(database_url) as conn:
        try:
            conn.execute("SET search_path TO public")
        except Exception:
            pass  # SQLite has no schemas/search_path; unqualified names are correct there.
        yield conn


def _current_tenant_id(tenant_id: str | None = None) -> str:
    resolved = str(tenant_id or "").strip()
    if resolved:
        return resolved
    resolved = str(get_current_org_id() or "").strip()
    return resolved or "default"


logger = logging.getLogger(__name__)


def _ensure_hnsw_index_fail_open(conn, hnsw_index_ddl: str) -> None:
    """Build the pgvector HNSW index without ever crashing startup.

    The build's memory scales with the number of chunks and can exceed the
    server's maintenance_work_mem (Supabase default 32MB → ProgramLimitExceeded).
    A RAG index must NEVER take down the app: on failure we log and continue —
    RAG degrades to lexical/non-vector search until the index can be built.
    (2026-07-11 incident: an unguarded build crash-looped prod for hours.)
    """
    try:
        try:
            conn.execute("SET maintenance_work_mem = '256MB'")
        except Exception:
            pass  # best-effort; a pooled/managed PG may reject or ignore session GUCs
        conn.execute(hnsw_index_ddl)
    except Exception as exc:
        logger.warning(
            "HNSW vector index build skipped (%s); RAG uses non-vector search "
            "until the index can be built (raise Postgres maintenance_work_mem).",
            exc,
        )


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
        content_search TEXT,
        content_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', COALESCE(content_search, content))) STORED,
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
    """
    # The pgvector HNSW index is built SEPARATELY and FAIL-OPEN (below): its build
    # memory scales with row count and can exceed the server's maintenance_work_mem
    # (Supabase default 32MB). A RAG index must NEVER crash app startup — the app is
    # fully functional without it (RAG falls back to lexical/non-vector search).
    # 2026-07-11 incident: this exact build crash-looped prod (ProgramLimitExceeded).
    hnsw_index_ddl = """
        CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
            ON document_chunks USING hnsw (embedding vector_cosine_ops)
            WITH (m = 16, ef_construction = 64);
    """
    with _connect() as conn:
        conn.execute(ddl)
        _ensure_hnsw_index_fail_open(conn, hnsw_index_ddl)
        # R2 migration: add content_search column and migrate content_tsv generated expression
        # for existing tables that were created before this change.
        # content_tsv was previously: GENERATED ALWAYS AS (to_tsvector('simple', content))
        # Now it must be:             GENERATED ALWAYS AS (to_tsvector('simple', COALESCE(content_search, content)))
        # Postgres does not support ALTER COLUMN on generated columns — must DROP + ADD.
        # This migration is idempotent: checks column existence before acting.
        try:
            # Step 1: add content_search if missing
            conn.execute("""
                ALTER TABLE document_chunks
                ADD COLUMN IF NOT EXISTS content_search TEXT
            """)
            # Step 2: check if content_tsv still uses the old expression (no content_search ref)
            row = conn.execute("""
                SELECT generation_expression
                FROM information_schema.columns
                WHERE table_name = 'document_chunks'
                  AND column_name = 'content_tsv'
                  AND table_schema = current_schema()
            """).fetchone()
            if row:
                expr = str(row.get("generation_expression") or "").lower()
                if "content_search" not in expr:
                    # Old expression — migrate: drop generated column, re-add with new expression
                    conn.execute("ALTER TABLE document_chunks DROP COLUMN content_tsv")
                    conn.execute("""
                        ALTER TABLE document_chunks
                        ADD COLUMN content_tsv tsvector
                        GENERATED ALWAYS AS (to_tsvector('simple', COALESCE(content_search, content))) STORED
                    """)
                    conn.execute("""
                        CREATE INDEX IF NOT EXISTS idx_document_chunks_tsv
                        ON document_chunks USING gin (content_tsv)
                    """)
        except Exception:
            pass  # table may not exist yet (first run) — CREATE TABLE above handles it


def _doc_id_for_path(path: Path, tenant_id: str) -> str:
    identity = f"{tenant_id}:{path.resolve()}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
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


def _read_csv(path: Path) -> list[DocumentChunk]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return [DocumentChunk(content=text, page=None, section=path.stem)]


def _normalize_tabular_rows(rows: list[list[Any]]) -> list[list[str]]:
    normalized: list[list[str]] = []
    max_width = 0
    for row in rows:
        values = [str(cell or "").strip() for cell in row]
        while values and not values[-1]:
            values.pop()
        if not values or not any(values):
            continue
        normalized.append(values)
        max_width = max(max_width, len(values))
    if max_width <= 0:
        return []
    return [row + [""] * (max_width - len(row)) for row in normalized]


def _render_table_rows(rows: list[list[Any]]) -> str:
    normalized = _normalize_tabular_rows(rows)
    return "\n".join(" | ".join(row) for row in normalized)


def _count_pdf_pages(path: Path) -> int:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise DocumentExtractionError("PDF ingestion requires pypdf. Install backend requirements first.") from exc
    return len(PdfReader(str(path)).pages)


def _read_pdf_result(path: Path) -> DocumentReadResult:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise DocumentExtractionError("PDF ingestion requires pypdf. Install backend requirements first.") from exc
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
    if not chunks:
        raise DocumentExtractionError(
            "PDF không có text layer có thể trích xuất. Vui lòng OCR file trước khi upload."
        )
    return DocumentReadResult(
        chunks=chunks,
        parser_used="pypdf",
        metadata={
            "page_count": len(reader.pages),
            "table_count": len(pdf_tables),
            "ocr_required": False,
        },
    )


def _format_pdf_table(table: list[list[Any]]) -> str:
    return _render_table_rows(table)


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


def _read_docx_result(path: Path) -> DocumentReadResult:
    try:
        from docx import Document
    except ImportError as exc:
        raise DocumentExtractionError(
            "DOCX ingestion requires python-docx. Install backend requirements first."
        ) from exc
    doc = Document(str(path))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    table_count = 0
    for index, table in enumerate(doc.tables, start=1):
        rendered = _render_table_rows([[cell.text for cell in row.cells] for row in table.rows])
        if not rendered:
            continue
        table_count += 1
        parts.append(f"[BẢNG {index}]\n{rendered}")
    content = "\n\n".join(part for part in parts if part).strip()
    if not content:
        raise DocumentExtractionError("DOCX không có nội dung có thể trích xuất.")
    return DocumentReadResult(
        chunks=[DocumentChunk(content=content, section=path.stem)],
        parser_used="python-docx",
        metadata={"table_count": table_count},
    )


def _read_pptx_result(path: Path) -> DocumentReadResult:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise DocumentExtractionError(
            "PPTX ingestion requires python-pptx. Install backend requirements first."
        ) from exc

    presentation = Presentation(str(path))
    chunks: list[DocumentChunk] = []
    table_count = 0
    for slide_index, slide in enumerate(presentation.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            text = str(getattr(shape, "text", "") or "").strip()
            if text:
                parts.append(text)
            if getattr(shape, "has_table", False):
                rows = [
                    [cell.text for cell in row.cells]
                    for row in shape.table.rows
                ]
                rendered = _render_table_rows(rows)
                if rendered:
                    table_count += 1
                    parts.append(f"[BẢNG]\n{rendered}")
        content = "\n\n".join(part for part in parts if part).strip()
        if content:
            chunks.append(DocumentChunk(content=content, page=slide_index, section=f"slide {slide_index}"))
    if not chunks:
        raise DocumentExtractionError("PPTX không có nội dung có thể trích xuất.")
    return DocumentReadResult(
        chunks=chunks,
        parser_used="python-pptx",
        metadata={
            "slide_count": len(presentation.slides),
            "table_count": table_count,
        },
    )


def _read_xlsx_result(path: Path) -> DocumentReadResult:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise DocumentExtractionError(
            "XLSX ingestion requires openpyxl. Install backend requirements first."
        ) from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    chunks: list[DocumentChunk] = []
    try:
        for sheet in workbook.worksheets:
            rows = [
                list(row)
                for row in sheet.iter_rows(values_only=True)
            ]
            rendered = _render_table_rows(rows)
            if not rendered:
                continue
            content = f"[SHEET] {sheet.title}\n{rendered}"
            chunks.append(DocumentChunk(content=content, section=sheet.title))
    finally:
        workbook.close()
    if not chunks:
        raise DocumentExtractionError("XLSX không có ô dữ liệu có thể trích xuất.")
    return DocumentReadResult(
        chunks=chunks,
        parser_used="openpyxl",
        metadata={"sheet_count": len(chunks)},
    )


def _build_markitdown_result(
    source: Path,
    md_result: Any,
    *,
    warnings: list[str] | None = None,
) -> DocumentReadResult | None:
    if md_result.conversion_status != "converted" or not md_result.markdown.strip():
        return None

    chunks: list[DocumentChunk] = [
        DocumentChunk(content=md_result.markdown, page=None, section=source.stem)
    ]
    metadata: dict[str, Any] = {
        "conversion_status": md_result.conversion_status,
        "parser_used": "markitdown",
        "source_format": md_result.source_format or source.suffix.lower(),
    }
    collected_warnings = list(warnings or []) + list(md_result.warnings or [])
    if source.suffix.lower() == ".pdf":
        pdf_tables = _extract_pdf_tables_by_page(source)
        if pdf_tables:
            table_text = "\n\n".join(
                f"[BẢNG DỮ LIỆU - trang {pg}]\n{t}"
                for pg, t in sorted(pdf_tables.items())
            )
            chunks.append(DocumentChunk(content=table_text, section=f"{source.stem}_tables"))
        try:
            metadata["page_count"] = _count_pdf_pages(source)
        except Exception:
            metadata["page_count"] = 0
            collected_warnings.append("Không đọc được số trang PDF từ parser phụ trợ.")
        metadata["table_count"] = len(pdf_tables)
        metadata["ocr_required"] = False
    return DocumentReadResult(
        chunks=chunks,
        parser_used="markitdown",
        conversion_status=md_result.conversion_status,
        warnings=collected_warnings,
        metadata=metadata,
    )


def extract_document(path: str | Path) -> DocumentReadResult:
    source = Path(path)
    suffix = source.suffix.lower()
    warnings: list[str] = []
    conversion_status = ""

    if suffix in {".pdf", ".docx", ".pptx", ".xlsx"}:
        md_result = None
        try:
            from document_markdown import convert_upload_to_markdown

            md_result = convert_upload_to_markdown(
                file_path=source,
                filename=source.name,
                mime_type=None,
                org_id=None,
                purpose="rag",
            )
            conversion_status = str(md_result.conversion_status or "")
            result = _build_markitdown_result(source, md_result)
            if result is not None:
                return result
        except Exception as exc:
            conversion_status = conversion_status or "failed"
            warnings.append(f"MarkItDown fallback: {type(exc).__name__}")
            _log.warning("MarkItDown normalization skipped for %s, using fallback: %s", source.name, exc)
        if md_result and md_result.conversion_status in {"failed", "skipped"} and md_result.warnings:
            warnings.extend(str(item) for item in md_result.warnings if str(item).strip())

    if suffix in {".txt", ".md"}:
        chunks = _read_text(source)
        if not any(chunk.content.strip() for chunk in chunks):
            raise DocumentExtractionError("Tệp văn bản rỗng, không có nội dung để lập chỉ mục.")
        return DocumentReadResult(
            chunks=chunks,
            parser_used="text",
            conversion_status=conversion_status,
            warnings=warnings,
        )
    if suffix == ".csv":
        chunks = _read_csv(source)
        if not any(chunk.content.strip() for chunk in chunks):
            raise DocumentExtractionError("CSV rỗng, không có nội dung để lập chỉ mục.")
        return DocumentReadResult(
            chunks=chunks,
            parser_used="csv",
            conversion_status=conversion_status,
            warnings=warnings,
        )
    if suffix == ".pdf":
        result = _read_pdf_result(source)
        result.warnings.extend(warnings)
        result.conversion_status = conversion_status
        result.metadata["conversion_status"] = conversion_status
        return result
    if suffix == ".docx":
        result = _read_docx_result(source)
        result.warnings.extend(warnings)
        result.conversion_status = conversion_status
        result.metadata["conversion_status"] = conversion_status
        return result
    if suffix == ".pptx":
        result = _read_pptx_result(source)
        result.warnings.extend(warnings)
        result.conversion_status = conversion_status
        result.metadata["conversion_status"] = conversion_status
        return result
    if suffix == ".xlsx":
        result = _read_xlsx_result(source)
        result.warnings.extend(warnings)
        result.conversion_status = conversion_status
        result.metadata["conversion_status"] = conversion_status
        return result
    raise ValueError("Supported RAG document formats: .txt, .md, .csv, .pdf, .docx, .pptx, .xlsx")


def read_document(path: str | Path) -> list[DocumentChunk]:
    return extract_document(path).chunks


def _is_numeric_cell(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    raw = str(value).strip()
    if not raw:
        return False
    normalized = raw.replace(" ", "")
    normalized = re.sub(r"(vnd|vnđ|đ|usd|%|pcs|sets|kg|m2|m3)$", "", normalized, flags=re.IGNORECASE)
    normalized = normalized.replace(",", "").replace(".", "", normalized.count(".") - 1)
    return bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", normalized))


def _tabular_numeric_profile(rows: list[list[Any]]) -> dict[str, Any] | None:
    header_index = -1
    column_count = 0
    for index, row in enumerate(rows):
        non_empty = [cell for cell in row if str(cell or "").strip()]
        if len(non_empty) >= TABULAR_NUMERIC_MIN_COLS:
            header_index = index
            column_count = len(non_empty)
            break
    if header_index < 0:
        return None

    data_rows = [
        row[:column_count]
        for row in rows[header_index + 1:]
        if any(str(cell or "").strip() for cell in row[:column_count])
    ]
    if len(data_rows) < TABULAR_NUMERIC_MIN_ROWS or column_count < TABULAR_NUMERIC_MIN_COLS:
        return None

    total_cells = 0
    numeric_cells = 0
    for row in data_rows:
        for cell in row:
            if str(cell or "").strip() == "":
                continue
            total_cells += 1
            if _is_numeric_cell(cell):
                numeric_cells += 1
    if total_cells <= 0:
        return None
    ratio = numeric_cells / total_cells
    if ratio < TABULAR_NUMERIC_RATIO:
        return None
    return {
        "rows": len(data_rows),
        "columns": column_count,
        "numeric_ratio": round(ratio, 4),
    }


def detect_structured_data_nudge(path: str | Path, filename: str | None = None) -> dict[str, Any] | None:
    """Return a non-blocking RAG upload nudge when a file looks like numeric data.

    RAG can read spreadsheets as reference documents, but predominantly numeric
    grids should be directed to the structured importer for exact SQL/KPI math.
    """
    source = Path(path)
    suffix = Path(filename or source.name).suffix.lower() or source.suffix.lower()
    profile: dict[str, Any] | None = None
    try:
        if suffix == ".csv":
            with source.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
                sample = handle.read(4096)
                handle.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample)
                except csv.Error:
                    dialect = csv.excel
                rows = [row for _, row in zip(range(TABULAR_NUMERIC_MAX_SCAN_ROWS), csv.reader(handle, dialect))]
            profile = _tabular_numeric_profile(rows)
        elif suffix == ".xlsx":
            from openpyxl import load_workbook

            workbook = load_workbook(source, read_only=True, data_only=True)
            try:
                best: dict[str, Any] | None = None
                for sheet in workbook.worksheets:
                    rows = [
                        list(row)
                        for _, row in zip(
                            range(TABULAR_NUMERIC_MAX_SCAN_ROWS),
                            sheet.iter_rows(values_only=True),
                        )
                    ]
                    candidate = _tabular_numeric_profile(rows)
                    if not candidate:
                        continue
                    candidate = {**candidate, "sheet": sheet.title}
                    if best is None or candidate["numeric_ratio"] > best["numeric_ratio"]:
                        best = candidate
                profile = best
            finally:
                workbook.close()
    except Exception:
        return None

    if not profile:
        return None
    return {
        "type": "structured_data_nudge",
        "message": STRUCTURED_DATA_NUDGE_MESSAGE,
        "route": STRUCTURED_DATA_IMPORT_ROUTE,
        "source_kind": "document",
        **profile,
    }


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


def _file_checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_document_by_checksum(
    tenant_id: str | None,
    checksum: str,
) -> dict[str, Any] | None:
    resolved_tenant_id = _current_tenant_id(tenant_id)
    resolved_checksum = str(checksum or "").strip().lower()
    if not resolved_checksum:
        return None
    ensure_document_tables()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT
                d.doc_id,
                d.title,
                d.doc_type,
                d.source_path,
                d.metadata,
                COUNT(c.chunk_id) AS chunk_count
            FROM documents d
            LEFT JOIN document_chunks c
              ON c.doc_id = d.doc_id
             AND c.tenant_id = d.tenant_id
            WHERE d.tenant_id = %s
              AND LOWER(COALESCE(d.metadata->>'file_checksum', '')) = %s
            GROUP BY d.doc_id, d.title, d.doc_type, d.source_path, d.metadata
            ORDER BY d.created_at DESC
            LIMIT 1
            """,
            (resolved_tenant_id, resolved_checksum),
        ).fetchone()
    if not row:
        return None
    meta = row.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except Exception:
            meta = {}
    return {
        "doc_id": row["doc_id"],
        "title": row["title"],
        "doc_type": row["doc_type"],
        "source_path": row["source_path"],
        "chunks": int(row.get("chunk_count") or 0),
        "metadata": meta if isinstance(meta, dict) else {},
    }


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
    resolved_tenant_id = _current_tenant_id(tenant_id)
    checksum = _file_checksum(source)
    existing = find_document_by_checksum(resolved_tenant_id, checksum)
    if existing:
        existing_meta = existing.get("metadata") or {}
        return IngestedDocument(
            doc_id=str(existing["doc_id"]),
            title=str(existing["title"]),
            chunks=int(existing.get("chunks") or 0),
            source_path=str(existing.get("source_path") or source),
            doc_type=str(existing["doc_type"]),
            telemetry={
                "conversion_status": str(existing_meta.get("conversion_status") or ""),
                "parser_used": str(existing_meta.get("parser_used") or ""),
                "warnings": list(existing_meta.get("warnings") or []),
                "page_count": int(existing_meta.get("page_count") or 0),
                "sheet_count": int(existing_meta.get("sheet_count") or 0),
                "slide_count": int(existing_meta.get("slide_count") or 0),
                "table_count": int(existing_meta.get("table_count") or 0),
                "checksum": checksum,
                "idempotent": True,
                "duplicate_of_doc_id": str(existing["doc_id"]),
            },
        )

    extracted = extract_document(source)
    raw_chunks = extracted.chunks
    chunks = split_chunks(raw_chunks)
    if not chunks:
        raise DocumentExtractionError("Tài liệu không có đoạn nội dung nào đủ nghĩa để lập chỉ mục.")
    resolved_doc_id = _doc_id_for_path(source, resolved_tenant_id)
    resolved_title = title or source.stem.replace("_", " ").replace("-", " ")
    resolved_type = doc_type or infer_doc_type(source)
    departments = allowed_departments or []
    projects = project_ids or []
    meta = {
        **(metadata or {}),
        **dict(extracted.metadata or {}),
        "warnings": list(extracted.warnings or []),
        "parser_used": extracted.parser_used,
        "conversion_status": extracted.conversion_status or str((extracted.metadata or {}).get("conversion_status") or ""),
        "file_checksum": checksum,
    }
    _enforce_rag_doc_limit(resolved_tenant_id, resolved_doc_id)

    # Batch-embed chunks once (cheaper than per-chunk for OpenAI/E5).
    chunk_texts = [c.content for c in chunks]
    chunk_vectors = embed_texts(chunk_texts) if chunk_texts else []
    embed_model = embedding_model_name()

    with _connect() as conn:
        conn.execute(
            "DELETE FROM document_chunks WHERE tenant_id = %s AND doc_id = %s",
            (resolved_tenant_id, resolved_doc_id),
        )
        conn.execute(
            "DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
            (resolved_tenant_id, resolved_doc_id),
        )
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
            # R2: segment content for symmetric BM25 matching
            content_search = _segment_for_search(chunk.content)
            conn.execute(
                """
                INSERT INTO document_chunks (
                    chunk_id, tenant_id, doc_id, chunk_index, content, content_search,
                    page, section, embedding, embedding_model, metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s::jsonb)
                """,
                (
                    chunk_id,
                    resolved_tenant_id,
                    resolved_doc_id,
                    index,
                    chunk.content,
                    content_search,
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
        telemetry={
            "conversion_status": str(meta.get("conversion_status") or ""),
            "parser_used": str(meta.get("parser_used") or ""),
            "warnings": list(meta.get("warnings") or []),
            "page_count": int(meta.get("page_count") or 0),
            "sheet_count": int(meta.get("sheet_count") or 0),
            "slide_count": int(meta.get("slide_count") or 0),
            "table_count": int(meta.get("table_count") or 0),
            "checksum": checksum,
            "idempotent": False,
            "duplicate_of_doc_id": "",
        },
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
    preserved as single tokens (joined with _) for better BM25 matching.
    """
    try:
        from underthesea import word_tokenize
        segmented = word_tokenize(text, format="list")
        return [w.replace(" ", "_") for w in segmented if w.strip()]
    except ImportError:
        return text.split()
    except Exception:
        return text.split()


def _segment_for_search(text: str) -> str:
    """Return a space-joined segmented string suitable for tsvector indexing.

    Segments Vietnamese compound words so that the tsvector index and the
    tsquery are symmetric — both use the same tokenisation. Without this,
    a query for 'hợp_đồng' never matches an index built from raw 'hợp đồng'.
    """
    tokens = _segment_vietnamese(text)
    return " ".join(tokens) if tokens else text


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
    shared_filters = [
        "c.tenant_id = %s",
        "d.tenant_id = %s",
    ]
    shared_params: list[Any] = [resolved_tenant_id, resolved_tenant_id]

    if types:
        shared_filters.append("d.doc_type = ANY(%s)")
        shared_params.append(types)
    if department:
        shared_filters.append("(d.allowed_departments = '[]'::jsonb OR d.allowed_departments ? %s)")
        shared_params.append(department)
    if projects:
        shared_filters.append("(d.project_ids = '[]'::jsonb OR d.project_ids ?| %s)")
        shared_params.append(projects)

    # R3: Reciprocal Rank Fusion (RRF, k=60) replaces linear 70/30 weighted scoring.
    # RRF is rank-based (not score-based) so it's robust to scale differences between
    # cosine similarity [0,1] and ts_rank_cd (unbounded). Formula: 1/(k+rank).
    # Two subqueries rank each leg independently, then RRF scores are summed.
    # k=60 is the standard value from the original RRF paper (Cormack et al. 2009).
    _RRF_K = 60
    if tsquery_or:
        vector_filters = [
            "(1 - (c.embedding <=> %s::vector)) >= %s",
            *shared_filters,
        ]
        lexical_filters = [
            *shared_filters,
            "c.content_tsv @@ to_tsquery('simple', %s)",
        ]
        vector_where_clause = " AND ".join(vector_filters)
        lexical_where_clause = " AND ".join(lexical_filters)
        sql = f"""
            WITH vector_ranked AS (
                SELECT
                    c.chunk_id,
                    ROW_NUMBER() OVER (ORDER BY (c.embedding <=> %s::vector) ASC) AS rank_v,
                    (1 - (c.embedding <=> %s::vector)) AS vector_score
                FROM document_chunks c
                JOIN documents d ON d.doc_id = c.doc_id
                WHERE {vector_where_clause}
            ),
            bm25_ranked AS (
                SELECT
                    c.chunk_id,
                    ROW_NUMBER() OVER (ORDER BY ts_rank_cd(c.content_tsv, to_tsquery('simple', %s), 1) DESC) AS rank_b,
                    ts_rank_cd(c.content_tsv, to_tsquery('simple', %s), 1) AS text_score
                FROM document_chunks c
                JOIN documents d ON d.doc_id = c.doc_id
                WHERE {lexical_where_clause}
            ),
            rrf AS (
                SELECT
                    COALESCE(vr.chunk_id, br.chunk_id) AS chunk_id,
                    COALESCE(vr.vector_score, 0.0) AS vector_score,
                    COALESCE(br.text_score, 0.0) AS text_score,
                    (1.0 / ({_RRF_K} + COALESCE(vr.rank_v, 9999)))
                    + (1.0 / ({_RRF_K} + COALESCE(br.rank_b, 9999))) AS hybrid_score
                FROM vector_ranked vr
                FULL OUTER JOIN bm25_ranked br ON br.chunk_id = vr.chunk_id
            )
            SELECT
                d.doc_id, d.title, d.doc_type, d.source_path, d.doc_date,
                c.chunk_id, c.chunk_index, c.content, c.page, c.section,
                rrf.vector_score, rrf.text_score, rrf.hybrid_score
            FROM rrf
            JOIN document_chunks c ON c.chunk_id = rrf.chunk_id
            JOIN documents d ON d.doc_id = c.doc_id
            ORDER BY rrf.hybrid_score DESC
            LIMIT %s
        """
        params: list[Any] = [
            query_vector,
            query_vector,
            query_vector,
            min_score,
            *shared_params,
            tsquery_or,
            tsquery_or,
            *shared_params,
            tsquery_or,
            limit,
        ]
    else:
        # Pure vector search when query has no meaningful BM25 tokens
        vector_where_clause = " AND ".join(
            [
                "(1 - (c.embedding <=> %s::vector)) >= %s",
                *shared_filters,
            ]
        )
        sql = f"""
            SELECT
                d.doc_id, d.title, d.doc_type, d.source_path, d.doc_date,
                c.chunk_id, c.chunk_index, c.content, c.page, c.section,
                (1 - (c.embedding <=> %s::vector)) AS vector_score,
                0.0::float AS text_score,
                (1 - (c.embedding <=> %s::vector)) AS hybrid_score
            FROM document_chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE {vector_where_clause}
            ORDER BY hybrid_score DESC
            LIMIT %s
        """
        params = [query_vector, query_vector, query_vector, min_score, *shared_params, limit]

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
                "source_kind": "document",
                "source_path": row["source_path"],
                "doc_date": str(row["doc_date"]) if row.get("doc_date") else None,
                "page": page,
                "section": row.get("section") or "",
                "content": row["content"],
                "vector_score": round(float(row.get("vector_score") or 0.0), 4),
                "text_score": round(float(row.get("text_score") or 0.0), 4),
                "fusion_score": round(float(row.get("hybrid_score") or 0.0), 4),
                "score": round(float(row.get("hybrid_score") or 0.0), 4),
                "citation": citation,
            }
        )
    return results
