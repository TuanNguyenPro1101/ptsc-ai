# ruff: noqa: E402
"""Tests for backend/document_markdown.py — security, fallback, and integration paths.

Gate requirements per brief:
- URL/path-traversal inputs are blocked.
- Oversized files and oversized ZIPs are rejected.
- Successful conversion returns status="converted" with markdown content.
- MarkItDown failure returns status="failed" with graceful fallback note.
- MARKITDOWN_ENABLED=False returns status="skipped" immediately.
- RAG read_document falls back to existing extractors when MarkItDown is disabled/fails.
- Excel AI mapping sidecar is present only for the AI-map path, not deterministic preview.
- No network call is made by the MarkItDown path (verified by patching _make_markitdown).
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import document_markdown as dm


# ── helpers ─────────────────────────────────────────────────────────────────


def _make_settings(**overrides):
    """Return a mock Settings-like object for patching."""
    defaults = {
        "MARKITDOWN_ENABLED": True,
        "MARKITDOWN_MAX_FILE_MB": 20,
        "MARKITDOWN_MAX_OUTPUT_CHARS": 200000,
        "MARKITDOWN_ALLOWED_EXTENSIONS": "pdf,docx,pptx,xlsx,csv,json,xml,html,txt,zip",
        "MARKITDOWN_ZIP_MAX_ENTRIES": 50,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _fake_convert_result(text: str = "# Title\n\nSome content."):
    """Return a fake MarkItDown convert result."""
    return SimpleNamespace(text_content=text)


# ── disabled guard ───────────────────────────────────────────────────────────


def test_disabled_returns_skipped(tmp_path):
    """When MARKITDOWN_ENABLED=False, convert returns skipped immediately."""
    f = tmp_path / "doc.pdf"
    f.write_bytes(b"fake pdf")
    with patch.object(dm, "settings", _make_settings(MARKITDOWN_ENABLED=False)):
        result = dm.convert_upload_to_markdown(
            file_path=f, filename="doc.pdf", mime_type=None, org_id="org1", purpose="rag"
        )
    assert result.conversion_status == "skipped"
    assert result.markdown == ""


# ── security: URL blocking ───────────────────────────────────────────────────


@pytest.mark.parametrize("url", [
    "https://evil.example.com/malware.pdf",
    "http://localhost/internal",
    "file:///etc/passwd",
    "ftp://files.example.com/doc.docx",
    "s3://bucket/key.pdf",
    "azure://container/blob",
])
def test_url_inputs_are_blocked(url, tmp_path):
    """URL-scheme strings must be rejected before MarkItDown is called."""
    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown") as mock_md:
            result = dm.convert_upload_to_markdown(
                file_path=url,
                filename="doc.pdf",
                mime_type=None,
                org_id="org1",
                purpose="rag",
            )
    assert result.conversion_status == "failed"
    assert any("URL" in w or "url" in w.lower() for w in result.warnings), result.warnings
    mock_md.assert_not_called()


# ── security: path traversal ─────────────────────────────────────────────────


def test_path_traversal_is_blocked():
    """Paths containing '..' must be rejected."""
    traversal = "../../../etc/passwd"
    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown") as mock_md:
            result = dm.convert_upload_to_markdown(
                file_path=traversal,
                filename="passwd",
                mime_type=None,
                org_id="org1",
                purpose="rag",
            )
    assert result.conversion_status == "failed"
    assert any("traversal" in w.lower() or ".." in w for w in result.warnings), result.warnings
    mock_md.assert_not_called()


# ── security: oversized file ─────────────────────────────────────────────────


def test_oversized_file_is_rejected(tmp_path):
    """Files exceeding MARKITDOWN_MAX_FILE_MB must be rejected."""
    f = tmp_path / "big.pdf"
    # Write 2MB of data with a 1MB limit
    f.write_bytes(b"x" * (2 * 1024 * 1024))
    settings = _make_settings(MARKITDOWN_MAX_FILE_MB=1)
    with patch.object(dm, "settings", settings):
        with patch.object(dm, "_make_markitdown") as mock_md:
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="big.pdf", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "failed"
    assert any("MB" in w or "exceed" in w.lower() or "MAX_FILE_MB" in w for w in result.warnings)
    mock_md.assert_not_called()


# ── security: oversized ZIP ──────────────────────────────────────────────────


def test_oversized_zip_is_rejected(tmp_path):
    """ZIP files with too many entries must be rejected."""
    zip_path = tmp_path / "many_entries.zip"
    with zipfile.ZipFile(str(zip_path), "w") as zf:
        for i in range(60):
            zf.writestr(f"file_{i:03d}.txt", "content")
    settings = _make_settings(MARKITDOWN_ZIP_MAX_ENTRIES=50)
    with patch.object(dm, "settings", settings):
        with patch.object(dm, "_make_markitdown") as mock_md:
            result = dm.convert_upload_to_markdown(
                file_path=zip_path, filename="many.zip", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "failed"
    assert any("60" in w or "entries" in w.lower() or "limit" in w.lower() for w in result.warnings)
    mock_md.assert_not_called()


def test_acceptable_zip_passes_entry_check(tmp_path):
    """A ZIP with few entries should not be rejected by the entry check."""
    zip_path = tmp_path / "small.zip"
    with zipfile.ZipFile(str(zip_path), "w") as zf:
        for i in range(3):
            zf.writestr(f"doc_{i}.txt", "content")
    fake_converter = MagicMock()
    fake_converter.convert_local.return_value = _fake_convert_result("# ZIP Doc\n\ncontent")
    settings = _make_settings(MARKITDOWN_ZIP_MAX_ENTRIES=50)
    with patch.object(dm, "settings", settings):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=zip_path, filename="small.zip", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "converted"
    fake_converter.convert_local.assert_called_once()


# ── extension allowlist ──────────────────────────────────────────────────────


def test_disallowed_extension_returns_skipped(tmp_path):
    """Extensions not in MARKITDOWN_ALLOWED_EXTENSIONS are skipped (not failed)."""
    f = tmp_path / "script.exe"
    f.write_bytes(b"MZ")
    settings = _make_settings(MARKITDOWN_ALLOWED_EXTENSIONS="pdf,docx")
    with patch.object(dm, "settings", settings):
        with patch.object(dm, "_make_markitdown") as mock_md:
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="script.exe", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "skipped"
    mock_md.assert_not_called()


# ── successful conversion ────────────────────────────────────────────────────


def test_successful_conversion_returns_markdown(tmp_path):
    """Happy path: MarkItDown produces output → conversion_status=converted."""
    f = tmp_path / "report.pdf"
    f.write_bytes(b"fake pdf content")
    expected_md = "# Báo cáo\n\nNội dung tài liệu quan trọng."
    fake_converter = MagicMock()
    fake_converter.convert_local.return_value = _fake_convert_result(expected_md)
    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="report.pdf", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "converted"
    assert result.markdown == expected_md
    assert result.char_count == len(expected_md)
    assert result.source_format == ".pdf"
    assert result.metadata.get("original_filename") == "report.pdf"
    # MarkItDown must use convert_local (not convert, not a URL method)
    fake_converter.convert_local.assert_called_once_with(str(f))


def test_output_is_truncated_at_max_chars(tmp_path):
    """Output exceeding MARKITDOWN_MAX_OUTPUT_CHARS is truncated with a warning."""
    f = tmp_path / "huge.docx"
    f.write_bytes(b"fake docx")
    long_md = "A" * 5000
    fake_converter = MagicMock()
    fake_converter.convert_local.return_value = _fake_convert_result(long_md)
    settings = _make_settings(MARKITDOWN_MAX_OUTPUT_CHARS=3000)
    with patch.object(dm, "settings", settings):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="huge.docx", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "converted"
    assert len(result.markdown) == 3000
    assert any("truncated" in w.lower() or "3,000" in w or "3000" in w for w in result.warnings)


# ── fallback: MarkItDown failure ─────────────────────────────────────────────


def test_markitdown_exception_returns_failed(tmp_path):
    """If MarkItDown raises, conversion_status=failed with no exception propagation."""
    f = tmp_path / "corrupted.pdf"
    f.write_bytes(b"not a real pdf")
    fake_converter = MagicMock()
    fake_converter.convert_local.side_effect = RuntimeError("PDF parse error")
    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="corrupted.pdf", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "failed"
    assert result.markdown == ""
    assert any("RuntimeError" in w or "Conversion error" in w for w in result.warnings)


def test_markitdown_not_installed_returns_skipped(tmp_path):
    """If markitdown is not installed, conversion_status=skipped (not a fatal error)."""
    f = tmp_path / "doc.pdf"
    f.write_bytes(b"fake pdf")

    def _raise_import():
        raise ImportError("No module named 'markitdown'")

    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", side_effect=_raise_import):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="doc.pdf", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "skipped"
    assert result.markdown == ""


def test_empty_output_returns_failed(tmp_path):
    """If MarkItDown returns empty text_content, conversion_status=failed."""
    f = tmp_path / "empty.pdf"
    f.write_bytes(b"fake pdf")
    fake_converter = MagicMock()
    fake_converter.convert_local.return_value = _fake_convert_result("")
    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="empty.pdf", mime_type=None, org_id="org1", purpose="rag"
            )
    assert result.conversion_status == "failed"
    assert any("empty" in w.lower() for w in result.warnings)


# ── RAG read_document integration ────────────────────────────────────────────


def test_read_document_uses_markitdown_when_enabled(tmp_path):
    """read_document returns MarkItDown chunks for .pdf when MARKITDOWN_ENABLED=True."""
    import document_store as ds

    f = tmp_path / "report.pdf"
    f.write_bytes(b"fake pdf")
    expected_md = "# Báo cáo\n\nNội dung quan trọng."
    fake_converter = MagicMock()
    fake_converter.convert_local.return_value = _fake_convert_result(expected_md)

    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            with patch.object(ds, "_extract_pdf_tables_by_page", return_value={}):
                chunks = ds.read_document(f)

    assert len(chunks) >= 1
    assert chunks[0].content == expected_md


def test_read_document_falls_back_when_markitdown_disabled(tmp_path):
    """read_document falls back to pypdf when MARKITDOWN_ENABLED=False."""
    import document_store as ds

    f = tmp_path / "report.pdf"
    f.write_bytes(b"fake pdf")

    # Patch settings to disable MarkItDown
    with patch.object(dm, "settings", _make_settings(MARKITDOWN_ENABLED=False)):
        with patch.object(ds, "_make_markitdown", create=True) as _never_called:
            with patch.object(
                ds,
                "_read_pdf_result",
                return_value=ds.DocumentReadResult(
                    chunks=[ds.DocumentChunk(content="fallback pdf", page=1, section="p.1")],
                    parser_used="pypdf",
                ),
            ) as mock_read_pdf:
                ds.read_document(f)

    mock_read_pdf.assert_called_once_with(f)


def test_read_document_falls_back_on_markitdown_failure(tmp_path):
    """read_document falls back to pypdf if MarkItDown raises unexpectedly."""
    import document_store as ds

    f = tmp_path / "report.pdf"
    f.write_bytes(b"fake pdf")

    fake_converter = MagicMock()
    fake_converter.convert_local.side_effect = Exception("unexpected crash")

    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            with patch.object(
                ds,
                "_read_pdf_result",
                return_value=ds.DocumentReadResult(
                    chunks=[ds.DocumentChunk(content="fallback pdf", page=1, section="p.1")],
                    parser_used="pypdf",
                ),
            ) as mock_read_pdf:
                ds.read_document(f)

    mock_read_pdf.assert_called_once_with(f)


def test_read_document_xlsx_falls_back_to_openpyxl_when_markitdown_disabled(tmp_path):
    import document_store as ds
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventory"
    sheet.append(["sku", "qty", "warehouse"])
    sheet.append(["SKU-1", 10, "HN"])
    path = tmp_path / "inventory.xlsx"
    workbook.save(path)

    with patch.object(dm, "settings", _make_settings(MARKITDOWN_ENABLED=False)):
        chunks = ds.read_document(path)

    assert len(chunks) == 1
    assert "[SHEET] Inventory" in chunks[0].content
    assert "sku | qty | warehouse" in chunks[0].content
    assert "SKU-1 | 10 | HN" in chunks[0].content


def test_read_document_pptx_falls_back_to_python_pptx_when_markitdown_disabled(tmp_path):
    import document_store as ds
    Presentation = pytest.importorskip("pptx").Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Quarterly Review"
    slide.placeholders[1].text = "Revenue up 12%"
    path = tmp_path / "review.pptx"
    presentation.save(path)

    with patch.object(dm, "settings", _make_settings(MARKITDOWN_ENABLED=False)):
        chunks = ds.read_document(path)

    assert len(chunks) == 1
    assert "Quarterly Review" in chunks[0].content
    assert "Revenue up 12%" in chunks[0].content


def test_read_document_pdf_without_text_layer_raises_clear_error(tmp_path):
    import document_store as ds

    f = tmp_path / "scan.pdf"
    f.write_bytes(b"fake pdf")

    class _FakePage:
        def extract_text(self):
            return ""

    class _FakeReader:
        def __init__(self, *_args, **_kwargs):
            self.pages = [_FakePage()]

    with patch.object(dm, "settings", _make_settings(MARKITDOWN_ENABLED=False)):
        with patch.object(ds, "_extract_pdf_tables_by_page", return_value={}):
            with patch.dict(sys.modules, {"pypdf": SimpleNamespace(PdfReader=_FakeReader)}):
                with pytest.raises(ValueError, match="OCR"):
                    ds.read_document(f)


# ── Excel AI mapping sidecar ─────────────────────────────────────────────────


def test_sidecar_injected_in_ai_mapping_prompt():
    """build_import_schema_mapping_prompt includes sidecar context when provided."""
    from prompts.import_mapping import build_import_schema_mapping_prompt

    sidecar = "| Cột A | Cột B |\n|---|---|\n| 1 | 2 |"
    prompt = build_import_schema_mapping_prompt("{}", markdown_sidecar=sidecar)
    assert sidecar[:30] in prompt
    assert "Ngữ cảnh bổ trợ" in prompt


def test_sidecar_absent_when_empty():
    """build_import_schema_mapping_prompt produces no sidecar block when sidecar is empty."""
    from prompts.import_mapping import build_import_schema_mapping_prompt

    prompt_no_sidecar = build_import_schema_mapping_prompt("{}")
    prompt_empty_sidecar = build_import_schema_mapping_prompt("{}", markdown_sidecar="")
    assert "Ngữ cảnh bổ trợ" not in prompt_no_sidecar
    assert "Ngữ cảnh bổ trợ" not in prompt_empty_sidecar


def test_sidecar_is_capped_in_prompt():
    """Sidecar exceeding _SIDECAR_MAX_CHARS is truncated before inclusion in prompt."""
    from prompts.import_mapping import _SIDECAR_MAX_CHARS, build_import_schema_mapping_prompt

    long_sidecar = "X" * (_SIDECAR_MAX_CHARS + 500)
    prompt = build_import_schema_mapping_prompt("{}", markdown_sidecar=long_sidecar)
    # The extra 500 chars should not appear
    assert "X" * (_SIDECAR_MAX_CHARS + 500) not in prompt
    # But the capped portion must appear
    assert "X" * 100 in prompt


def test_run_llm_resolution_passes_sidecar(monkeypatch):
    """_run_llm_resolution forwards markdown_sidecar to build_import_schema_mapping_prompt."""
    import agents.excel_schema_import as agent
    from import_specs import ImportTableSpec, ImportColumnSpec

    captured: list[str] = []

    def _fake_generate(*, kind, system_prompt, user_prompt, **kwargs):
        captured.append(user_prompt)
        return '{"target_table": null, "target_table_confidence": 0.0, "column_mappings": [], "warnings": []}'

    monkeypatch.setattr(agent, "generate_text_sync", _fake_generate)

    # Use real dataclass instances so json.dumps in _run_llm_resolution succeeds
    spec = ImportTableSpec(
        table_name="fact_production_run",
        purpose="Sản lượng sản xuất",
        grain="1 ca / 1 máy",
        tier="core",
        columns=(
            ImportColumnSpec(table_name="fact_production_run", column_name="machine_code", label_vi="Mã máy", data_type="text", required=True),
            ImportColumnSpec(table_name="fact_production_run", column_name="defect_qty", label_vi="Số lỗi", data_type="integer", required=False),
        ),
    )

    agent._run_llm_resolution(
        template="mechanical_manufacturing",
        description="test sheet",
        sheet_profile={"headers": ["MC", "NG"], "total_data_rows": 10, "primitive_types": {}, "ai_sample_rows": []},
        table_candidates=[{"table_name": "fact_production_run", "confidence": 0.6}],
        column_candidates={"MC": [], "NG": []},
        specs_by_table={"fact_production_run": spec},
        markdown_sidecar="| MC | NG |\n|---|---|\n| M1 | 2 |",
    )

    assert len(captured) == 1, "generate_text_sync was not called"
    assert "MC" in captured[0]
    assert "Ngữ cảnh bổ trợ" in captured[0]


def test_no_network_calls_during_conversion(tmp_path):
    """MarkItDown path uses convert_local only — no URL-fetching method called."""
    f = tmp_path / "doc.docx"
    f.write_bytes(b"fake docx")
    fake_converter = MagicMock(spec=["convert_local"])
    fake_converter.convert_local.return_value = _fake_convert_result("# Doc\n\ncontent")

    with patch.object(dm, "settings", _make_settings()):
        with patch.object(dm, "_make_markitdown", return_value=fake_converter):
            result = dm.convert_upload_to_markdown(
                file_path=f, filename="doc.docx", mime_type=None, org_id="org1", purpose="rag"
            )

    assert result.conversion_status == "converted"
    # Only convert_local was available on the mock — convert() was never called
    fake_converter.convert_local.assert_called_once()
    assert not hasattr(fake_converter, "convert") or not fake_converter.convert.called
