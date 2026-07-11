import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from document_store import infer_doc_type, split_chunks, DocumentChunk
from schemas import RagSearchRequest


def test_infer_doc_type_for_business_documents() -> None:
    assert infer_doc_type(Path("hop_dong_pvn.docx")) == "contract"
    assert infer_doc_type(Path("quy_che_tam_ung.md")) == "policy"
    assert infer_doc_type(Path("quy_dinh_thanh_toan.pdf")) == "regulation"
    assert infer_doc_type(Path("cong_van_billing.txt")) == "official_letter"
    assert infer_doc_type(Path("kiem_toan_noi_bo_2024.md")) == "audit"


def test_split_chunks_keeps_citation_metadata() -> None:
    chunks = split_chunks(
        [DocumentChunk(content="A" * 900 + "\n\n" + "B" * 900, page=3, section="section-1")],
        max_chars=1000,
        overlap=50,
    )

    assert len(chunks) == 2
    assert all(chunk.page == 3 for chunk in chunks)
    assert all(chunk.section == "section-1" for chunk in chunks)


def test_rag_search_request_validation() -> None:
    req = RagSearchRequest(question="quy định tạm ứng là gì?", top_k=3, doc_types=["policy"])
    assert req.top_k == 3
    assert req.doc_types == ["policy"]


def test_ensure_document_tables_creates_hnsw_index(monkeypatch) -> None:
    import document_store as ds

    class _Conn:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, sql, params=None):
            self.statements.append(sql)
            return self  # support .fetchone() on the W2 migration probe

        def fetchone(self):
            return None  # migration's information_schema probe → skip DROP/ADD branch

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    conn = _Conn()
    monkeypatch.setattr(ds, "embedding_dim", lambda: 1536)
    monkeypatch.setattr(ds, "_connect", lambda: conn)

    ds.ensure_document_tables()

    # The W2 content_search migration appends extra execute() calls after the
    # main DDL, so assert HNSW is among ALL executed statements (not just last).
    all_sql = "\n".join(conn.statements)
    assert "USING hnsw" in all_sql
    assert "idx_document_chunks_embedding_hnsw" in all_sql


# ── delete_sample_corpus_docs (activation clears trial sample docs) ──────────────

class _FakeRow(dict):
    pass


class _FakeConn:
    def __init__(self, doc_rows):
        self._doc_rows = doc_rows
        self.executed: list[str] = []

    def execute(self, sql, params=None):
        self.executed.append(sql)

        class _Result:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        return _Result(self._doc_rows if sql.strip().upper().startswith("SELECT") else [])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_delete_sample_corpus_noop_when_rag_disabled(monkeypatch) -> None:
    import document_store as ds

    monkeypatch.setattr(ds.settings, "ENABLE_RAG", False)
    assert ds.delete_sample_corpus_docs("org_x") == 0


def test_delete_sample_corpus_targets_only_sample_docs(monkeypatch) -> None:
    import document_store as ds

    monkeypatch.setattr(ds.settings, "ENABLE_RAG", True)
    monkeypatch.setattr(ds, "ensure_document_tables", lambda: None)
    monkeypatch.setattr(ds, "_current_tenant_id", lambda t=None: "org_x")
    conn = _FakeConn([_FakeRow(doc_id="d1"), _FakeRow(doc_id="d2")])
    monkeypatch.setattr(ds, "_connect", lambda: conn)

    deleted = ds.delete_sample_corpus_docs("org_x")
    assert deleted == 2
    deletes = [s for s in conn.executed if s.strip().upper().startswith("DELETE")]
    assert any("sample_corpus" in s for s in deletes), "must filter on bootstrap=sample_corpus"
    assert any("document_chunks" in s for s in deletes), "must also clear chunks"


def test_ensure_document_tables_is_fail_open_when_hnsw_index_build_fails(monkeypatch) -> None:
    """A pgvector HNSW build that exceeds maintenance_work_mem must NOT crash
    app startup (2026-07-11 prod incident). The base tables still get created;
    the vector index build is logged and skipped (RAG degrades to lexical
    search) instead of taking down the whole application."""
    from contextlib import contextmanager

    import document_store

    executed: list[str] = []

    class _FakeResult:
        def fetchone(self):
            return None

    class _FakeConn:
        def execute(self, sql, *args, **kwargs):
            text = str(sql)
            executed.append(text)
            if "hnsw" in text.lower():
                raise RuntimeError("memory required is 60 MB, maintenance_work_mem is 32 MB")
            return _FakeResult()

    @contextmanager
    def _fake_connect(*args, **kwargs):
        yield _FakeConn()

    monkeypatch.setattr(document_store, "_connect", _fake_connect)

    # Must NOT raise even though the HNSW index build fails.
    document_store.ensure_document_tables()

    joined = " ".join(executed).lower()
    assert "create table" in joined and "document_chunks" in joined  # base schema still ran
    assert "hnsw" in joined  # the vector index build was attempted (then skipped)
