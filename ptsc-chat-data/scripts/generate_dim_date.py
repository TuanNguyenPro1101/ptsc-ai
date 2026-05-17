"""Generate dim_date_2020_2030.csv covering 2020-01-01 → 2030-12-31.

Output schema matches templates/_shared/vas_overlay.sql dim_date table:
    date, day_of_week (1=Mon..7=Sun ISO), day_of_month, day_of_year,
    week_of_year (ISO), month, quarter, year, fiscal_year, fiscal_period,
    is_weekend, is_holiday, ten_le, ngay_am

Holidays included: Vietnamese statutory holidays per Bộ luật Lao động:
  - Tết Dương lịch (1 Jan)
  - Giỗ tổ Hùng Vương (10/3 ÂL — placeholder; lunar→solar conversion
    requires lunardate package, kept best-effort)
  - 30/4 — Giải phóng miền Nam
  - 1/5 — Quốc tế Lao động
  - 2/9 — Quốc khánh
  - Tết Nguyên đán (5-7 days around lunar new year — placeholder)

Lunar dates and Tết are approximations. Production system should periodically
sync with a maintained holiday calendar (e.g. vn-holidays package).

Usage:
    python scripts/generate_dim_date.py                          # writes default path
    python scripts/generate_dim_date.py --start 2020 --end 2030  # custom range
    python scripts/generate_dim_date.py --out /tmp/dim_date.csv  # custom output
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = PROJECT_ROOT / "templates" / "_shared" / "seed" / "dim_date_2020_2030.csv"

# Vietnamese statutory holidays (solar dates).
# Lunar holidays (Tết, Giỗ Tổ) marked as best-effort fixed-solar entries below
# — should be refined per year from a maintained holiday calendar.
FIXED_HOLIDAYS: dict[tuple[int, int], str] = {
    (1, 1): "Tết Dương lịch",
    (4, 30): "Giải phóng miền Nam",
    (5, 1): "Quốc tế Lao động",
    (9, 2): "Quốc khánh",
}

# Approximate Tết Nguyên đán solar date per year (manually curated; refine yearly).
# Format: year -> (month, day) of Mùng 1 (first day of lunar year).
TET_APPROX: dict[int, tuple[int, int]] = {
    2020: (1, 25), 2021: (2, 12), 2022: (2, 1), 2023: (1, 22),
    2024: (2, 10), 2025: (1, 29), 2026: (2, 17), 2027: (2, 6),
    2028: (1, 26), 2029: (2, 13), 2030: (2, 3),
}
GIO_TO_HUNG_APPROX: dict[int, tuple[int, int]] = {
    2020: (4, 2),  2021: (4, 21), 2022: (4, 10), 2023: (4, 29),
    2024: (4, 18), 2025: (4, 7),  2026: (4, 26), 2027: (4, 16),
    2028: (4, 4),  2029: (4, 23), 2030: (4, 12),
}


def is_vn_holiday(d: dt.date) -> tuple[int, str | None]:
    """Return (is_holiday, ten_le)."""
    key = (d.month, d.day)
    if key in FIXED_HOLIDAYS:
        return 1, FIXED_HOLIDAYS[key]

    tet = TET_APPROX.get(d.year)
    if tet:
        # 5-day Tết window: 2 days before Mùng 1 + Mùng 1 + 2 days after
        tet_start = dt.date(d.year, *tet) - dt.timedelta(days=2)
        tet_end = dt.date(d.year, *tet) + dt.timedelta(days=2)
        if tet_start <= d <= tet_end:
            day_in_tet = (d - dt.date(d.year, *tet)).days
            label = {
                -2: "Tết — 28/29 Chạp", -1: "Tết — 30 Chạp", 0: "Tết — Mùng 1",
                1: "Tết — Mùng 2", 2: "Tết — Mùng 3",
            }.get(day_in_tet, "Tết Nguyên đán")
            return 1, label

    gio_to = GIO_TO_HUNG_APPROX.get(d.year)
    if gio_to and (d.month, d.day) == gio_to:
        return 1, "Giỗ tổ Hùng Vương"

    return 0, None


def fiscal_period(d: dt.date) -> str:
    return f"{d.year}-{d.month:02d}"


def generate_rows(start_year: int, end_year: int):
    cur = dt.date(start_year, 1, 1)
    end = dt.date(end_year, 12, 31)
    while cur <= end:
        iso_year, iso_week, iso_dow = cur.isocalendar()
        is_holiday, ten_le = is_vn_holiday(cur)
        yield {
            "date": cur.isoformat(),
            "day_of_week": iso_dow,
            "day_of_month": cur.day,
            "day_of_year": cur.timetuple().tm_yday,
            "week_of_year": iso_week,
            "month": cur.month,
            "quarter": (cur.month - 1) // 3 + 1,
            "year": cur.year,
            "fiscal_year": cur.year,
            "fiscal_period": fiscal_period(cur),
            "is_weekend": 1 if iso_dow >= 6 else 0,
            "is_holiday": is_holiday,
            "ten_le": ten_le or "",
            "ngay_am": "",  # left blank; lunardate package recommended for accuracy
        }
        cur += dt.timedelta(days=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=2020, help="Start year (default 2020)")
    parser.add_argument("--end", type=int, default=2030, help="End year (default 2030)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output CSV path")
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "date", "day_of_week", "day_of_month", "day_of_year",
        "week_of_year", "month", "quarter", "year",
        "fiscal_year", "fiscal_period",
        "is_weekend", "is_holiday", "ten_le", "ngay_am",
    ]

    count = 0
    with args.out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in generate_rows(args.start, args.end):
            writer.writerow(row)
            count += 1

    print(f"Wrote {count} rows to {args.out}")


if __name__ == "__main__":
    main()
