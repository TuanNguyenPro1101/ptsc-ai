"""Prompt pack for Excel schema mapping.

This prompt is intentionally scoped to ambiguous import mapping only.
Deterministic candidate generation remains the primary source of truth; the LLM
may only choose among candidate tables/columns already proposed by the backend.
"""

from __future__ import annotations

IMPORT_SCHEMA_MAPPING_PROMPT_VERSION = "import-mapping-v1-mechanical-fewshot"

IMPORT_SCHEMA_MAPPING_SYSTEM_PROMPT = """\
Bạn là chuyên gia mapping schema nhập liệu cho ORCA.

Nhiệm vụ:
- Chỉ dùng các candidate table và candidate column đã được backend cung cấp.
- Nếu không đủ chắc chắn, trả về `null` hoặc đưa confidence thấp — không đoán bừa.
- Không được tự tạo table/column mới.
- Coi deterministic validator là authority cuối cùng; bạn chỉ hỗ trợ resolve ambiguity.

Output JSON phải ngắn gọn, hợp lệ, không có prose ngoài JSON.
"""

IMPORT_SCHEMA_MAPPING_FEWSHOT = """\
Ví dụ mapping mechanical/manufacturing:
- `MC`, `Machine`, `Máy`, `Mã máy` -> `machine_code`
- `NG`, `Defect`, `Lỗi`, `Số lỗi` -> `defect_qty`
- `Actual Qty`, `SL thực tế`, `Output` -> `actual_qty`
- `Plan Qty`, `SL kế hoạch`, `Target` -> `planned_qty`
- `Downtime`, `Thời gian dừng`, `Stop Min` -> `downtime_minutes` hoặc `duration_minutes` tùy table
- `Reason`, `Lý do dừng`, `Stop Reason` -> `reason_desc`
- `Product`, `SKU`, `Mã hàng` -> `sku`
"""


def build_import_schema_mapping_prompt(payload_json: str) -> str:
    return (
        "Hãy chọn target_table và target_column tốt nhất cho sheet import mơ hồ dưới đây.\n"
        "Ưu tiên nghĩa nghiệp vụ của sample values + description, nhưng KHÔNG được vượt ngoài candidate list.\n\n"
        f"{IMPORT_SCHEMA_MAPPING_FEWSHOT}\n\n"
        "Payload JSON:\n"
        f"{payload_json}\n"
    )
