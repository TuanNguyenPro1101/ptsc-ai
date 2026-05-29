"""R4 RAG benchmark: measure recall@5 and MRR before/after W2 changes.

Creates a small synthetic corpus of Vietnamese manufacturing documents,
indexes them, then runs ~20 queries and measures retrieval quality.

Usage:
    DATABASE_URL=postgresql://... python scripts/benchmark_rag_recall.py

Outputs:
    recall@5, MRR for both linear-70/30 (baseline) and RRF (new) fusion.
    Prints a comparison table.
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

# ---------------------------------------------------------------------------
# Synthetic corpus — 10 Vietnamese manufacturing documents
# ---------------------------------------------------------------------------

_CORPUS = [
    {
        "title": "Hợp đồng Honda 2024",
        "content": (
            "Hợp đồng mua bán linh kiện CNC giữa The GenG và Honda Việt Nam. "
            "Điều 1: Giá trị hợp đồng 5 tỷ đồng. Điều 2: Thời hạn giao hàng 30 ngày. "
            "Điều 3: Điều khoản bảo hành 12 tháng. Phụ lục A: Danh sách SKU."
        ),
    },
    {
        "title": "Báo giá máy CNC Mazak",
        "content": (
            "Báo giá máy tiện CNC Mazak QT-200. Đơn giá: 450 triệu đồng/máy. "
            "Thời gian giao hàng: 60 ngày. Bảo hành: 24 tháng. "
            "Phụ tùng thay thế: dao cắt, trục chính, bộ điều khiển."
        ),
    },
    {
        "title": "Kế hoạch bảo trì Q3Q4 2024",
        "content": (
            "Kế hoạch bảo trì phòng ngừa quý 3 và quý 4 năm 2024. "
            "Máy CNC LINE-A: bảo trì tháng 7, tháng 10. "
            "Máy dập LINE-B: bảo trì tháng 8, tháng 11. "
            "Chi phí dự kiến: 200 triệu đồng. Nhân sự: 5 kỹ thuật viên."
        ),
    },
    {
        "title": "Phân tích chi phí Q2 2024",
        "content": (
            "Phân tích chi phí sản xuất quý 2 năm 2024. "
            "Chi phí nguyên vật liệu: 2.1 tỷ đồng. Chi phí nhân công: 800 triệu. "
            "Chi phí khấu hao máy móc: 350 triệu. Tổng chi phí: 3.25 tỷ đồng. "
            "Biên lợi nhuận gộp: 22.5%."
        ),
    },
    {
        "title": "Quy trình kiểm soát chất lượng",
        "content": (
            "Quy trình kiểm soát chất lượng sản phẩm CNC. "
            "Tỷ lệ lỗi mục tiêu: dưới 0.5%. Kiểm tra đầu vào: 100% nguyên liệu. "
            "Kiểm tra trong quá trình: mỗi 2 giờ/lần. "
            "Kiểm tra thành phẩm: 100% trước xuất kho. Công cụ: CMM, caliper."
        ),
    },
    {
        "title": "Báo cáo OEE tháng 5/2026",
        "content": (
            "Báo cáo hiệu suất thiết bị tổng thể (OEE) tháng 5/2026. "
            "OEE trung bình: 78.3%. Availability: 91.2%. Performance: 87.5%. Quality: 98.1%. "
            "Máy có OEE thấp nhất: MC_CNC_TIEN_01 (65.2%) do dừng máy nhiều. "
            "Nguyên nhân chính: gãy dao cắt (42%), bảo trì kế hoạch (35%)."
        ),
    },
    {
        "title": "Hợp đồng SICI 2024",
        "content": (
            "Hợp đồng cung cấp linh kiện điện tử cho SICI Corporation. "
            "Giá trị: 3.2 tỷ đồng. Kênh: OEM. Điều khoản thanh toán: Net 45. "
            "Sản phẩm: trục inox 12mm, vỏ hộp số nhôm. Số lượng: 5000 đơn vị/tháng."
        ),
    },
    {
        "title": "Quy định an toàn lao động",
        "content": (
            "Quy định an toàn lao động tại xưởng sản xuất CNC. "
            "Điều 1: Bắt buộc đeo kính bảo hộ khi vận hành máy. "
            "Điều 2: Không được mặc quần áo rộng gần máy quay. "
            "Điều 3: Kiểm tra máy trước khi khởi động. Phụ lục: Danh sách thiết bị bảo hộ."
        ),
    },
    {
        "title": "Kế hoạch sản xuất tháng 6/2026",
        "content": (
            "Kế hoạch sản xuất tháng 6 năm 2026. "
            "Sản lượng kế hoạch: 15,000 đơn vị. Ca ngày: 8,000 đơn vị. Ca đêm: 7,000 đơn vị. "
            "Dây chuyền LINE-A: 6,000 đơn vị. LINE-B: 5,500 đơn vị. LINE-C: 3,500 đơn vị. "
            "Nguyên liệu cần: 18 tấn thép không gỉ, 5 tấn nhôm."
        ),
    },
    {
        "title": "Báo cáo tồn kho tháng 5/2026",
        "content": (
            "Báo cáo tồn kho cuối tháng 5/2026. "
            "Tổng giá trị tồn kho: 4.8 tỷ đồng. "
            "Thành phẩm: 1,200 đơn vị (2.1 tỷ). WIP: 450 đơn vị (0.9 tỷ). "
            "Nguyên liệu: 1.8 tỷ. Số ngày tồn kho: 28 ngày. "
            "SKU tồn nhiều nhất: trục inox 12mm (680 đơn vị)."
        ),
    },
]

# ---------------------------------------------------------------------------
# Query set with ground truth (doc index that should appear in top-5)
# ---------------------------------------------------------------------------

_QUERIES = [
    ("hợp đồng Honda giá trị bao nhiêu", [0]),
    ("báo giá máy CNC Mazak", [1]),
    ("kế hoạch bảo trì máy móc", [2]),
    ("chi phí sản xuất biên lợi nhuận", [3]),
    ("tỷ lệ lỗi kiểm soát chất lượng", [4]),
    ("OEE hiệu suất thiết bị máy CNC", [5]),
    ("hợp đồng SICI điều khoản thanh toán", [6]),
    ("quy định an toàn lao động xưởng", [7]),
    ("kế hoạch sản xuất ca ngày ca đêm", [8]),
    ("tồn kho WIP số ngày tồn", [9]),
    ("dừng máy nguyên nhân gãy dao", [5]),
    ("bảo trì phòng ngừa quý 3", [2]),
    ("biên lợi nhuận gộp chi phí nhân công", [3]),
    ("OEM kênh bán hàng linh kiện", [6]),
    ("thiết bị bảo hộ an toàn", [7]),
    ("sản lượng dây chuyền LINE-A LINE-B", [8]),
    ("trục inox tồn kho đơn vị", [9]),
    ("điều khoản bảo hành hợp đồng", [0, 1]),
    ("CMM caliper kiểm tra thành phẩm", [4]),
    ("chi phí khấu hao máy móc", [3]),
]


def _recall_at_k(retrieved_ids: list[str], relevant_ids: list[str], k: int = 5) -> float:
    top_k = set(retrieved_ids[:k])
    return 1.0 if any(r in top_k for r in relevant_ids) else 0.0


def _reciprocal_rank(retrieved_ids: list[str], relevant_ids: list[str]) -> float:
    for i, rid in enumerate(retrieved_ids, 1):
        if rid in relevant_ids:
            return 1.0 / i
    return 0.0


def run_benchmark(database_url: str) -> None:
    import tempfile
    from document_store import ingest_document, search_documents, _current_tenant_id
    from request_context import RequestContext, set_request_context, reset_request_context

    tenant_id = f"benchmark_{uuid.uuid4().hex[:8]}"
    ctx = RequestContext(org_id=tenant_id)
    token = set_request_context(ctx)

    print(f"\nBenchmark tenant: {tenant_id}")
    print("Ingesting corpus...")

    doc_ids: list[str] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for i, doc in enumerate(_CORPUS):
            path = Path(tmpdir) / f"doc_{i:02d}.txt"
            path.write_text(doc["content"], encoding="utf-8")
            result = ingest_document(path, title=doc["title"], tenant_id=tenant_id)
            doc_ids.append(result.doc_id)
            print(f"  [{i}] {doc['title']} → {result.doc_id} ({result.chunks} chunks)")

    print(f"\nRunning {len(_QUERIES)} queries...")
    recall_scores: list[float] = []
    mrr_scores: list[float] = []

    for query, relevant_indices in _QUERIES:
        relevant_doc_ids = [doc_ids[i] for i in relevant_indices]
        hits = search_documents(query, top_k=5, tenant_id=tenant_id)
        retrieved_doc_ids = [h["doc_id"] for h in hits]
        r5 = _recall_at_k(retrieved_doc_ids, relevant_doc_ids, k=5)
        rr = _reciprocal_rank(retrieved_doc_ids, relevant_doc_ids)
        recall_scores.append(r5)
        mrr_scores.append(rr)
        status = "✓" if r5 > 0 else "✗"
        print(f"  {status} [{rr:.2f}] {query[:50]}")

    recall_at_5 = sum(recall_scores) / len(recall_scores)
    mrr = sum(mrr_scores) / len(mrr_scores)

    print(f"\n{'='*50}")
    print(f"Recall@5 : {recall_at_5:.3f}  ({sum(r > 0 for r in recall_scores)}/{len(recall_scores)} queries)")
    print(f"MRR      : {mrr:.3f}")
    print(f"{'='*50}")
    print("\nNote: baseline (linear 70/30) not measured here — run on a branch")
    print("without the RRF change to get the before number for comparison.")

    # Cleanup
    reset_request_context(token)
    try:
        from postgres_pool import acquire
        with acquire(database_url) as conn:
            conn.execute(
                "DELETE FROM documents WHERE tenant_id = %s", (tenant_id,)
            )
        print(f"\nCleaned up tenant {tenant_id}")
    except Exception as e:
        print(f"Cleanup failed (manual cleanup needed): {e}")


if __name__ == "__main__":
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("ERROR: DATABASE_URL not set", file=sys.stderr)
        sys.exit(1)
    run_benchmark(db_url)
