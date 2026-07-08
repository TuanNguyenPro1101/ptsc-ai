"""Regression tests for CTO brief: partial-import-must-fix-brief-2026-06-04.

M1: non-numeric values in measurement columns → table skipped + BLOCK issue, no 0-fill
M2: gross_margin_pct returns NULL (not 100%) when cogs=0
M3: planner coverage guard returns capability_gap for missing dim tables / cogs data
M5: fact line-level tables (fact_sales, fact_sales_order) not demoted for multi-line orders
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch


BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# ─── M1: numeric column validation ──────────────────────────────────────────


def test_m1_text_in_measurement_column_skips_table():
    """M1 AC: table with text value in a float column → BLOCK issue, no rows committed.

    Simulates AI mapper mapping 'nguyen_nhan_dung' (text) → 'downtime_minutes' (float).
    """
    from agents.excel_schema_import import _canonical_tables_from_plan, _is_numeric_string

    # Verify helper itself
    assert _is_numeric_string("123") is True
    assert _is_numeric_string("12.5") is True
    assert _is_numeric_string("1,500") is True
    assert _is_numeric_string("Mòn dao") is False
    assert _is_numeric_string("tooling") is False
    assert _is_numeric_string("") is False

    # Build minimal plan with fact_downtime sheet that has text in downtime_minutes
    plan = {
        "files": [
            {
                "file_sha256": "abc123",
                "file_name": "test.xlsx",
                "sheets": [
                    {
                        "source_sheet": "Sản Xuất T3",
                        "target_table": "fact_downtime",
                        "header_row_index": 1,
                        "row_count": 3,
                        "confidence": 0.91,
                        "column_mappings": [
                            {"source_column": "ma_su_co", "target_column": "downtime_id", "confidence": 0.9, "decision_status": "suggested", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "ma_may", "target_column": "machine_code", "confidence": 0.9, "decision_status": "suggested", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "ngay_sx", "target_column": "incident_date", "confidence": 0.9, "decision_status": "suggested", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            # Intentionally wrong mapping: text column → numeric column
                            {"source_column": "nguyen_nhan_dung", "target_column": "duration_minutes", "confidence": 0.3, "decision_status": "needs_confirmation", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                        ],
                        "candidate_target_tables": [],
                        "sample_rows": [],
                    }
                ],
            }
        ]
    }

    # Build source with actual row data containing text in the numeric column
    class FakeSource:
        sha256 = "abc123"
        file_name = "test.xlsx"
        file_size_bytes = 1000

    from pathlib import Path as _Path
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        xlsx_path = _Path(tmp) / "test.xlsx"
        xlsx_path.write_bytes(b"")  # empty placeholder; rows come via patched _rows_from_sheet

        fake_source = MagicMock()
        fake_source.sha256 = "abc123"
        fake_source.file_name = "test.xlsx"
        fake_source.file_size_bytes = 1000

        raw_rows = [
            {"ma_su_co": "DT001", "ma_may": "MC-CNC-01", "ngay_sx": "2026-03-01", "nguyen_nhan_dung": "Mòn dao"},
            {"ma_su_co": "DT002", "ma_may": "MC-CNC-01", "ngay_sx": "2026-03-02", "nguyen_nhan_dung": "Tooling"},
            {"ma_su_co": "DT003", "ma_may": "MC-PRESS-01", "ngay_sx": "2026-03-03", "nguyen_nhan_dung": "Electrical"},
        ]

        with patch("agents.excel_schema_import._rows_from_sheet", return_value=raw_rows):
            tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(
                plan, [fake_source], "mechanical_manufacturing"
            )

    # M1 AC: table must NOT be in committable, must be in skipped, BLOCK issue present
    assert "fact_downtime" not in committable_tables, "fact_downtime should be skipped — text in duration_minutes"
    assert "fact_downtime" not in tables, "fact_downtime rows must not be materialised"
    skipped = [s for s in skipped_tables if s["table"] == "fact_downtime"]
    assert skipped, "fact_downtime must appear in skipped_tables"
    assert skipped[0]["reason"] == "numeric_column_bad_values"

    block = [i for i in block_issues if i.get("code") == "numeric_column_mapping_error"]
    assert block, "BLOCK issue with code numeric_column_mapping_error must be present"


def test_m1_clean_numeric_data_commits_normally():
    """M1: table with clean numeric data (no text in float cols) commits as expected."""
    from agents.excel_schema_import import _canonical_tables_from_plan

    plan = {
        "files": [
            {
                "file_sha256": "def456",
                "file_name": "clean.xlsx",
                "sheets": [
                    {
                        "source_sheet": "Máy móc",
                        "target_table": "dim_machine",
                        "header_row_index": 1,
                        "row_count": 2,
                        "confidence": 0.95,
                        "column_mappings": [
                            {"source_column": "ma_may", "target_column": "machine_code", "confidence": 0.95, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "ten_may", "target_column": "machine_name", "confidence": 0.95, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "line", "target_column": "production_line", "confidence": 0.9, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                        ],
                        "candidate_target_tables": [],
                        "sample_rows": [],
                    }
                ],
            }
        ]
    }
    fake_source = MagicMock()
    fake_source.sha256 = "def456"
    raw_rows = [
        {"ma_may": "MC-CNC-01", "ten_may": "Máy CNC 1", "line": "LINE-A"},
        {"ma_may": "MC-PRESS-01", "ten_may": "Máy Dập 1", "line": "LINE-B"},
    ]
    with patch("agents.excel_schema_import._rows_from_sheet", return_value=raw_rows):
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(
            plan, [fake_source], "mechanical_manufacturing"
        )

    assert "dim_machine" in committable_tables
    assert "dim_machine" in tables
    assert len(tables["dim_machine"]) == 2
    # No numeric_column_mapping_error block
    assert not any(i.get("code") == "numeric_column_mapping_error" for i in block_issues)


# ─── M2: gross_margin_pct lock ───────────────────────────────────────────────


def test_m2_gross_margin_returns_null_when_no_cogs():
    """M2 AC: SQL CASE WHEN SUM(cogs)>0 THEN ... ELSE NULL END — returns NULL when cogs=0."""

    with tempfile.TemporaryDirectory() as tmp:
        db = sqlite3.connect(f"{tmp}/test.db")
        db.execute("""
            CREATE TABLE fact_sales (
                id INTEGER PRIMARY KEY,
                order_id TEXT,
                revenue REAL NOT NULL DEFAULT 0,
                cogs REAL NOT NULL DEFAULT 0,
                product_id INTEGER
            )
        """)
        # Insert rows with revenue but zero cogs (partial import without cost data)
        db.executemany(
            "INSERT INTO fact_sales (order_id, revenue, cogs) VALUES (?,?,?)",
            [("ORD001", 1000000, 0), ("ORD002", 2000000, 0)],
        )
        db.commit()

        # SQL that uses the M2 CASE guard
        sql = """
            SELECT
                CASE WHEN SUM(cogs) > 0
                     THEN ROUND(SUM(revenue - cogs) / NULLIF(SUM(revenue), 0) * 100, 1)
                     ELSE NULL
                END AS gross_margin_pct,
                ROUND(SUM(revenue), 0) AS revenue_net
            FROM fact_sales
        """
        row = db.execute(sql).fetchone()
        db.close()

    gross_margin_pct, revenue_net = row
    assert gross_margin_pct is None, (
        f"gross_margin_pct must be NULL when cogs=0, got {gross_margin_pct}"
    )
    assert revenue_net == 3000000.0


def test_m2_gross_margin_calculates_when_cogs_present():
    """M2: gross_margin_pct calculates correctly when cogs data is available."""

    with tempfile.TemporaryDirectory() as tmp:
        db = sqlite3.connect(f"{tmp}/test.db")
        db.execute("""
            CREATE TABLE fact_sales (
                id INTEGER PRIMARY KEY,
                order_id TEXT,
                revenue REAL NOT NULL DEFAULT 0,
                cogs REAL NOT NULL DEFAULT 0
            )
        """)
        db.executemany(
            "INSERT INTO fact_sales (order_id, revenue, cogs) VALUES (?,?,?)",
            [("ORD001", 1000000, 600000), ("ORD002", 2000000, 1200000)],
        )
        db.commit()

        sql = """
            SELECT
                CASE WHEN SUM(cogs) > 0
                     THEN ROUND(SUM(revenue - cogs) / NULLIF(SUM(revenue), 0) * 100, 1)
                     ELSE NULL
                END AS gross_margin_pct
            FROM fact_sales
        """
        row = db.execute(sql).fetchone()
        db.close()

    assert row[0] == 40.0, f"Expected 40.0% margin, got {row[0]}"


# ─── M3: planner coverage guard ──────────────────────────────────────────────


def _make_planner(dimensions=None, kpis=None, intent="generic"):
    """Build a minimal mock QueryPlan for coverage guard testing."""
    plan = MagicMock()
    plan.dimensions = dimensions or []
    plan.kpis = kpis or []
    plan.intent = intent
    plan.ranking_metric = ""
    plan.query_mode = "generic"
    plan.detail_level = ""
    plan.time_grain = "none"
    plan.coverage_profile = []
    return plan


def test_m3_no_gap_when_dim_product_has_rows():
    """M3 AC1: query with product_name dimension + fact_sales + dim_product all have rows → None (no gap)."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=["product_name"], kpis=["revenue"])
    with patch("sql_engine._coverage_table_has_rows", return_value=True):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "commerce_logistics")
    assert result is None


