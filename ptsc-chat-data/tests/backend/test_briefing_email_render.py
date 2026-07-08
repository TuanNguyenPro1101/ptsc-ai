from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import briefing_engine


def test_render_briefing_email_localizes_sections_and_honors_schedule_toggles(monkeypatch) -> None:
    monkeypatch.setattr(
        briefing_engine,
        "generate_narrative_summary",
        lambda **_: "ORCA Co: có vài dịch chuyển KPI cần theo dõi trong hôm nay.",
    )

    rendered = briefing_engine.render_briefing_email(
        org={"org_id": "org_growth", "org_name": "ORCA Co", "tier": "growth"},
        schedule={
            "id": 7,
            "sections": {
                "headline": True,
                "kpi_table": True,
                "anomalies": False,
                "data_quality": True,
                "evidence_link": True,
                "cta": False,
            },
        },
        snapshots=[
            {
                "name": "on_time_delivery_pct",
                "label": "Tỷ lệ giao đúng hạn",
                "value": 0.75,
                "prior_value": 0.68,
                "delta_pct": 0.10,
                "data_as_of": "2026-07-07",
            }
        ],
        anomalies=[
            {
                "metric": "on_time_delivery_pct",
                "label": "Tỷ lệ giao đúng hạn",
                "type": "data_stale",
                "severity": "warn",
                "message": "Dữ liệu đã cũ 3 ngày (ngưỡng: 2 ngày).",
            }
        ],
        recipient_user_id="user-admin-1",
        run_id=9,
    )

    body = rendered["body_md"]
    assert "## Tóm tắt điều hành" in body
    assert "## Ảnh chụp KPI" in body
    assert "## Chất lượng dữ liệu" in body
    assert "## Mở trong ORCA" in body
    assert "## Điểm cần chú ý" not in body
    assert "## Quản lý briefing" not in body
    assert "| KPI | Hiện tại | Kỳ trước | Chênh lệch | Dữ liệu đến |" in body
    assert "75.00%" in body
    assert "Dữ liệu đã cũ 3 ngày" in body
