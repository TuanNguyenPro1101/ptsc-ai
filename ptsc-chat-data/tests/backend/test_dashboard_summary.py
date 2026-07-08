from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import dashboard_summary  # noqa: E402
from config import settings  # noqa: E402


def _oee_card() -> dict:
    return {"label": "OEE", "value": 0.87, "unit_metadata": {"display_value": "87.00%"}, "state": "ok"}


def _revenue_card() -> dict:
    return {
        "label": "Doanh thu",
        "value": 275585930.0,
        "unit_metadata": {"display_value": "275.59 triệu", "raw_display_value": "275,585,930.00"},
        "state": "ok",
    }


def test_clean_summary_with_allowed_numbers_passes(monkeypatch) -> None:
    monkeypatch.setattr(dashboard_summary, "generate_text_sync", lambda **kw: "OEE đạt 87% và đang ổn định.")
    out = dashboard_summary.generate_summary_text([_oee_card()], template="mechanical_manufacturing")
    assert out == "OEE đạt 87% và đang ổn định."


def test_number_gate_rejects_fabricated_large_number(monkeypatch) -> None:
    # 999888777 is a 9-digit run absent from any card value → reject → fallback.
    monkeypatch.setattr(
        dashboard_summary,
        "generate_text_sync",
        lambda **kw: "Doanh thu được cho là 999888777 đồng.",
    )
    out = dashboard_summary.generate_summary_text([_revenue_card()], template="mechanical_manufacturing")
    assert "999888777" not in out
    assert "Bảng điều khiển" in out  # deterministic fallback


def test_real_revenue_digits_are_allowed(monkeypatch) -> None:
    # The model echoing the actual revenue (raw_display_value digits) must NOT trip the gate.
    monkeypatch.setattr(
        dashboard_summary,
        "generate_text_sync",
        lambda **kw: "Doanh thu đạt 275.585.930 đồng trong kỳ.",
    )
    out = dashboard_summary.generate_summary_text([_revenue_card()], template="mechanical_manufacturing")
    assert out == "Doanh thu đạt 275.585.930 đồng trong kỳ."


def test_fallback_when_no_card_has_value() -> None:
    cards = [{"label": "OEE", "value": None, "unit_metadata": None, "state": "locked"}]
    out = dashboard_summary.generate_summary_text(cards, template="mechanical_manufacturing")
    assert "Chưa đủ dữ liệu" in out


def test_llm_failure_falls_back(monkeypatch) -> None:
    def boom(**kw):
        raise RuntimeError("no api key")

    monkeypatch.setattr(dashboard_summary, "generate_text_sync", boom)
    out = dashboard_summary.generate_summary_text([_oee_card()], template="mechanical_manufacturing")
    assert "Bảng điều khiển" in out


def test_summary_rejects_unsupported_causal_claim_without_entity_support(monkeypatch) -> None:
    monkeypatch.setattr(
        dashboard_summary,
        "generate_text_sync",
        lambda **kw: "Doanh thu giảm do khách hàng ACME chậm đặt hàng. Cần xử lý ngay.",
    )
    out = dashboard_summary.generate_summary_text([_revenue_card()], template="mechanical_manufacturing")
    assert "do khách hàng ACME" not in out
    assert "Bước tiếp theo" in out


def test_resolve_caches_and_regenerates_on_reimport(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "summary.db"))

    calls = {"n": 0}

    def fake_gen(cards, *, template):
        calls["n"] += 1
        return {"summary": f"Tóm tắt số {calls['n']}.", "source": "ai"}

    monkeypatch.setattr(dashboard_summary, "generate_summary_payload", fake_gen)
    cards = [_oee_card()]

    s1 = dashboard_summary.resolve_dashboard_summary(
        org_id="org-cache", import_key="imp-1", cards=cards, template="mechanical_manufacturing"
    )
    assert calls["n"] == 1
    assert s1 == ("Tóm tắt số 1.", "ai")

    # Same import_key → cache hit, no regeneration.
    s2 = dashboard_summary.resolve_dashboard_summary(
        org_id="org-cache", import_key="imp-1", cards=cards, template="mechanical_manufacturing"
    )
    assert calls["n"] == 1
    assert s2 == s1

    # Re-import (new active_imported_at) → regenerate.
    s3 = dashboard_summary.resolve_dashboard_summary(
        org_id="org-cache", import_key="imp-2", cards=cards, template="mechanical_manufacturing"
    )
    assert calls["n"] == 2
    assert s3 != s1


def test_deterministic_fallback_is_not_cached(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "summary.db"))

    calls = {"n": 0}

    def fake_gen(cards, *, template):
        calls["n"] += 1
        return {"summary": f"Tóm tắt nhanh {calls['n']}.", "source": "deterministic"}

    monkeypatch.setattr(dashboard_summary, "generate_summary_payload", fake_gen)

    first = dashboard_summary.resolve_dashboard_summary(
        org_id="org-fallback", import_key="imp-1", cards=[_oee_card()], template="mechanical_manufacturing"
    )
    second = dashboard_summary.resolve_dashboard_summary(
        org_id="org-fallback", import_key="imp-1", cards=[_oee_card()], template="mechanical_manufacturing"
    )

    assert first == ("Tóm tắt nhanh 1.", "deterministic")
    assert second == ("Tóm tắt nhanh 2.", "deterministic")
    assert calls["n"] == 2