def test_m3_capability_gap_when_dim_product_missing():
    """M3 AC2: fact_sales has rows, dim_product empty → capability_gap (no SQL).

    Uses side_effect: fact_sales (anchor) returns True, dim_product returns False.
    """
    from sql_engine import _check_coverage_gap

    def _has_rows_side_effect(table_name: str, db_path: str, org_id: str) -> bool:
        return table_name != "dim_product"  # anchor (fact_sales) exists; dim_product missing

    planner = _make_planner(dimensions=["product_name"], kpis=["revenue"])
    with patch("sql_engine._coverage_table_has_rows", side_effect=_has_rows_side_effect):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "commerce_logistics")

    assert result is not None
    assert result["query_mode"] == "capability_gap"
    assert "danh mục sản phẩm" in result["capability_gap"]["message_vi"]
    serialized_gap = json.dumps(result["capability_gap"], ensure_ascii=False)
    assert "dim_product" not in serialized_gap
    assert "fact_" not in serialized_gap
    assert "dim_" not in serialized_gap
    # Must carry the full run_pipeline result shape, else the /api/query[/stream]
    # handlers raise KeyError on res["question"] / res["entity_resolutions"].
    for required_key in ("question", "sql", "columns", "rows", "entity_resolutions", "data_gap"):
        assert required_key in result, f"capability_gap result missing '{required_key}'"
    assert result["data_gap"]["missing_fields"]


