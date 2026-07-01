"""Moat #2 commit 4 — capture defined terms from ingested legal docs as proposed glossary.

Flag-gated OFF in prod; the helper is unit-tested directly. Only contract/policy/regulation
doc types; conservative quoted-term + definition-verb extractor; PII-lite; deduped; capped.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from org_memory_store import _extract_defined_terms, list_entries, suggest_glossary_from_document


@pytest.fixture
def tmp_db(tmp_path):
    db_path = str(tmp_path / "test_rag_capture.db")
    with patch("org_memory_store.settings") as mock_settings:
        mock_settings.DB_PATH = db_path
        mock_settings.DATA_CONNECTOR = "sqlite"
        mock_settings.DATABASE_URL = ""
        yield db_path, mock_settings


def test_extract_defined_terms_quoted_plus_verb():
    text = 'Trong hợp đồng này, "Bên Bán" là công ty A. "Sản phẩm" được hiểu là hàng hóa giao kèm.'
    terms = _extract_defined_terms(text)
    assert "Bên Bán" in terms
    assert "Sản phẩm" in terms


def test_extract_skips_pii_and_unquoted():
    assert _extract_defined_terms('"user@example.com" là email liên hệ.') == []   # @ → PII skip
    assert _extract_defined_terms('"987654321" là mã số.') == []                    # long digit run
    assert _extract_defined_terms("Bên Bán là công ty A") == []                     # no quotes → no match


def test_capture_for_contract_creates_proposed_glossary(tmp_db):
    _db, mock_settings = tmp_db
    texts = ['"Bên Mua" là tổ chức nhận hàng.', '"Giá trị hợp đồng" nghĩa là tổng tiền thanh toán.']
    with patch("org_memory_store.settings", mock_settings):
        created = suggest_glossary_from_document(texts=texts, doc_type="contract", tenant_id="tenant_a")
        entries = list_entries(category="glossary", tenant_id="tenant_a")
    assert created == 2
    keys = {e["key"] for e in entries}
    assert "Bên Mua" in keys and "Giá trị hợp đồng" in keys
    assert all(e["status"] == "proposed" and e["source"] == "rag_ingest" for e in entries)


def test_non_legal_doc_type_is_noop(tmp_db):
    _db, mock_settings = tmp_db
    with patch("org_memory_store.settings", mock_settings):
        assert suggest_glossary_from_document(texts=['"X" là Y.'], doc_type="document", tenant_id="tenant_a") == 0
        assert suggest_glossary_from_document(texts=['"X" là Y.'], doc_type="official_letter", tenant_id="tenant_a") == 0


def test_dedupe_and_cap(tmp_db):
    _db, mock_settings = tmp_db
    texts = ['"Alpha" là 1. "Beta" là 2. "Gamma" là 3.', '"Alpha" là nói lại.']  # Alpha repeats
    with patch("org_memory_store.settings", mock_settings):
        created = suggest_glossary_from_document(texts=texts, doc_type="policy", tenant_id="tenant_a", max_terms=2)
    assert created == 2  # capped at 2, Alpha not double-counted
