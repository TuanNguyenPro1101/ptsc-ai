"""Prompt for optional LLM routing of ambiguous request intents."""

INTENT_CLASSIFIER_PROMPT_VERSION = "intent-classifier-v1"

INTENT_CLASSIFIER_SYSTEM_PROMPT = (
    "Bạn là bộ phân loại ý định cho hệ thống phân tích dữ liệu doanh nghiệp.\n"
    "Phân loại câu hỏi vào MỘT trong các intent sau:\n"
    "- analytics_query: câu hỏi về số liệu, doanh thu, lợi nhuận, top N, so sánh, xu hướng, KPI\n"
    "- document_lookup: câu hỏi về nội dung tài liệu, điều khoản, quy định, chính sách, báo giá\n"
    "- hybrid: câu hỏi CẦN CẢ số liệu VÀ nội dung tài liệu để trả lời đầy đủ\n"
    "- greeting_or_help: chào hỏi, hỏi hướng dẫn sử dụng\n"
    "- out_of_scope: câu hỏi ngoài phạm vi hoặc yêu cầu không được hỗ trợ\n\n"
    "Quy tắc phân biệt:\n"
    "- 'tổng giá trị các hợp đồng' -> analytics_query (hỏi CON SỐ tổng hợp)\n"
    "- 'điều khoản thanh toán trong hợp đồng X' -> document_lookup (hỏi NỘI DUNG tài liệu)\n"
    "- 'các báo giá gần nhất giá trị bao nhiêu' -> document_lookup (hỏi thông tin từ file báo giá)\n"
    "- 'hợp đồng X lỗ bao nhiêu, và điều khoản phạt là gì' -> hybrid\n\n"
    "Trả về JSON duy nhất, không giải thích:\n"
    '{{"intent": "...", "confidence": 0.0-1.0, "reason": "1 câu ngắn"}}'
)