def test_m3_no_gap_for_revenue_query_without_product_dimension():
    """M3 AC1: 'tổng doanh thu' (no product dimension) + fact_sales has rows → None."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=[], kpis=["revenue"])
    # fact_sales (anchor) has rows; no dim check needed for non-product query
    with patch("sql_engine._coverage_table_has_rows", return_value=True):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "commerce_logistics")
    assert result is None


def test_m3_capability_gap_for_margin_when_no_cogs():
    """M3 AC3: fact_sales has rows + gross_margin_pct KPI + no cogs data → capability_gap."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=[], kpis=["gross_margin_pct"])
    with patch("sql_engine._coverage_table_has_rows", return_value=True), \
         patch("sql_engine._coverage_cogs_has_data", return_value=False):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "commerce_logistics")

    assert result is not None
    assert result["query_mode"] == "capability_gap"
    assert "giá vốn" in result["capability_gap"]["message_vi"]


def test_m3_mechanical_otd_gap_when_actual_ship_date_missing():
    """Mechanical P0: OTD asks for actual_ship_date; missing data must short-circuit to capability_gap."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=["customer_name"], kpis=["otd_pct"])
    with patch("sql_engine._coverage_table_has_rows", return_value=True), \
         patch("sql_engine._coverage_where_has_rows", return_value=False):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "mechanical_manufacturing")

    assert result is not None
    assert result["query_mode"] == "capability_gap"
    assert result["data_gap"]["requested_metric"] == "otd_pct"
    assert "ngày giao thực tế" in result["capability_gap"]["message_vi"]


def test_m3_mechanical_defect_pareto_gap_when_reason_missing():
    """Mechanical P1a: defect Pareto must be blocked when defect_reason is absent."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=[], kpis=["defect_by_reason"])

    def _where_side_effect(table_name: str, predicate_sql: str, db_path: str, org_id: str) -> bool:
        if table_name == "fact_production_run" and "defect_reason" in predicate_sql:
            return False
        return True

    with patch("sql_engine._coverage_table_has_rows", return_value=True), \
         patch("sql_engine._coverage_where_has_rows", side_effect=_where_side_effect):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "mechanical_manufacturing")

    assert result is not None
    assert result["query_mode"] == "capability_gap"
    assert "nguyên nhân lỗi" in result["capability_gap"]["message_vi"]


