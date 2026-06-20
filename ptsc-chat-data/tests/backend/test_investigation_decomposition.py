"""Unit tests for single-hop driver decomposition.

Pure: no DB, no network. A fake ``run_sql`` dispatches by inspecting the SQL string
(breakdown queries carry ``GROUP BY``; the total query does not).
"""

import sys
from pathlib import Path
from typing import Any, Callable

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.investigation_decomposition import (  # noqa: E402
    UNKNOWN_MEMBER,
    DriverContribution,
    rank_drivers,
)


def _make_run_sql(
    *,
    breakdowns: dict[str, list[dict[str, Any]]],
    total: list[dict[str, Any]],
) -> Callable[[str], list[dict[str, Any]]]:
    """Build a fake run_sql.

    ``breakdowns`` maps a *quoted* group-column identifier (as it appears in the
    emitted SQL, e.g. ``"machine_code"``) to the rows that breakdown should return.
    The total (no-group-by) query returns ``total``.
    """

    def run_sql(sql: str) -> list[dict[str, Any]]:
        if "GROUP BY" not in sql:
            return total
        for quoted_col, rows in breakdowns.items():
            if f"GROUP BY {quoted_col}" in sql:
                return rows
        raise AssertionError(f"unexpected breakdown SQL: {sql}")

    return run_sql


_PERIODS = {
    "period_current": ("2026-05-01", "2026-06-01"),
    "period_previous": ("2026-04-01", "2026-05-01"),
}


def test_sorted_by_abs_contribution_and_share_pct_math() -> None:
    # total_change = 200 - 100 = 100. Members chosen so |contribution| ordering is
    # unambiguous and crosses sign (a big negative mover must outrank a small positive).
    run_sql = _make_run_sql(
        breakdowns={
            '"machine_code"': [
                {"member": "M1", "cur": 150.0, "prev": 50.0},   # +100
                {"member": "M2", "cur": 50.0, "prev": 50.0},    # 0
            ],
            '"shift"': [
                {"member": "A", "cur": 10.0, "prev": 70.0},     # -60
                {"member": "B", "cur": 40.0, "prev": 30.0},     # +10
            ],
        },
        total=[{"cur": 200.0, "prev": 100.0}],
    )

    drivers = rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code", "shift"),
        run_sql=run_sql,
        aggregate="SUM",
        max_drivers=3,
        **_PERIODS,
    )

    # Ranked by |contribution| desc: +100, -60, +10.
    assert [d.contribution for d in drivers] == [100.0, -60.0, 10.0]
    assert [(d.dimension, d.member) for d in drivers] == [
        ("machine_code", "M1"),
        ("shift", "A"),
        ("shift", "B"),
    ]
    # share_pct = contribution / total_change(=100) * 100.
    assert drivers[0].share_pct == 100.0
    assert drivers[1].share_pct == -60.0
    assert drivers[2].share_pct == 10.0
    # current/previous carried through verbatim.
    assert drivers[0].current_value == 150.0
    assert drivers[0].previous_value == 50.0
    # evidence_sql is the breakdown SQL for that dimension (portable shape).
    assert 'GROUP BY "machine_code"' in drivers[0].evidence_sql
    assert 'GROUP BY "shift"' in drivers[1].evidence_sql
    assert all(isinstance(d, DriverContribution) for d in drivers)


def test_respects_max_drivers_cap() -> None:
    run_sql = _make_run_sql(
        breakdowns={
            '"machine_code"': [
                {"member": "M1", "cur": 100.0, "prev": 0.0},
                {"member": "M2", "cur": 80.0, "prev": 0.0},
                {"member": "M3", "cur": 60.0, "prev": 0.0},
                {"member": "M4", "cur": 40.0, "prev": 0.0},
            ],
        },
        total=[{"cur": 280.0, "prev": 0.0}],
    )

    drivers = rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code",),
        run_sql=run_sql,
        max_drivers=2,
        **_PERIODS,
    )

    assert len(drivers) == 2
    assert [d.member for d in drivers] == ["M1", "M2"]


