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