def test_m3_mechanical_mtbf_gap_when_unplanned_downtime_missing():
    """Mechanical P1b: MTBF/MTTR need unplanned downtime evidence, not just production rows."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=["machine_name"], kpis=["mtbf_hours"])

    def _where_side_effect(table_name: str, predicate_sql: str, db_path: str, org_id: str) -> bool:
        if table_name == "fact_downtime":
            return False
        return True

    with patch("sql_engine._coverage_table_has_rows", return_value=True), \
         patch("sql_engine._coverage_where_has_rows", side_effect=_where_side_effect):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "mechanical_manufacturing")

    assert result is not None
    assert result["query_mode"] == "capability_gap"
    serialized_gap = json.dumps(result["capability_gap"], ensure_ascii=False)
    assert "fact_downtime" not in serialized_gap
    assert "fact_" not in serialized_gap
    assert "dim_" not in serialized_gap


def test_m3_heavy_industry_bypasses_guard():
    """M3: heavy_industry template bypasses coverage guard (own established path)."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=["product_name"], kpis=["revenue"])
    with patch("sql_engine._coverage_table_has_rows", return_value=False):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "heavy_industry")
    assert result is None


def test_m3_fail_open_on_exception():
    """M3: exception in coverage check returns None (pipeline must not be blocked)."""
    from sql_engine import _check_coverage_gap

    planner = _make_planner(dimensions=["product_name"], kpis=["revenue"])
    with patch("sql_engine._coverage_table_has_rows", side_effect=RuntimeError("DB down")):
        result = _check_coverage_gap(planner, "/tmp/test.db", "default", "commerce_logistics")
    assert result is None


# ─── M5: fact line-level PK ──────────────────────────────────────────────────


