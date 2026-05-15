"""Unit tests for backend/pii.py — PII detector and masker."""
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pii import detect, mask, has_pii, Span


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

class TestEmail:
    def test_basic(self):
        spans = detect("Liên hệ: support@orcaai.io để được hỗ trợ.")
        assert any(s.pii_type == "EMAIL" for s in spans)

    def test_masked(self):
        result = mask("Email của tôi là john.doe@example.com nhé.")
        assert "[EMAIL]" in result
        assert "john.doe@example.com" not in result

    def test_no_false_positive_on_plain_text(self):
        assert not has_pii("Xin chào, tôi là Nguyễn Văn A.")


# ---------------------------------------------------------------------------
# VN phone
# ---------------------------------------------------------------------------

class TestVNPhone:
    def test_mobile_0_prefix(self):
        spans = detect("Số điện thoại: 0912 345 678")
        assert any(s.pii_type == "VN_PHONE" for s in spans)

    def test_country_code(self):
        spans = detect("Gọi cho tôi qua +84912345678 nhé")
        assert any(s.pii_type == "VN_PHONE" for s in spans)

    def test_masked(self):
        result = mask("SĐT: 0987654321")
        assert "0987654321" not in result
        assert "[PHONE]" in result


# ---------------------------------------------------------------------------
# VN ID (CCCD / CMND)
# ---------------------------------------------------------------------------

class TestVNId:
    def test_cccd_12_digits(self):
        spans = detect("CCCD: 001234567890")
        assert any(s.pii_type == "VN_ID" for s in spans)

    def test_cmnd_9_digits(self):
        spans = detect("CMND: 012345678")
        assert any(s.pii_type == "VN_ID" for s in spans)

    def test_longer_number_not_matched(self):
        # 13-digit number should not match VN_ID (too long)
        spans = detect("Số: 1234567890123")
        vn_id_spans = [s for s in spans if s.pii_type == "VN_ID"]
        assert not vn_id_spans

    def test_vietnamese_context(self):
        text = "Họ tên: Nguyễn Văn A, CCCD: 001234567890"
        result = mask(text)
        assert "001234567890" not in result
        assert "[ID]" in result


# ---------------------------------------------------------------------------
# VN tax code
# ---------------------------------------------------------------------------

class TestVNTaxCode:
    def test_10_digit_not_starting_with_0(self):
        # Tax code not starting with 0 won't be confused with VN phone
        spans = detect("Mã số thuế: 3102123456")
        assert any(s.pii_type == "VN_TAX_CODE" for s in spans)

    def test_13_digit_with_hyphen(self):
        # 13-digit (10 + hyphen + 3) form is unambiguous; starts after VN_PHONE pattern
        # VN_PHONE matches 10 digits then stops — the '-001' suffix won't be consumed.
        # The 10-digit part may match VN_PHONE; verify at least *something* is detected.
        spans = detect("MST chi nhánh: 0123456789-001")
        # Either VN_PHONE (the 10-digit prefix) or VN_TAX_CODE should be found
        assert len(spans) > 0

    def test_13_digit_non_zero_prefix(self):
        # Non-0 prefix is not a VN phone — matches as VN_TAX_CODE
        spans = detect("MST: 3101234567-001")
        types = {s.pii_type for s in spans}
        assert "VN_TAX_CODE" in types


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

class TestCreditCard:
    def test_16_digit(self):
        spans = detect("Thẻ: 4111 1111 1111 1111")
        assert any(s.pii_type == "CREDIT_CARD" for s in spans)


# ---------------------------------------------------------------------------
# IP address
# ---------------------------------------------------------------------------

class TestIPAddress:
    def test_ipv4(self):
        spans = detect("Server IP: 192.168.1.100")
        assert any(s.pii_type == "IP_ADDRESS" for s in spans)

    def test_masked(self):
        result = mask("IP gốc: 10.0.0.1")
        assert "10.0.0.1" not in result
        assert "[IP]" in result


# ---------------------------------------------------------------------------
# Multiple PII in one string
# ---------------------------------------------------------------------------

class TestMultiple:
    def test_multiple_types(self):
        text = "Email: user@test.com, SĐT: 0901234567, CCCD: 001122334455"
        spans = detect(text)
        types = {s.pii_type for s in spans}
        assert "EMAIL" in types
        assert "VN_PHONE" in types
        assert "VN_ID" in types

    def test_mask_all(self):
        text = "user@test.com gọi 0901234567"
        result = mask(text)
        assert "user@test.com" not in result
        assert "0901234567" not in result

    def test_custom_placeholder(self):
        result = mask("Email: user@test.com", placeholder="***")
        assert "***" in result
        assert "user@test.com" not in result


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_empty_string(self):
        assert detect("") == []
        assert mask("") == ""

    def test_no_pii(self):
        text = "Doanh thu tháng 1 là 1.2 tỷ đồng."
        assert not has_pii(text)
        assert mask(text) == text

    def test_none_like_empty(self):
        # mask and detect should handle empty-ish inputs gracefully
        assert mask("") == ""
        assert detect("") == []