def test_null_member_becomes_unknown_label() -> None:
    run_sql = _make_run_sql(
        breakdowns={
            '"machine_code"': [
                {"member": None, "cur": 90.0, "prev": 10.0},
            ],
        },
        total=[{"cur": 90.0, "prev": 10.0}],
    )

    drivers = rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code",),
        run_sql=run_sql,
        **_PERIODS,
    )

    assert len(drivers) == 1
    assert drivers[0].member == UNKNOWN_MEMBER


def test_zero_total_change_yields_none_share_pct() -> None:
    # total cur == prev -> total_change == 0 -> share_pct is None for every driver,
    # even though individual members still moved.
    run_sql = _make_run_sql(
        breakdowns={
            '"machine_code"': [
                {"member": "M1", "cur": 70.0, "prev": 30.0},   # +40
                {"member": "M2", "cur": 30.0, "prev": 70.0},   # -40
            ],
        },
        total=[{"cur": 100.0, "prev": 100.0}],
    )

    drivers = rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code",),
        run_sql=run_sql,
        **_PERIODS,
    )

    assert len(drivers) == 2
    assert all(d.share_pct is None for d in drivers)


def test_member_with_no_signal_is_dropped() -> None:
    # M2 has current == previous == 0 -> dropped (no signal). M_NULL_AGG has NULL
    # aggregates (e.g. AVG over a member absent in both windows) -> also 0/0 -> dropped.
    run_sql = _make_run_sql(
        breakdowns={
            '"machine_code"': [
                {"member": "M1", "cur": 80.0, "prev": 20.0},   # +60, kept
                {"member": "M2", "cur": 0.0, "prev": 0.0},     # dropped
                {"member": "M_NULL_AGG", "cur": None, "prev": None},  # dropped
            ],
        },
        total=[{"cur": 80.0, "prev": 20.0}],
    )

    drivers = rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code",),
        run_sql=run_sql,
        **_PERIODS,
    )

    assert [d.member for d in drivers] == ["M1"]


def test_max_dimensions_limits_breakdown_queries() -> None:
    # Four candidate columns but max_dimensions=2 -> only the first two are queried.
    queried: list[str] = []

    def run_sql(sql: str) -> list[dict[str, Any]]:
        queried.append(sql)
        if "GROUP BY" not in sql:
            return [{"cur": 10.0, "prev": 0.0}]
        return [{"member": "x", "cur": 10.0, "prev": 0.0}]

    rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("c1", "c2", "c3", "c4"),
        run_sql=run_sql,
        max_dimensions=2,
        **_PERIODS,
    )

    breakdown_queries = [s for s in queried if "GROUP BY" in s]
    assert len(breakdown_queries) == 2
    assert any('GROUP BY "c1"' in s for s in breakdown_queries)
    assert any('GROUP BY "c2"' in s for s in breakdown_queries)
    assert not any('"c3"' in s for s in breakdown_queries)


def test_emitted_sql_is_portable() -> None:
    # Capture the SQL and assert it avoids DB-specific constructs and uses the
    # half-open [start, end) window with quoted identifiers + literals.
    captured: list[str] = []

    def run_sql(sql: str) -> list[dict[str, Any]]:
        captured.append(sql)
        if "GROUP BY" not in sql:
            return [{"cur": 5.0, "prev": 0.0}]
        return [{"member": "m", "cur": 5.0, "prev": 0.0}]

    rank_drivers(
        table="fact_production",
        value_column="output_qty",
        date_column="produced_at",
        group_columns=("machine_code",),
        run_sql=run_sql,
        **_PERIODS,
    )

    breakdown = next(s for s in captured if "GROUP BY" in s)
    # Portable: no DB-specific functions / casts.
    for forbidden in ("strftime", "date_trunc", "::", "EXTRACT"):
        assert forbidden not in breakdown
    # CASE-based conditional aggregation with the contract window.
    assert "CASE WHEN" in breakdown
    assert '"produced_at" >= \'2026-05-01\'' in breakdown
    assert '"produced_at" < \'2026-06-01\'' in breakdown
    # Double-quoted identifiers.
    assert '"output_qty"' in breakdown
    assert '"machine_code"' in breakdown
    assert '"fact_production"' in breakdown