def test_m5_multi_line_order_not_demoted():
    """M5 AC: file with multiple lines sharing the same order_id (different SKU) →
    all lines imported, table NOT demoted for duplicate-key.
    """
    from agents.excel_schema_import import _canonical_tables_from_plan

    plan = {
        "files": [
            {
                "file_sha256": "multi123",
                "file_name": "sales.xlsx",
                "sheets": [
                    {
                        "source_sheet": "Sales",
                        "target_table": "fact_sales",
                        "header_row_index": 1,
                        "row_count": 3,
                        "confidence": 0.95,
                        "column_mappings": [
                            {"source_column": "order_id",   "target_column": "order_id",   "confidence": 0.99, "decision_status": "confirmed", "required": True,  "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "order_date", "target_column": "order_date", "confidence": 0.99, "decision_status": "confirmed", "required": True,  "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "qty",        "target_column": "qty",        "confidence": 0.99, "decision_status": "confirmed", "required": True,  "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "revenue",    "target_column": "revenue",    "confidence": 0.99, "decision_status": "confirmed", "required": False, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "cogs",       "target_column": "cogs",       "confidence": 0.99, "decision_status": "confirmed", "required": False, "transform_type": "direct", "candidate_target_columns": []},
                        ],
                        "candidate_target_tables": [],
                        "sample_rows": [],
                    }
                ],
            }
        ]
    }
    fake_source = MagicMock()
    fake_source.sha256 = "multi123"

    # Three rows: ORD001 appears twice (different SKU) — normal multi-line order
    raw_rows = [
        {"order_id": "ORD001", "qty": 5, "revenue": 500000, "cogs": 300000, "order_date": "2026-03-01"},
        {"order_id": "ORD001", "qty": 3, "revenue": 300000, "cogs": 180000, "order_date": "2026-03-01"},
        {"order_id": "ORD002", "qty": 7, "revenue": 700000, "cogs": 420000, "order_date": "2026-03-02"},
    ]
    with patch("agents.excel_schema_import._rows_from_sheet", return_value=raw_rows):
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(
            plan, [fake_source], "commerce_logistics"
        )

    # M5 AC: all 3 rows committed, no duplicate_business_key block
    assert "fact_sales" in committable_tables, "fact_sales must be committable"
    assert "fact_sales" in tables
    assert len(tables["fact_sales"]) == 3, (
        f"All 3 lines must be imported, got {len(tables['fact_sales'])}"
    )
    dup_blocks = [i for i in block_issues if i.get("code") == "duplicate_business_key_across_files"]
    assert not dup_blocks, "fact_sales must not be BLOCK-demoted for same-order_id multi-line"


def test_m5_dim_master_duplicate_still_blocks():
    """M5: dim tables with true duplicate business keys still BLOCK (integrity preserved)."""
    from agents.excel_schema_import import _canonical_tables_from_plan

    plan = {
        "files": [
            {
                "file_sha256": "dup123",
                "file_name": "product.xlsx",
                "sheets": [
                    {
                        "source_sheet": "Products",
                        "target_table": "dim_product",
                        "header_row_index": 1,
                        "row_count": 2,
                        "confidence": 0.98,
                        "column_mappings": [
                            {"source_column": "sku", "target_column": "sku", "confidence": 0.99, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "product_name", "target_column": "product_name", "confidence": 0.99, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "category", "target_column": "category", "confidence": 0.99, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "unit_cost", "target_column": "unit_cost", "confidence": 0.99, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                            {"source_column": "unit_price", "target_column": "unit_price", "confidence": 0.99, "decision_status": "confirmed", "required": True, "transform_type": "direct", "candidate_target_columns": []},
                        ],
                        "candidate_target_tables": [],
                        "sample_rows": [],
                    }
                ],
            }
        ]
    }
    fake_source = MagicMock()
    fake_source.sha256 = "dup123"

    # Two rows with the same SKU — true duplicate in a dim table
    raw_rows = [
        {"sku": "SKU-001", "product_name": "Sản phẩm A", "category": "finished_good", "unit_cost": 100000, "unit_price": 150000},
        {"sku": "SKU-001", "product_name": "Sản phẩm A v2", "category": "finished_good", "unit_cost": 110000, "unit_price": 160000},
    ]
    with patch("agents.excel_schema_import._rows_from_sheet", return_value=raw_rows):
        tables, block_issues, committable_tables, skipped_tables = _canonical_tables_from_plan(
            plan, [fake_source], "commerce_logistics"
        )

    assert "dim_product" not in committable_tables, "dim_product must be BLOCK-demoted for duplicate SKU"
    dup_blocks = [i for i in block_issues if i.get("code") == "duplicate_business_key_across_files"]
    assert dup_blocks, "duplicate_business_key BLOCK issue must be present for dim_product"


# ─── M3 integration: real DB (no mocks) + full result shape + mechanical anchor ──


def test_m3_integration_real_db_commerce_gap(tmp_path):
    """M3 integration (no mock of _coverage_table_has_rows): fact_sales has rows,
    dim_product empty → capability_gap built from the REAL sqlite coverage queries,
    and it carries the full run_pipeline result shape (no KeyError downstream)."""
    from sql_engine import _check_coverage_gap

    db = str(tmp_path / "cov.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE fact_sales (id INTEGER PRIMARY KEY, revenue REAL, cogs REAL, product_id INTEGER)")
    conn.execute("CREATE TABLE dim_product (product_id INTEGER PRIMARY KEY, product_name TEXT)")  # empty
    conn.executemany("INSERT INTO fact_sales (revenue, cogs) VALUES (?,?)", [(1000, 600), (2000, 1200)])
    conn.commit()
    conn.close()

    planner = _make_planner(dimensions=["product_name"], kpis=["revenue"])
    result = _check_coverage_gap(
        planner, db, "default", "commerce_logistics", question="top sản phẩm theo doanh thu",
    )
    assert result is not None
    assert result["query_mode"] == "capability_gap"
    serialized_gap = json.dumps(result["capability_gap"], ensure_ascii=False)
    assert "dim_product" not in serialized_gap
    assert "fact_" not in serialized_gap
    assert "dim_" not in serialized_gap
    assert result["question"] == "top sản phẩm theo doanh thu"
    for required_key in ("sql", "columns", "rows", "entity_resolutions", "data_gap"):
        assert required_key in result


def test_m3_integration_mechanical_anchor_spans_sales_order(tmp_path):
    """M3 I2: the mechanical anchor must span fact_sales_order, not just
    fact_production_run. With production empty but sales present (cogs all-zero) +
    a margin KPI → the guard still fires (giá vốn gap). Pre-fix the anchor only
    checked fact_production_run, returned None, and the question fell through."""
    from sql_engine import _check_coverage_gap

    db = str(tmp_path / "mech.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE fact_production_run (id INTEGER PRIMARY KEY, planned_qty REAL)")  # empty
    conn.execute("CREATE TABLE fact_sales_order (id INTEGER PRIMARY KEY, revenue REAL, cogs REAL)")
    conn.executemany("INSERT INTO fact_sales_order (revenue, cogs) VALUES (?,?)", [(1000, 0), (2000, 0)])
    conn.commit()
    conn.close()

    planner = _make_planner(dimensions=[], kpis=["gross_margin_pct"])
    result = _check_coverage_gap(
        planner, db, "default", "mechanical_manufacturing", question="biên lợi nhuận",
    )
    assert result is not None, "anchor must treat fact_sales_order as non-empty for mechanical"
    assert result["query_mode"] == "capability_gap"
    assert "giá vốn" in result["capability_gap"]["message_vi"]


def test_m3_capability_gap_surfaces_through_query_stream(monkeypatch, tmp_path):
    """M3 (brief AC): a capability_gap from the shared pipeline must reach the client
    through /api/query/stream WITHOUT crashing the response builder.

    The stream handler reads res["question"]/res["entity_resolutions"] by subscript —
    a partial gap dict raises KeyError → 500. This guards the full-shape contract +
    the stream wiring (the same class of bug as the web-search streaming regression).
    """
    import main
    from fastapi.testclient import TestClient
    from schemas import RequestIntentDecision
    from sql_engine import _build_capability_gap_response

    gap = _build_capability_gap_response(
        question="top sản phẩm theo doanh thu",
        planner=None,
        entities=None,
        missing_labels=["danh mục sản phẩm"],
        missing_tables=["dim_product"],
    )

    def fake_classify(question, template_slug=None):
        return RequestIntentDecision(
            request_intent="analytics_query", confidence=0.9, reason="t",
            blocked=False, suggested_questions=[],
        )

    async def fake_pipeline(question, db_path, followup_context, access_context):
        return gap

    async def fake_postprocess(**kwargs):
        return None, []

    original_db = main.DB_PATH
    original_settings_db = main.settings.DB_PATH
    original_app_key = main.settings.APP_API_KEY
    original_api_key = main.settings.OPENAI_API_KEY
    main.DB_PATH = str(tmp_path / "capgap.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.APP_API_KEY = "local-secret"
    main.settings.OPENAI_API_KEY = "sk-test-key"

    monkeypatch.setattr(main, "classify_request_intent", fake_classify)
    monkeypatch.setattr(main, "_run_pipeline_with_access", fake_pipeline)
    monkeypatch.setattr(main, "_resolve_postprocess_results", fake_postprocess)

    headers = {
        "X-App-Key": "local-secret",
        str(main.settings.AUTH_USER_HEADER or "X-App-User"): "owner@example.com",
        str(main.settings.AUTH_ROLE_HEADER or "X-App-Role"): "Admin",
        str(main.settings.AUTH_ORG_HEADER or "X-App-Org-Id"): "capgap-org",
    }
    try:
        with TestClient(main.app) as client:
            create_res = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "owner@example.com", "email": "owner@example.com",
                    "org_name": "CapGap Org", "org_id": "capgap-org",
                    "industry": "commerce_logistics", "role": "admin", "plan": "growth",
                },
            )
            assert create_res.status_code == 200, create_res.text

            response = client.post(
                "/api/query/stream",
                headers=headers,
                json={"question": "top sản phẩm theo doanh thu", "session_id": "capgap_stream_1"},
            )
            # The decisive assertion: no KeyError/500 — the gap is surfaced, not crashed.
            assert response.status_code == 200, response.text
            # And the gap message reaches the client (rendered via data_gap insight).
            assert "danh mục sản phẩm" in response.text
    finally:
        main.DB_PATH = original_db
        main.settings.DB_PATH = original_settings_db
        main.settings.APP_API_KEY = original_app_key
        main.settings.OPENAI_API_KEY = original_api_key
