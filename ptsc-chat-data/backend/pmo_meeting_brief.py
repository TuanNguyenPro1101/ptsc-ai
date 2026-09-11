"""Per-Ban meeting report in the Khung báo cáo giao ban layout.

The report is deterministic and every item cites its ``subtask_code``. Report
text is escaped at the HTML boundary; no LLM is involved.
"""
from __future__ import annotations

import asyncio
import html
from typing import Any

from planner_text import sql_safe

_COLS = (
    "subtask_code, task_code, subtask_name, task_type_code, is_overdue, due_date, task_status, "
    "progress_status, task_result, next_plan, overdue_reason, proposed_recommendation, "
    "task_force_comments, incurred_period, origin_period, origin_age_months, updated_at, "
    "reporting_month, reporting_year"
)
_SELECT = f"SELECT {_COLS} FROM fact_dtl_obt_task"


class UnknownDepartment(ValueError):
    """Raised when the requested Ban is absent from the current snapshot."""


def _query(sql: str) -> list[dict[str, Any]]:
    from config import settings
    from data_connector import build_data_connector

    async def run() -> list[dict[str, Any]]:
        rows, _ = await build_data_connector(settings.DB_PATH).execute(sql)
        return rows

    return asyncio.run(run())


def list_departments() -> list[str]:
    rows = _query("SELECT DISTINCT lead_department FROM fact_dtl_obt_task WHERE lead_department IS NOT NULL")
    return sorted({str(row["lead_department"]).strip() for row in rows if str(row.get("lead_department") or "").strip()})


def _txt(value: Any) -> str:
    return str(value or "").strip()


def build(department: str) -> dict[str, Any]:
    known = set(list_departments())
    if department not in known:
        raise UnknownDepartment(department)

    rows = _query(
        f"{_SELECT} WHERE lead_department = '{sql_safe(department)}' "
        "ORDER BY task_code, subtask_code"
    )
    snapshot = max((_txt(row.get("updated_at")) for row in rows), default="")
    prior_year_end = f"{int(snapshot[:4]) - 1}-12" if snapshot else "0000-00"

    def task_count(predicate) -> int:
        return len({row.get("task_code") for row in rows if predicate(row)})

    overview = {
        "tasks": task_count(lambda row: True),
        "subtasks": len(rows),
        "focus": task_count(lambda row: row.get("task_type_code") == "TT"),
        "overdue": task_count(lambda row: row.get("is_overdue") == 1),
        "overdue_unexplained": task_count(lambda row: row.get("is_overdue") == 1 and not _txt(row.get("overdue_reason"))),
        "no_status": task_count(lambda row: row.get("task_status") is None),
        "stalled": task_count(lambda row: _txt(row.get("progress_status")).startswith("Chưa có tiến triển")),
        "carried_over": task_count(lambda row: bool(row.get("origin_period")) and row["origin_period"] <= prior_year_end),
    }

    def item(row: dict[str, Any], text: str) -> dict[str, Any]:
        return {"code": row["subtask_code"], "name": _txt(row.get("subtask_name")), "text": text}

    sections = [
        {
            "title": "Việc thực hiện trong tháng",
            "items": [item(row, _txt(row.get("task_result")) or "(chưa báo cáo kết quả)") for row in rows],
        },
        {
            "title": "Kế hoạch thực hiện tiếp theo",
            "items": [item(row, _txt(row.get("next_plan"))) for row in rows if _txt(row.get("next_plan"))],
        },
        {
            "title": "Giải trình quá hạn và đề xuất",
            "items": [
                item(row, f"Quá hạn — {_txt(row.get('overdue_reason')) or '(chưa giải trình lý do)'}")
                for row in rows if row.get("is_overdue") == 1
            ] + [
                item(row, f"Đề xuất: {_txt(row.get('proposed_recommendation'))}")
                for row in rows if _txt(row.get("proposed_recommendation"))
            ],
        },
        {
            "title": "Ý kiến Tổ công tác",
            "items": [item(row, _txt(row.get("task_force_comments"))) for row in rows if _txt(row.get("task_force_comments"))],
        },
        {
            "title": "Tồn đọng từ các kỳ trước",
            "items": [
                item(row, f"Có từ {_txt(row.get('incurred_period'))} ({row.get('origin_age_months')} tháng)")
                for row in rows if row.get("origin_period") and row["origin_period"] <= prior_year_end
            ],
        },
        {
            "title": "Cần bổ sung trước giao ban",
            "items": [item(row, "Chưa cập nhật trạng thái") for row in rows if row.get("task_status") is None]
            + [
                item(row, "Quá hạn nhưng chưa giải trình lý do")
                for row in rows if row.get("is_overdue") == 1 and not _txt(row.get("overdue_reason"))
            ],
        },
    ]
    return {"department": department, "snapshot": snapshot, "overview": overview, "sections": sections}


_OVERVIEW_LABELS = {
    "tasks": "nhiệm vụ", "subtasks": "hạng mục", "focus": "nhiệm vụ trọng tâm", "overdue": "nhiệm vụ quá hạn",
    "overdue_unexplained": "quá hạn chưa giải trình", "no_status": "chưa cập nhật trạng thái",
    "stalled": "chưa có tiến triển", "carried_over": "tồn đọng từ năm trước",
}


def render_html(brief: dict[str, Any]) -> str:
    escape = html.escape
    facts = " · ".join(
        f"{value} {_OVERVIEW_LABELS.get(key, key)}"
        for key, value in brief.get("overview", {}).items()
    )
    parts = [
        f"<h1>Báo cáo giao ban — {escape(str(brief.get('department') or ''))}</h1>",
        f"<p class='meta'>Dữ liệu cập nhật {escape(str(brief.get('snapshot') or ''))} · {escape(facts)}</p>",
    ]
    for section in brief.get("sections", []):
        items = "".join(
            f"<li><strong>{escape(str(item.get('code') or ''))}</strong> "
            f"{escape(str(item.get('name') or ''))}: {escape(str(item.get('text') or ''))}</li>"
            for item in section.get("items", [])
        ) or "<li>(không có)</li>"
        parts.append(f"<h2>{escape(str(section.get('title') or ''))}</h2><ul>{items}</ul>")
    return (
        "<meta charset='utf-8'><style>body{font-family:system-ui;max-width:900px;margin:2rem auto}"
        "li{margin:.3rem 0}.meta{color:#555}</style>" + "".join(parts)
    )
