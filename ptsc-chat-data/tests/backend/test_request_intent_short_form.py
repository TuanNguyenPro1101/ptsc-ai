"""Regression: short-form operational questions must classify as analytics.

Prod QA found that terse mechanical/operational questions like
"Sản lượng theo ngày" and "OEE theo ngày" were classified as
``greeting_or_help`` and returned no data: ``ANALYTICS_PATTERN`` carried no
mechanical_manufacturing / operational vocabulary, so a <=4-token question with
no analytics keyword tripped ``_is_low_signal_question`` and fell to help.

These tests pin the fix (new operational keywords in ``ANALYTICS_PATTERN``) and
guard against over-broadening (greetings must still route to help).
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from request_intent import classify_request_intent


def test_mechanical_short_form_routes_to_analytics():
    for question in [
        "Sản lượng theo ngày",
        "OEE theo ngày",
        "Downtime theo máy",
        "Sản lượng theo máy",
    ]:
        decision = classify_request_intent(question, "mechanical_manufacturing")
        assert decision.request_intent == "analytics_query", question
        assert decision.blocked is False, question


def test_real_estate_short_form_routes_to_analytics():
    decision = classify_request_intent("Tỷ lệ lấp đầy theo dự án", "real_estate_services")
    assert decision.request_intent == "analytics_query"
    assert decision.blocked is False


def test_greetings_still_route_to_help():
    # Control: proves the new keywords did not over-broaden into greetings.
    assert (
        classify_request_intent("Xin chào", "mechanical_manufacturing").request_intent
        == "greeting_or_help"
    )
    assert (
        classify_request_intent("hi", "heavy_industry").request_intent
        == "greeting_or_help"
    )
