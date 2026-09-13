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
# Left block = the size of the portfolio; right block = what the meeting has to
# act on. A count in the second block is only coloured when it is actually > 0.
_SCALE_KEYS = ("tasks", "subtasks", "focus")
_EXCEPTION_KEYS = ("overdue", "overdue_unexplained", "no_status", "stalled", "carried_over")

_STYLE = """
:root{--ink:#10233A;--muted:#5D6E80;--faint:#8A99A8;--rule:#D9E0E7;--paper:#FFF;
--navy:#1E3A5F;--accent:#B8860B;--alert:#B42318;--tint:#F4F6F8}
*{box-sizing:border-box}
body{margin:0;background:#EDF0F3;color:var(--ink);
font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
font-size:10.5pt;line-height:1.5;-webkit-font-smoothing:antialiased}
.sheet{max-width:210mm;margin:12mm auto;padding:16mm 16mm 14mm;background:var(--paper);
box-shadow:0 1px 3px rgba(16,35,58,.14)}
.rule-top{height:3px;background:var(--navy);margin:-16mm -16mm 10mm}
.eyebrow{margin:0;font-size:7.5pt;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:var(--faint)}
h1{margin:.35rem 0 .1rem;font-size:22pt;font-weight:700;letter-spacing:-.015em;line-height:1.15}
.dept{margin:0;font-size:13pt;font-weight:600;color:var(--navy)}
.meta{margin:.7rem 0 0;padding-top:.6rem;border-top:1px solid var(--rule);
display:flex;flex-wrap:wrap;gap:.35rem 1.6rem;font-size:8.5pt;color:var(--muted)}
.meta b{font-weight:600;color:var(--ink)}
.lede{margin:9mm 0 0;font-size:12pt;line-height:1.55;color:var(--ink)}
.lede b{font-weight:700}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:var(--rule);
border:1px solid var(--rule);margin:6mm 0 0}
.kpi{background:var(--paper);padding:3.2mm 3.5mm}
.kpi .v{font-size:17pt;font-weight:700;letter-spacing:-.02em;line-height:1.1}
.kpi .k{margin-top:.15rem;font-size:8pt;color:var(--muted);line-height:1.35}
.kpi.flag{background:#FDF6F5}
.kpi.flag .v{color:var(--alert)}
.kpi.zero .v{color:var(--faint)}
.section-chart{margin:7mm 0 0;padding:4mm 4mm 3mm;border:1px solid var(--rule);background:var(--paper)}
.section-chart svg{display:block;width:100%;height:auto}
.toc{margin:6mm 0 0;padding:3mm 3.5mm;background:var(--tint);font-size:9pt;color:var(--muted)}
.toc span{color:var(--ink);font-weight:600}
section{margin-top:9mm;break-inside:auto}
h2{margin:0 0 2.5mm;padding-bottom:1.6mm;border-bottom:1.5px solid var(--navy);
font-size:11.5pt;font-weight:700;letter-spacing:-.01em;display:flex;align-items:baseline;gap:.6rem;
break-after:avoid}
h2 .num{font-size:9pt;font-weight:700;color:var(--accent);letter-spacing:.06em}
h2 .count{margin-left:auto;font-size:8pt;font-weight:600;color:var(--faint);letter-spacing:.04em}
table{width:100%;border-collapse:collapse}
thead{display:table-header-group}
th{font-size:7.5pt;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--faint);
text-align:left;padding:0 .6rem 1.4mm 0;border-bottom:1px solid var(--rule)}
td{padding:2mm .6rem 2mm 0;border-bottom:1px solid var(--rule);vertical-align:top;font-size:9.5pt}
tr{break-inside:avoid}
th:first-child{white-space:nowrap}
td.code{white-space:nowrap;font-variant-numeric:tabular-nums;font-weight:600;color:var(--navy);width:27mm}
td.name{width:46mm;color:var(--muted)}
td.text{white-space:pre-line}
.na{color:var(--faint);font-style:italic}
.empty{margin:0;padding:2.5mm 0;color:var(--faint);font-size:9.5pt;font-style:italic}
footer{margin-top:10mm;padding-top:3mm;border-top:1px solid var(--rule);
font-size:8pt;color:var(--faint);line-height:1.5}
@media print{
  @page{size:A4;margin:14mm 13mm}
  body{background:var(--paper);font-size:10pt}
  .sheet{margin:0;padding:0;box-shadow:none;max-width:none}
  .rule-top{margin:0 0 8mm}
  .section-chart{break-inside:avoid}
  section{break-inside:auto}
}
"""


def _date_vi(value: str) -> str:
    text = str(value or "")[:10]
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return f"{text[8:10]}/{text[5:7]}/{text[:4]}"
    return text


