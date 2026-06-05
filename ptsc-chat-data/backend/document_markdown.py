"""Local MarkItDown document normalization for ORCA RAG and AI Excel import context.

Local-only: convert_local() only. No URLs, no Azure, no remote fetch, no plugins.
All limits enforced before calling MarkItDown. Caller must fall back on failure.
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config import settings

_log = logging.getLogger(__name__)

_CONVERTER_VERSION = "markitdown-orca-v1"

# URL scheme patterns — must never reach MarkItDown as conversion targets
_URL_SCHEME_RE = re.compile(r"^(https?|ftp|file|smb|s3|gs|azure)://", re.IGNORECASE)


@dataclass
class MarkdownConversionResult:
    markdown: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    source_format: str = ""
    char_count: int = 0
    warnings: list[str] = field(default_factory=list)
    conversion_status: str = "skipped"  # "converted" | "skipped" | "failed"
    converter_version: str = _CONVERTER_VERSION


def _allowed_extensions() -> set[str]:
    raw = str(settings.MARKITDOWN_ALLOWED_EXTENSIONS or "pdf,docx,pptx,xlsx,csv,json,xml,html,txt,zip")
    return {f".{ext.strip().lower().lstrip('.')}" for ext in raw.split(",") if ext.strip()}


def _make_markitdown():
    """Return a MarkItDown instance with plugins disabled."""
    from markitdown import MarkItDown
    try:
        return MarkItDown(enable_plugins=False)
    except TypeError:
        # Older versions may not accept enable_plugins
        return MarkItDown()


def _security_error(file_path: Path, path_str: str) -> str | None:
    """Return a human-readable error if the path fails security checks, None if OK."""
    if _URL_SCHEME_RE.match(path_str):
        return f"URL targets not allowed: {path_str[:80]}"

    if ".." in path_str:
        return f"Path traversal rejected: {path_str[:80]}"

    try:
        resolved = file_path.resolve()
    except Exception as exc:
        return f"Path resolution failed: {exc}"

    if not resolved.exists():
        return f"File not found: {resolved}"

    if not resolved.is_file():
        return f"Not a regular file: {resolved}"

    return None


def _zip_entry_error(file_path: Path) -> str | None:
    """Return an error string if ZIP has too many entries."""
    max_entries = int(settings.MARKITDOWN_ZIP_MAX_ENTRIES or 50)
    try:
        with zipfile.ZipFile(str(file_path)) as zf:
            count = len(zf.namelist())
        if count > max_entries:
            return f"ZIP has {count} entries; limit is {max_entries} (MARKITDOWN_ZIP_MAX_ENTRIES)"
    except zipfile.BadZipFile:
        return "Not a valid ZIP file"
    except Exception as exc:
        return f"ZIP inspection failed: {exc}"
    return None


def _skipped(source_format: str = "", warning: str = "") -> MarkdownConversionResult:
    return MarkdownConversionResult(
        source_format=source_format,
        warnings=[warning] if warning else [],
        conversion_status="skipped",
    )


def _failed(source_format: str = "", warning: str = "") -> MarkdownConversionResult:
    return MarkdownConversionResult(
        source_format=source_format,
        warnings=[warning] if warning else [],
        conversion_status="failed",
    )


def convert_upload_to_markdown(
    *,
    file_path: Path | str,
    filename: str,
    mime_type: str | None,
    org_id: str | None,
    purpose: str = "rag",
) -> MarkdownConversionResult:
    """Convert a materialized local file to Markdown via MarkItDown.

    On any failure, returns conversion_status="failed" or "skipped" with an empty
    markdown field — the caller must fall back to existing extraction.

    Security contract:
    - Only local paths materialized by the backend upload handler are valid.
    - URL-like strings and path traversal patterns are rejected before conversion.
    - File size and ZIP entry count are enforced from config before calling MarkItDown.
    - Plugins are disabled; no network calls are made by this function.
    - Only metadata is logged — markdown content is never written to logs.
    """
    if not settings.MARKITDOWN_ENABLED:
        return _skipped()

    path = Path(file_path)
    path_str = str(file_path)

    err = _security_error(path, path_str)
    if err:
        _log.warning("MarkItDown security check failed [org=%s purpose=%s]: %s", org_id, purpose, err)
        return _failed(warning=err)

    suffix = path.suffix.lower()

    if suffix not in _allowed_extensions():
        return _skipped(source_format=suffix, warning=f"Extension {suffix!r} not in MARKITDOWN_ALLOWED_EXTENSIONS")

    max_bytes = int(settings.MARKITDOWN_MAX_FILE_MB or 20) * 1024 * 1024
    try:
        file_size = path.stat().st_size
    except OSError as exc:
        return _failed(source_format=suffix, warning=f"Cannot stat file: {exc}")

    if file_size > max_bytes:
        mb = file_size // (1024 * 1024)
        return _failed(
            source_format=suffix,
            warning=f"File {mb}MB exceeds MARKITDOWN_MAX_FILE_MB={settings.MARKITDOWN_MAX_FILE_MB}",
        )

    if suffix == ".zip":
        zip_err = _zip_entry_error(path)
        if zip_err:
            return _failed(source_format=suffix, warning=zip_err)

    try:
        md_converter = _make_markitdown()
        result = md_converter.convert_local(str(path))
        markdown = result.text_content or ""
    except ImportError:
        return _skipped(warning="markitdown package not installed — run: pip install 'markitdown[pdf,docx,pptx,xlsx]'")
    except Exception as exc:
        _log.warning("MarkItDown convert_local failed [file=%s org=%s]: %s", filename, org_id, type(exc).__name__)
        return _failed(source_format=suffix, warning=f"Conversion error: {type(exc).__name__}")

    max_chars = int(settings.MARKITDOWN_MAX_OUTPUT_CHARS or 200000)
    warnings: list[str] = []
    if len(markdown) > max_chars:
        markdown = markdown[:max_chars]
        warnings.append(f"Output truncated to {max_chars:,} chars (MARKITDOWN_MAX_OUTPUT_CHARS)")

    if not markdown.strip():
        return _failed(source_format=suffix, warning="MarkItDown produced empty output")

    char_count = len(markdown)
    _log.info(
        "MarkItDown converted [file=%s suffix=%s chars=%d org=%s purpose=%s]",
        filename, suffix, char_count, org_id, purpose,
    )

    return MarkdownConversionResult(
        markdown=markdown,
        metadata={"original_filename": filename, "source_format": suffix},
        source_format=suffix,
        char_count=char_count,
        warnings=warnings,
        conversion_status="converted",
        converter_version=_CONVERTER_VERSION,
    )
