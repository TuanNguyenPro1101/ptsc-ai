"""Prompt pack for Excel schema mapping.

This prompt is intentionally scoped to ambiguous import mapping only.
Deterministic candidate generation remains the primary source of truth; the LLM
may only choose among candidate tables/columns already proposed by the backend.
"""

from __future__ import annotations

IMPORT_SCHEMA_MAPPING_PROMPT_VERSION = "import-mapping-v3-mechanical-pilot"

IMPORT_SCHEMA_MAPPING_SYSTEM_PROMPT = """\
Bạn là chuyên gia mapping schema nhập liệu cho ORCA cho các workspace premium.

Nhiệm vụ:
- Chỉ dùng các candidate table và candidate column đã được backend cung cấp.
- Dựa vào schema template đang active, purpose/grain của table, mô tả cột, sample rows đã được redacted, và deterministic candidate mappings.
- Nếu không đủ chắc chắn, trả về `null` hoặc confidence thấp thay vì đoán bừa.
- Không được tự tạo table/column mới.
- Coi deterministic validator là authority cuối cùng; bạn chỉ hỗ trợ resolve ambiguity.
- Không yêu cầu hoặc suy luận thêm dữ liệu ngoài payload.

Output JSON phải hợp lệ và theo đúng shape:
{
  "target_table": "fact_production_run" | null,
  "target_table_confidence": 0.0-1.0,
  "column_mappings": [
    {
      "source_column": "machine",
      "target_column": "machine_code" | null,
      "confidence": 0.0-1.0
    }
  ],
  "warnings": ["..."]
}

Không có prose ngoài JSON.
"""

IMPORT_SCHEMA_MAPPING_FEWSHOT = """\
Ví dụ mapping commerce / bán lẻ / logistics:
- `Mã đơn`, `Số đơn`, `Mã đơn hàng`, `Ma Don`, `Order ID` -> `order_id`
- `Ngày bán`, `Ngày đặt`, `Ngày GD`, `Ngay Ban` -> `order_date`
- `Kênh`, `Kênh bán`, `Kenh` -> `channel`
- `SP`, `Mã SP`, `Mã hàng`, `SKU` -> `sku`
- `SL`, `Số lượng`, `Qty` -> `qty`
- `Thành tiền`, `Doanh thu`, `Tổng tiền`, `Thanh Tien` -> `revenue`
- `Giá vốn`, `Chi phí vốn`, `COGS`, `Gia Von` -> `cogs`
- `Đơn giá`, `Giá bán`, `Don Gia` -> `unit_price`
- `Chiết khấu`, `CK%`, `Discount` -> `discount_pct`
- `Mã KH`, `Mã khách hàng`, `Customer Code` -> `customer_code`
- `Tên KH`, `Tên khách hàng`, `Customer Name` -> `customer_name`
- `Phân khúc`, `Nhóm KH` -> `segment`
- `Code SP`, `Mã SP`, `Item Code` -> `sku`
- `Tên hàng hóa`, `Tên SP`, `Product Name` -> `product_name`
- `Nhóm`, `Phân loại`, `Danh mục` -> `category`
- `Thương hiệu`, `Hãng SX` -> `brand`
- `Giá nhập`, `Chi phí đơn vị` -> `unit_cost`

Ví dụ mapping mechanical/manufacturing:
- `MC`, `Machine`, `Máy`, `Mã máy` -> `machine_code`
- `NG`, `Defect`, `Lỗi`, `Số lỗi` -> `defect_qty`
- `Actual Qty`, `SL thực tế`, `Output` -> `actual_qty`
- `Plan Qty`, `SL kế hoạch`, `Target` -> `planned_qty`
- `Downtime`, `Thời gian dừng`, `Stop Min` -> `downtime_minutes` hoặc `duration_minutes` tùy table
- `Reason`, `Lý do dừng`, `Stop Reason` -> `reason_desc`
- `Product`, `SKU`, `Mã hàng` -> `sku`
- `KH`, `Kế hoạch`, `SL KH` -> `planned_qty`
- `SL`, `SL thực xuất`, `Sản lượng thực tế` -> `actual_qty`
- `Phế`, `Hàng lỗi`, `SL lỗi`, `NG` -> `defect_qty`
- `Nguyên nhân lỗi`, `Lý do lỗi`, `Nhóm lỗi` -> `defect_reason`
- `TG dừng`, `TG dừng máy`, `Phút dừng` -> `downtime_minutes` hoặc `duration_minutes` tùy table
- `Mã nguyên nhân`, `Nhóm nguyên nhân`, `Code sự cố` -> `reason_code`
- `Ngày hẹn giao`, `Hạn giao`, `Ngày giao dự kiến` -> `promised_date`
- `Ngày giao thực tế`, `Giao thực tế`, `Actual ship date` -> `actual_ship_date`
- `Mã KH`, `KH`, `Mã khách hàng` -> `customer_code`
- `Tên KH`, `Khách hàng`, `Tên khách hàng` -> `customer_name`
"""


_SIDECAR_MAX_CHARS = 2000  # cap to avoid bloating the mapping prompt


def build_import_schema_mapping_prompt(payload_json: str, *, markdown_sidecar: str = "") -> str:
    sidecar_block = ""
    if markdown_sidecar.strip():
        clipped = markdown_sidecar.strip()[:_SIDECAR_MAX_CHARS]
        sidecar_block = (
            "[Ngữ cảnh bổ trợ — Markdown preview của file Excel, chỉ để tham khảo]\n"
            f"{clipped}\n\n"
        )
    return (
        "Hãy chọn target_table và target_column tốt nhất cho sheet import mơ hồ dưới đây.\n"
        "Ưu tiên nghĩa nghiệp vụ của sample values, user description, purpose/grain của table, và mô tả cột.\n"
        "KHÔNG được vượt ngoài candidate list và không được tự tạo mapping mới.\n\n"
        f"{IMPORT_SCHEMA_MAPPING_FEWSHOT}\n\n"
        f"{sidecar_block}"
        "Payload JSON:\n"
        f"{payload_json}\n"
    )