def _lede(overview: dict[str, Any], department: str) -> str:
    """One sentence a director can read standing up. Every number comes from the
    overview block — nothing here is computed twice or estimated."""
    def n(key: str) -> int:
        try:
            return int(overview.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    sentences = [
        f"<b>{department}</b> đang theo dõi <b>{n('tasks')} nhiệm vụ</b> "
        f"({n('subtasks')} hạng mục, trong đó {n('focus')} nhiệm vụ trọng tâm)."
    ]
    if n("overdue"):
        clause = f"Hiện có <b>{n('overdue')} nhiệm vụ quá hạn</b>"
        if n("overdue_unexplained"):
            clause += f", trong đó <b>{n('overdue_unexplained')}</b> chưa giải trình lý do"
        sentences.append(clause + ".")
    else:
        sentences.append("Không có nhiệm vụ nào đang quá hạn.")
    trailing = []
    if n("no_status"):
        trailing.append(f"{n('no_status')} nhiệm vụ chưa cập nhật trạng thái")
    if n("stalled"):
        trailing.append(f"{n('stalled')} nhiệm vụ chưa có tiến triển")
    if n("carried_over"):
        trailing.append(f"{n('carried_over')} nhiệm vụ tồn đọng từ năm trước")
    if trailing:
        sentences.append("Cần lưu ý: " + ", ".join(trailing) + ".")
    return " ".join(sentences)


def _kpi_cells(overview: dict[str, Any]) -> str:
    escape = html.escape
    cells = []
    for key in (*_SCALE_KEYS, *_EXCEPTION_KEYS):
        if key not in overview:
            continue
        try:
            value = int(overview.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if key in _EXCEPTION_KEYS:
            css = "kpi flag" if value else "kpi zero"
        else:
            css = "kpi"
        cells.append(
            f"<div class='{css}'><p class='v'>{value}</p>"
            f"<p class='k'>{escape(_OVERVIEW_LABELS.get(key, key))}</p></div>"
        )
    return f"<div class='kpis'>{''.join(cells)}</div>" if cells else ""


def _section_bar_svg(counts: list[tuple[str, int]] | dict[str, int]) -> str:
    """Render the six section counts without another data query or asset."""
    pairs = list(counts.items()) if isinstance(counts, dict) else list(counts)
    pairs = [(str(label), max(0, int(value or 0))) for label, value in pairs]
    if not pairs:
        return ""
    width = 720
    row_height = 29
    height = 26 + row_height * len(pairs)
    label_width = 246
    bar_width = 390
    maximum = max((value for _label, value in pairs), default=0)
    bars: list[str] = [
        f"<rect width='{width}' height='{height}' fill='#FFFFFF' rx='4'/>"
    ]
    for index, (label, value) in enumerate(pairs):
        baseline = 20 + index * row_height
        rendered_width = round(bar_width * value / maximum) if maximum else 0
        bars.append(
            f"<text x='0' y='{baseline}' fill='#5D6E80' font-size='12'>{html.escape(label)}</text>"
            f"<rect x='{label_width}' y='{baseline - 12}' width='{rendered_width}' height='14' rx='7' fill='#1E3A5F'/>"
            f"<text x='{label_width + rendered_width + 10}' y='{baseline}' fill='#1E3A5F' font-size='12' font-weight='700'>{value}</text>"
        )
    return (
        f"<svg width='100%' viewBox='0 0 {width} {height}' role='img' "
        "aria-label='Số mục theo từng phần' xmlns='http://www.w3.org/2000/svg'>"
        + "".join(bars)
        + "</svg>"
    )


def _text_cell(text: str) -> str:
    """A "(chưa báo cáo kết quả)" placeholder is an absence, not a report line —
    render it muted so the eye lands on what the Ban actually wrote."""
    escaped = html.escape(text)
    if text.startswith("(") and text.endswith(")"):
        return f"<span class='na'>{escaped}</span>"
    return escaped


def render_html(brief: dict[str, Any]) -> str:
    escape = html.escape
    department = escape(str(brief.get("department") or ""))
    snapshot = escape(_date_vi(str(brief.get("snapshot") or "")))
    overview = brief.get("overview") or {}
    sections = brief.get("sections") or []

    toc = " · ".join(
        f"<span>{index:02d}</span> {escape(str(section.get('title') or ''))}"
        for index, section in enumerate(sections, 1)
    )

    body = [
        "<div class='rule-top'></div>",
        "<p class='eyebrow'>ORCA · Báo cáo giao ban</p>",
        "<h1>Báo cáo giao ban</h1>",
        f"<p class='dept'>{department}</p>",
        "<div class='meta'>"
        f"<span>Kỳ dữ liệu <b>{snapshot}</b></span>"
        "<span>Nguồn <b>fact_dtl_obt_task</b></span>"
        "<span>Lập tự động, <b>không chỉnh sửa thủ công</b></span>"
        "<span>Lưu hành nội bộ</span>"
        "</div>",
        f"<p class='lede'>{_lede(overview, department)}</p>",
        _kpi_cells(overview),
    ]
    section_counts = [
        (str(section.get("title") or ""), len(section.get("items") or []))
        for section in sections
    ]
    section_chart = _section_bar_svg(section_counts)
    if section_chart:
        body.append(f"<div class='section-chart'>{section_chart}</div>")
    if toc:
        body.append(f"<p class='toc'>Nội dung: {toc}</p>")

    for index, section in enumerate(sections, 1):
        items = section.get("items") or []
        title = escape(str(section.get("title") or ""))
        rows = "".join(
            "<tr>"
            f"<td class='code'>{escape(str(item.get('code') or ''))}</td>"
            f"<td class='name'>{escape(str(item.get('name') or ''))}</td>"
            f"<td class='text'>{_text_cell(str(item.get('text') or ''))}</td>"
            "</tr>"
            for item in items
        )
        table = (
            "<table><thead><tr><th>Mã hạng mục</th><th>Nhiệm vụ</th><th>Nội dung</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
            if rows
            else "<p class='empty'>Không có mục nào trong kỳ này.</p>"
        )
        body.append(
            f"<section><h2><span class='num'>{index:02d}</span>{title}"
            f"<span class='count'>{len(items)} mục</span></h2>{table}</section>"
        )

    body.append(
        "<footer>Tài liệu do ORCA tổng hợp trực tiếp từ dữ liệu báo cáo giao ban của "
        f"{department}; mỗi mục dẫn mã hạng mục để đối chiếu với bản gốc. "
        f"Số liệu tính đến {snapshot}.</footer>"
    )
    return (
        "<!doctype html><html lang='vi'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>Báo cáo giao ban — {department}</title><style>{_STYLE}</style></head>"
        f"<body><div class='sheet'>{''.join(body)}</div></body></html>"
    )
