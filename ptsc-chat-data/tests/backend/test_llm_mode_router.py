import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from llm import _extract_question_from_user_prompt, _infer_work_mode


def test_infer_work_mode_simple_question_uses_saving() -> None:
    payload = '{"question":"các hợp đồng nào quan trọng?"}'
    assert _infer_work_mode(payload) == "saving"


def test_infer_work_mode_complex_question_uses_standard() -> None:
    payload = '{"question":"so sánh xu hướng doanh thu theo tháng của nhóm hợp đồng này"}'
    assert _infer_work_mode(payload) == "standard"


def test_extract_question_from_plain_prompt_marker() -> None:
    prompt = "CÂU HỎI: Top 5 khách hàng theo doanh thu hiện tại\nSQL: SELECT ..."
    assert _extract_question_from_user_prompt(prompt) == "Top 5 khách hàng theo doanh thu hiện tại"
