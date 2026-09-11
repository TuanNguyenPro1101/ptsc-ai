"""pmo_task_tracking load-time normalization (brief 16, decision D4).

The PMO report keeps deadlines, meeting origin and owning unit as free text.
Parse them once when a snapshot is loaded, into derived columns on
``fact_dtl_obt_task`` plus one row per deadline part in
``fact_dtl_obt_task_deadline``. Raw columns remain untouched.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Any

_ROMAN_Q = {"I": 1, "II": 2, "III": 3, "IV": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_OVERDUE = re.compile(r"Quá\s*hạn\s*\(([^)]*)\)", re.IGNORECASE)
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])")
_QUARTER = re.compile(r"(?:Quý|Q)\s*(IV|III|II|I|[1-4])\s*/\s*(\d{4})", re.IGNORECASE)
_MONTH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{4})(?![\d/])")
_SERIAL = re.compile(r"(?<![\d/])(4\d{4})(?![\d/])")
_RECURRING = re.compile(r"thường\s*xuyên|hằng\s*(?:tháng|quý|tuần|năm)|liên\s*tục", re.IGNORECASE)
_CLOSED = re.compile(r"\bđóng\b", re.IGNORECASE)
_PROJECT = re.compile(r"theo\s*tiến\s*độ", re.IGNORECASE)
_ORIGIN_DATED = re.compile(r"(?:GB|C)\s*-\s*(\d{1,2})/(\d{4})", re.IGNORECASE)

# D5 — pending owner confirmation for the two non-"Ban" members of the set.
UNIT_CO_QUAN = frozenset({"Phòng Văn phòng", "Công ty mẹ PTSC"})
UNIT_TYPE_HQ = "Cơ quan Tổng công ty"
UNIT_TYPE_MEMBER = "Đơn vị thành viên"


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _quarter_of(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


def _parse_dated(text: str) -> list[tuple[str, date]]:
    """Return every dated token, consuming full dates before month tokens."""
    out: list[tuple[str, date]] = []
    for m in _DATE.finditer(text):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12:
            out.append(("date", date(year, month, min(day, calendar.monthrange(year, month)[1]))))
    rest = _DATE.sub(" ", text)
    for m in _QUARTER.finditer(rest):
        quarter, year = _ROMAN_Q[m.group(1).upper()], int(m.group(2))
        out.append(("quarter", _month_end(year, quarter * 3)))
    rest = _QUARTER.sub(" ", rest)
    for m in _MONTH.finditer(rest):
        month, year = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            out.append(("month", _month_end(year, month)))
    rest = _MONTH.sub(" ", rest)
    for m in _SERIAL.finditer(rest):
        out.append(("date", date(1899, 12, 30) + timedelta(days=int(m.group(1)))))
    return out


def _part(kind: str, due: date | None, overdue: int) -> dict[str, Any]:
    return {
        "kind": kind,
        "due_date": due.isoformat() if due else None,
        "due_quarter": _quarter_of(due) if due else None,
        "is_overdue_part": overdue,
    }


def deadline_parts(raw: str | None) -> list[dict[str, Any]]:
    """Return one normalized part for each deadline component in a cell."""
    if raw is None or not str(raw).strip():
        return [_part("unknown", None, 0)]
    text = str(raw)
    parts: list[dict[str, Any]] = []
    for match in _OVERDUE.finditer(text):
        dated = _parse_dated(match.group(1))
        parts += [_part(kind, due, 1) for kind, due in dated] or [_part("unknown", None, 1)]
    rest = _OVERDUE.sub(" ", text)
    parts += [_part(kind, due, 0) for kind, due in _parse_dated(rest)]
    for rx, kind in ((_RECURRING, "recurring"), (_CLOSED, "closed"), (_PROJECT, "project")):
        parts += [_part(kind, None, 0) for _ in rx.finditer(rest)]
    if re.search(r"Quá\s*hạn", rest, re.IGNORECASE) and not any(p["is_overdue_part"] for p in parts):
        parts.append(_part("unknown", None, 1))
    return parts or [_part("unknown", None, 0)]


def origin(raw: str | None, snapshot: date) -> tuple[str | None, str | None, int | None]:
    """Return ``(kind, period, age_months)`` for Khung giao-ban origin codes."""
    if raw is None or not str(raw).strip():
        return None, None, None
    text = str(raw).strip()
    if text.upper() == "M":
        return "M", None, 0
    if text.upper() == "PS":
        return "PS", None, None
    periods = [(int(year), int(month)) for month, year in _ORIGIN_DATED.findall(text) if 1 <= int(month) <= 12]
    if periods:
        year, month = min(periods)
        return "C", f"{year:04d}-{month:02d}", (snapshot.year - year) * 12 + (snapshot.month - month)
    return "KHAC", None, None


def unit_type(dept: str | None) -> str | None:
    if not dept:
        return None
    return UNIT_TYPE_HQ if dept.startswith("Ban ") or dept in UNIT_CO_QUAN else UNIT_TYPE_MEMBER


def derive(row: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return derived columns for a fact row and its deadline child rows."""
    try:
        snapshot = date.fromisoformat(str(row.get("updated_at") or "")[:10])
    except ValueError as exc:
        raise ValueError(f"row {row.get('subtask_code')!r} has no valid updated_at snapshot date") from exc

    deadline_rows: list[dict[str, Any]] = []
    overdue_dates: list[str] = []
    for part_no, part in enumerate(deadline_parts(row.get("due_date")), start=1):
        due = part["due_date"]
        deadline_rows.append({
            "subtask_code": row["subtask_code"],
            "task_code": row["task_code"],
            "part_no": part_no,
            "due_kind": part["kind"],
            "due_date": due,
            "due_quarter": part["due_quarter"],
            "is_overdue_part": part["is_overdue_part"],
            "days_to_due": (date.fromisoformat(due) - snapshot).days if due else None,
        })
        if part["is_overdue_part"] and due:
            overdue_dates.append(due)

    deadline_rows.sort(key=lambda item: (item["due_date"] is None, item["due_date"] or "", item["part_no"]))
    for part_no, item in enumerate(deadline_rows, start=1):
        item["part_no"] = part_no
    overdue_since = min(overdue_dates) if overdue_dates else None
    kind, period, age = origin(row.get("incurred_period"), snapshot)
    derived = {
        **row,
        "overdue_since": overdue_since,
        "days_overdue": (snapshot - date.fromisoformat(overdue_since)).days if overdue_since else None,
        "origin_kind": kind,
        "origin_period": period,
        "origin_age_months": age,
        "unit_type": unit_type(row.get("lead_department")),
    }
    return derived, deadline_rows
