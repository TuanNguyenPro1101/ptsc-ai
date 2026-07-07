"""C2 (Phase 2) chart drill-down tests.

Covers: drill-question synthesis, the flag gate, guarded-pipeline delegation
with focus scoping (not a client-side slice), lineage recording, fail-open on
pipeline error, and the drillable-marking post-process.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from chart_drill import _synthesise_drill_question, execute_drill
from config import settings


def _run_drill(**overrides):
    kwargs = dict(
        parent_query_id="p1",
        parent_question="Doanh thu theo đơn vị",
        dimension="business_unit",
        value="Offshore",
        date_from=None,
        date_to=None,
        target_grain=None,
        db_path=":memory:",
        access_context={"org_id": "o1"},
        session_id="s1",
    )
    kwargs.update(overrides)
    return asyncio.run(execute_drill(**kwargs))


def test_synthesise_point_drill_question():
    q = _synthesise_drill_question("Top 5 dự án theo doanh thu", "business_unit", "Offshore", None, None, None)
    assert "Offshore" in q
    assert "đơn vị kinh doanh" in q  # VN dimension label


def test_synthesise_brush_question_carries_date_range():
    q = _synthesise_drill_question("Doanh thu theo tháng", "month", None, "2024-01", "2024-06", "month")
    assert "2024-01" in q and "2024-06" in q


def test_execute_drill_flag_off_is_inert(monkeypatch):
    monkeypatch.setattr(settings, "CHART_DRILL_ENABLED", False)
    res = _run_drill()
    assert res["error"].startswith("CHART_DRILL_ENABLED")
    assert res["rows"] == []


def test_execute_drill_delegates_with_focus_scope_and_records_lineage(monkeypatch):
    monkeypatch.setattr(settings, "CHART_DRILL_ENABLED", True)
    captured: dict = {}

    async def fake_pipeline(*, question, db_path, conversation_context, access_context):
        captured["question"] = question
        captured["ctx"] = conversation_context or {}
        return {
            "sql": "SELECT 1 AS v",
            "columns": ["v"],
            "rows": [{"v": 1}],
            "ast_enforced": True,
            "self_verify_passed": True,
        }

    class _Art:
        id = "art_1"

    monkeypatch.setattr("sql_engine.run_pipeline", fake_pipeline)
    monkeypatch.setattr("artifact_store.create_artifact", lambda **kw: _Art())

    res = _run_drill()

    # Guarded query at finer grain — scoped to the clicked value, NOT a client slice
    assert captured["ctx"].get("focus_dimension") == "business_unit"
    assert captured["ctx"].get("focus_values") == ["Offshore"]
    assert "Offshore" in captured["question"]
    assert res["sql"] == "SELECT 1 AS v"
    assert res["rows"] == [{"v": 1}]
    assert res["ast_enforced"] is True
    # Lineage recorded
    assert res["lineage"]["artifact_id"] == "art_1"
    assert res["lineage"]["parent_query_id"] == "p1"


def test_execute_drill_is_fail_open_on_pipeline_error(monkeypatch):
    monkeypatch.setattr(settings, "CHART_DRILL_ENABLED", True)

    async def boom(**kwargs):
        raise RuntimeError("pipeline exploded")

    monkeypatch.setattr("sql_engine.run_pipeline", boom)
    res = _run_drill()
    assert "pipeline exploded" in res["error"]
    assert res["rows"] == []  # degrades, never raises


def test_apply_drillable_marks_bar_pie_only_when_enabled(monkeypatch):
    import insight
    from schemas import ChartConfig

    def _bar():
        return ChartConfig(type="bar", x_key="business_unit", y_keys=["revenue"], title="t", description="", colors=[])

    def _line():
        return ChartConfig(type="line", x_key="month", y_keys=["revenue"], title="t", description="", colors=[])

    # Flag off → pure no-op (charts behave exactly as before)
    monkeypatch.setattr(insight.settings, "CHART_DRILL_ENABLED", False)
    out = insight._apply_drillable([_bar(), _line()])
    assert out[0].drillable is False and out[1].drillable is False
    assert out[0].brushable is False and out[1].brushable is False

    # Flag on → bar/pie become point-drillable; line/area become brushable (range
    # re-query) — never point-drillable on a continuous axis. drill_dim = x_key.
    monkeypatch.setattr(insight.settings, "CHART_DRILL_ENABLED", True)
    out2 = insight._apply_drillable([_bar(), _line()])
    assert out2[0].drillable is True and out2[0].brushable is False and out2[0].drill_dim == "business_unit"
    assert out2[1].drillable is False and out2[1].brushable is True and out2[1].drill_dim == "month"


def test_dim_label_maps_column_dimensions():
    """The drill modal must show VN labels, not raw field names. Column dims
    arrive as customer_name/product_name/asset_id — strip _name/_id and map."""
    from chart_drill import _dim_label

    assert _dim_label("customer_name") == "khách hàng"
    assert _dim_label("product_name") == "sản phẩm"
    assert _dim_label("machine_name") == "máy móc"
    assert _dim_label("asset_name") == "thiết bị"
    assert _dim_label("asset_id") == "thiết bị"
    assert _dim_label("business_unit") == "đơn vị kinh doanh"  # existing still works
    # unknown dimension falls back to the raw name (no crash, no empty label)
    assert _dim_label("weird_unmapped_dim") == "weird_unmapped_dim"


def test_x_is_time_axis_detection():
    """A time-trend x-axis must be detected so it renders line (→ brushable),
    not bar. The deterministic trend builders alias the bucket `period`; LLM
    paths emit date-shaped values. Categorical/code columns must NOT be flagged."""
    import insight

    # name token (every deterministic trend builder aliases the bucket `period`)
    assert insight._x_is_time_axis("period", [{"period": "2026-03"}, {"period": "2026-04"}])
    # value-shape: month / day / quarter buckets even when the column is aliased oddly
    assert insight._x_is_time_axis("bucket", [{"bucket": "2026-03"}, {"bucket": "2026-04"}])
    assert insight._x_is_time_axis("d", [{"d": "2026-05-01"}, {"d": "2026-05-02"}])
    assert insight._x_is_time_axis("p", [{"p": "2026-Q1"}, {"p": "2026-Q2"}])
    # negatives — must not flag categorical names or 4-digit codes (no dash form)
    assert not insight._x_is_time_axis("customer_name", [{"customer_name": "Samsung"}, {"customer_name": "LG"}])
    assert not insight._x_is_time_axis("product_code", [{"product_code": "1234"}, {"product_code": "5678"}])
    assert not insight._x_is_time_axis("sku", [{"sku": "2012"}, {"sku": "2013"}])


def test_fallback_trend_period_renders_brushable_line(monkeypatch):
    """End-to-end brush demonstrability (dev's blocker): a multi-row monthly
    trend whose bucket column is aliased `period` must produce a line chart that
    _apply_drillable marks brushable=true — previously it rendered as bar and the
    brush interaction never appeared."""
    import insight
    from schemas import ChartConfig  # noqa: F401

    monkeypatch.setattr(insight.settings, "CHART_DRILL_ENABLED", True)

    rows = [
        {"period": "2026-01", "revenue": 100},
        {"period": "2026-02", "revenue": 120},
        {"period": "2026-03", "revenue": 150},
    ]
    charts = insight._apply_drillable(
        insight._fallback_chart_configs("Xu hướng doanh thu theo tháng", rows, ["period", "revenue"], {})
    )
    assert charts, "a trend must produce at least one chart"
    primary = charts[0]
    assert primary.type == "line"  # time axis → line, not bar
    assert primary.brushable is True and primary.drillable is False
    assert primary.drill_dim == "period"


def test_revenue_ranking_chart_does_not_coplot_order_count():
    """Prod blocker: "top khách hàng theo doanh thu" charted a combo of
    sales_revenue (currency) + order_count (count) on one axis, which renders as
    an order-count chart at a different scale. Only same-unit-family metrics may
    share an axis — the count secondary is dropped."""
    import insight

    rows = [
        {"customer_name": "Samsung", "channel": "B2B", "sales_revenue": 337, "order_count": 12},
        {"customer_name": "LG", "channel": "B2B", "sales_revenue": 210, "order_count": 20},
    ]
    charts = insight._fallback_chart_configs(
        "Top 5 khách hàng theo doanh thu", rows,
        ["customer_name", "channel", "sales_revenue", "order_count"], {},
    )
    assert charts, "a ranking must still produce charts"
    assert all("order_count" not in (c.y_keys or []) for c in charts)  # never co-plotted
    assert charts[0].y_keys == ["sales_revenue"]  # primary is the question metric


def test_single_row_aggregate_insight_is_total_not_ranking():
    """Prod blocker: "Tổng doanh thu" returns a single aggregate row, but the
    insight phrased it as "<value> đang dẫn đầu" (treating the SUM value as an
    entity) and charted x=sales_revenue y=sales_revenue. A single-row no-dimension
    result must read as a total and produce NO chart."""
    import insight

    rows = [{"sales_revenue": 839084600, "gross_profit": 210000000, "order_count": 36}]
    columns = ["sales_revenue", "gross_profit", "order_count"]

    payload = insight.build_deterministic_insight_payload(
        "Tổng doanh thu hiện tại là bao nhiêu?", rows, columns, ["fact_sales_order"]
    )
    assert "đang dẫn đầu" not in payload.summary  # not a ranking
    assert "hiện tại là" in payload.summary  # reads as a total
    assert payload.actions == []  # no per-entity actions

    charts = insight._fallback_chart_configs(
        "Tổng doanh thu hiện tại là bao nhiêu?", rows, columns, {}
    )
    assert charts == []  # a single aggregate point is not chartable


def test_fallback_chart_prefers_revenue_metric_for_revenue_ranking():
    import insight

    rows = [
        {"customer_name": "Samsung Supplier Center", "order_count": 13, "sales_revenue": 337_450_000},
        {"customer_name": "Honda VN Vendor Hub", "order_count": 9, "sales_revenue": 185_580_000},
    ]

    charts = insight._fallback_chart_configs(
        "Top 5 khách hàng theo doanh thu",
        rows,
        ["customer_name", "order_count", "sales_revenue"],
        {"customer_name": "tên khách hàng", "order_count": "số đơn hàng", "sales_revenue": "doanh thu bán hàng"},
    )

    assert charts
    assert charts[0].y_keys == ["sales_revenue"]


def test_oee_label_is_not_duplicated_in_deterministic_insight() -> None:
    import insight

    payload = insight.build_deterministic_insight_payload(
        "OEE theo ngày trong tháng 5/2026",
        [{"period": "2026-05-01", "oee": 0.51}, {"period": "2026-05-02", "oee": 0.57}],
        ["period", "oee"],
        ["fact_production_run"],
    )
    rendered = " ".join([payload.summary, *payload.trends, *payload.causes])

    assert "OEE (hiệu suất thiết bị) (hiệu suất thiết bị)" not in rendered
    assert "OEE (hiệu suất thiết bị)" in rendered


def test_day_grain_fallback_chart_renders_brushable_line(monkeypatch):
    import insight

    monkeypatch.setattr(insight.settings, "CHART_DRILL_ENABLED", True)

    rows = [
        {"run_day": "2026-05-01", "oee": 0.52},
        {"run_day": "2026-05-02", "oee": 0.59},
        {"run_day": "2026-05-03", "oee": 0.55},
    ]
    charts = insight._apply_drillable(
        insight._fallback_chart_configs("OEE theo ngày trong tháng 5/2026", rows, ["run_day", "oee"], {})
    )

    assert charts
    assert charts[0].type == "line"
    assert charts[0].brushable is True


# --- Real-function regression guards (NO _has_declared_metric_unit monkeypatch) ---
# The prod E2E re-test (2026-06-13) found "OEE theo ngày" rendered no chart and
# "top khách hàng theo doanh thu" charted order_count — yet the tests above passed.
# Root cause: those tests stub `_has_declared_metric_unit` to True, masking that the
# REAL function returned False for sales_revenue / oee / downtime_hours (it gated on
# narrow exact-match sets, disagreeing with metric_family_for_column). These guards
# exercise the real function so the masking can't recur.


def test_has_declared_metric_unit_matches_family_classifier():
    import insight

    for col in ("sales_revenue", "product_sales_revenue", "oee", "downtime_hours",
                "gross_margin_pct", "run_count", "order_count"):
        assert insight._has_declared_metric_unit(col) is True, col
    # identifiers / text stay non-chartable
    for col in ("customer_id", "machine_code", "order_id", "unit_price", "order_type_code"):
        assert insight._has_declared_metric_unit(col) is False, col


def test_fallback_chart_prefers_label_dimension_over_id_column():
    import insight

    rows = [
        {"machine_id": "MC-001", "machine_name": "Makino V33 CNC Mill", "oee": 0.87},
        {"machine_id": "MC-002", "machine_name": "AIDA NC1 Press 110T", "oee": 0.79},
    ]
    charts = insight._fallback_chart_configs(
        "OEE theo máy", rows, ["machine_id", "machine_name", "oee"], {}
    )

    assert charts
    assert charts[0].x_key == "machine_name"


def test_metric_unit_gate_covers_sibling_builder_columns():
    """Audit follow-up (same bug class as câu 3/4): builder aliases that the
    family classifier was misreading. Currency-amount columns must be currency
    (fixes chart-drop AND raw-number formatting); inventory/total counts must be
    chartable; identifiers stay out even when their name contains a measure token
    (order_id contains 'order')."""
    import insight
    from units import metric_family_for_column

    # money columns the classifier missed (no revenue/cost/value token) → currency
    for col in ("outstanding_amount", "total_cogs", "total_commission"):
        assert metric_family_for_column(col) == "currency_vnd", col
        assert insight._has_declared_metric_unit(col) is True, col
    # real count measures dropped before (qty_ prefix / total_ aggregates)
    for col in ("qty_on_hand", "qty_wip", "total_units", "total_bookings", "total_deliveries"):
        assert insight._has_declared_metric_unit(col) is True, col
    # identifiers must stay rejected despite a measure substring in the name
    for col in ("order_id", "line_id", "reason_code"):
        assert insight._has_declared_metric_unit(col) is False, col
    # genuinely-unknown numeric still rejected
    assert insight._has_declared_metric_unit("mystery_metric") is False


def test_oee_by_day_produces_chart_with_real_unit_gate(monkeypatch):
    """Câu 3 prod blocker: OEE-by-day rendered NO chart because the real
    _has_declared_metric_unit dropped `oee` → numeric_cols empty → []."""
    import insight

    monkeypatch.setattr(insight.settings, "CHART_DRILL_ENABLED", True)
    rows = [{"period": f"2026-05-{d:02d}", "oee": round(0.50 + 0.004 * d, 3)} for d in range(1, 20)]
    charts = insight._apply_drillable(
        insight._fallback_chart_configs("OEE theo ngày trong tháng gần nhất", rows, ["period", "oee"], {})
    )
    assert charts, "OEE-by-day must produce a chart"
    assert charts[0].type == "line" and charts[0].y_keys == ["oee"]
    assert charts[0].brushable is True


def test_revenue_ranking_picks_revenue_with_real_unit_gate():
    """Câu 4 prod blocker: real gate dropped sales_revenue, leaving only
    order_count → chart plotted order_count despite "...theo doanh thu"."""
    import insight

    rows = [
        {"customer_name": "Samsung Supplier Center", "sales_revenue": 337_450_000, "order_count": 13},
        {"customer_name": "Honda VN Vendor Hub", "sales_revenue": 250_000_000, "order_count": 9},
    ]
    charts = insight._fallback_chart_configs(
        "Top 5 khách hàng theo doanh thu", rows,
        ["customer_name", "sales_revenue", "order_count"], {},
    )
    assert charts
    assert charts[0].y_keys == ["sales_revenue"]  # the question metric, not order_count
    assert all("order_count" not in (c.y_keys or []) for c in charts)


def test_delivery_risk_insight_ranks_downtime_not_revenue():
    """Câu 5 prod blocker: the question mentions "doanh thu SKU" but asks to reduce
    delivery RISK → the insight must rank by downtime (matching the fusion headline),
    not lead with revenue/Makino which contradicts the SQL-authority conclusion."""
    import insight

    q = ("Dựa trên dữ liệu doanh thu SKU và SOP bảo trì CNC, ORCA nên ưu tiên kiểm soát "
         "sản phẩm/máy nào nếu muốn giảm rủi ro giao hàng?")
    rows = [
        {"machine_name": "Makino V33 CNC Mill", "sales_revenue": 136_604_434, "downtime_hours": 5.83, "run_count": 11},
        {"machine_name": "AIDA NC1 Press 110T", "sales_revenue": 86_536_845, "downtime_hours": 19.05, "run_count": 38},
        {"machine_name": "Haas ST-20 CNC Lathe", "sales_revenue": 123_192_362, "downtime_hours": 2.2, "run_count": 10},
    ]
    cols = ["machine_name", "sales_revenue", "downtime_hours", "run_count"]
    payload = insight.build_deterministic_insight_payload(q, rows, cols, ["fact_sales_order", "dim_machine"])
    blob = " ".join([payload.summary, *payload.trends, *payload.causes])
    assert "AIDA NC1 Press 110T" in payload.summary  # ranked by the risk driver
    assert "dừng máy" in payload.summary  # downtime, not "doanh thu"
    assert "Makino" not in blob  # no revenue-leader contradiction


def test_drill_endpoint_parses_body_and_gates_on_flag(monkeypatch):
    """Flag-off → 404, which proves the request body model actually parses.
    (A broken/unresolved annotation on the route would 422 here instead — this
    is the regression guard for that class of bug.)"""
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main.settings, "CHART_DRILL_ENABLED", False)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)

    with TestClient(main.app) as client:
        res = client.post(
            "/api/query/drill",
            json={
                "parent_query_id": "p1",
                "parent_question": "Doanh thu theo đơn vị",
                "session_id": "s1",
                "dimension": "business_unit",
                "value": "Offshore",
            },
        )
    assert res.status_code == 404  # body parsed + flag gate fired (not 422)


def test_drill_endpoint_flag_on_runs_guard_preamble_without_crashing(monkeypatch):
    """Flag-ON path: the endpoint's guard preamble (_build_access_context [async],
    _check_rate_limit(req, client_ip, user_id=…), _enforce_trial_query_access [sync
    via to_thread], _resolve_postprocess_results) must run against the REAL helper
    signatures — a regression guard for the stale-API calls that 500'd it live
    (the flag-OFF test above never reached the preamble). execute_drill is mocked
    so no DB/LLM is needed; an empty _pipeline_result skips postprocess."""
    import chart_drill
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main.settings, "CHART_DRILL_ENABLED", True)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "RATE_LIMIT_ENABLED", False)

    async def fake_execute_drill(**kwargs):
        return {
            "query_id": "drill_x", "drill_question": "Phân tích chi tiết cho X",
            "sql": "SELECT 1 AS v", "columns": ["v"], "column_labels": {}, "rows": [{"v": 1}],
            "charts": [], "insight": None, "latency_ms": 1,
            "lineage": {"parent_query_id": "p1", "drill_dimension": "customer_name",
                        "drill_value": "X", "date_from": None, "date_to": None,
                        "target_grain": None, "artifact_id": None},
            "abstained": False, "abstain_message": None, "self_verify_passed": None,
            "ast_enforced": False, "cached": False,
            "_pipeline_result": {},  # empty → endpoint skips postprocess (no DB/LLM)
        }

    monkeypatch.setattr(chart_drill, "execute_drill", fake_execute_drill)

    with TestClient(main.app) as client:
        res = client.post(
            "/api/query/drill",
            json={
                "parent_query_id": "p1",
                "parent_question": "Top khách hàng theo doanh thu",
                "session_id": "s1",
                "dimension": "customer_name",
                "value": "X",
            },
        )
    assert res.status_code == 200, res.text  # preamble ran clean (not 500)
    body = res.json()
    assert body["sql"] == "SELECT 1 AS v"
    assert body["lineage"]["parent_query_id"] == "p1"


def test_drill_endpoint_abstains_when_parent_dataset_version_is_stale(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main.settings, "CHART_DRILL_ENABLED", True)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(
        "sql_engine.resolve_dataset_cache_state",
        lambda _access_context: ({"dataset_version": "batch-current"}, True),
    )

    with TestClient(main.app) as client:
        res = client.post(
            "/api/query/drill",
            json={
                "parent_query_id": "p1",
                "parent_question": "Top khách hàng theo doanh thu",
                "parent_dataset_version": "batch-old",
                "session_id": "s1",
                "dimension": "customer_name",
                "value": "ACME",
            },
        )

    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["abstained"] is True
    assert "phiên dữ liệu cũ" in payload["abstain_message"].lower()
    assert payload["rows"] == []


def test_drill_response_carries_unit_metadata_so_ratio_is_not_a_count(monkeypatch):
    """T0-1 regression: the drill ChartDrillResponse must carry unit_metadata
    (parity with the main result panel) so the modal's ChartView formats OEE as a
    ratio, not a bare count. Before the fix, DrillResultModal got no unitMetadata
    and ChartView fell back to name-regex heuristics → OEE 0.87 rendered as `1`."""
    import chart_drill
    import main
    from fastapi.testclient import TestClient

    monkeypatch.setattr(main.settings, "CHART_DRILL_ENABLED", True)
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setattr(main.settings, "AUTH_ENABLED", False)
    monkeypatch.setattr(main.settings, "RATE_LIMIT_ENABLED", False)

    async def fake_execute_drill(**kwargs):
        # A mechanical OEE-by-machine drill result. _pipeline_result empty → the
        # endpoint skips postprocess, so unit_metadata must come from the response
        # assembly itself (build_unit_metadata over rows/columns), not postprocess.
        return {
            "query_id": "drill_oee", "drill_question": "OEE theo máy",
            "sql": "SELECT machine_name, oee FROM v WHERE 1=1", "columns": ["machine_name", "oee"],
            "column_labels": {}, "rows": [{"machine_name": "AIDA", "oee": 0.87}],
            "charts": [], "insight": None, "latency_ms": 1,
            "lineage": {"parent_query_id": "p1", "drill_dimension": "machine_name",
                        "drill_value": "AIDA", "date_from": None, "date_to": None,
                        "target_grain": None, "artifact_id": None},
            "abstained": False, "abstain_message": None, "self_verify_passed": None,
            "ast_enforced": False, "cached": False,
            "_pipeline_result": {},
        }

    monkeypatch.setattr(chart_drill, "execute_drill", fake_execute_drill)

    with TestClient(main.app) as client:
        res = client.post(
            "/api/query/drill",
            json={"parent_query_id": "p1", "parent_question": "OEE theo máy",
                  "session_id": "s1", "dimension": "machine_name", "value": "AIDA"},
        )
    assert res.status_code == 200, res.text
    unit_meta = res.json().get("unit_metadata") or {}
    assert "oee" in unit_meta, "drill response dropped unit_metadata for the OEE column"
    assert unit_meta["oee"]["family"] in {"ratio", "percentage"}, (
        f"OEE must be a ratio/percentage, not {unit_meta['oee']['family']!r}"
    )


def test_drill_resolves_template_from_access_context_not_ambient(monkeypatch):
    """Prod blocker (#6/#7): drilling a customer bar on a mechanical tenant
    returned heavy_industry columns (project_count/contract_count/project_value)
    because get_current_org_template() fell back to "heavy_industry" — the
    drill's pipeline ran without the drill's own org in request-context scope.

    This proves the fix: execute_drill must re-assert the org from its resolved
    access_context, so the template resolves to mechanical_manufacturing even
    when the AMBIENT request context is a stale/default heavy_industry state.
    Before the fix the captured template would be "heavy_industry".
    """
    import chart_drill
    import metric_registry
    from request_context import RequestContext, request_context_scope

    monkeypatch.setattr(settings, "CHART_DRILL_ENABLED", True)

    MECH_ORG = "org-mech-123"
    captured: dict = {}

    async def fake_pipeline(*, question, db_path, conversation_context, access_context):
        # Record the template resolution *inside* the pipeline call — this is the
        # exact moment the heavy builder gate reads get_current_org_template().
        captured["template"] = metric_registry.get_current_org_template()
        return {"sql": "SELECT 1", "columns": ["customer_name", "sales_revenue"], "rows": []}

    # Org-id → industry: the mechanical tenant is mechanical; "default" is heavy.
    def fake_get_org(org_id=None, *, include_trial_count=True):
        if org_id == MECH_ORG:
            return {"id": MECH_ORG, "industry": "mechanical_manufacturing"}
        return {"id": "default", "industry": "heavy_industry"}

    monkeypatch.setattr("sql_engine.run_pipeline", fake_pipeline)
    monkeypatch.setattr("org_store.get_org", fake_get_org)
    monkeypatch.setattr("artifact_store.create_artifact", lambda **kw: type("A", (), {"id": "art_x"})())

    # AMBIENT context is the stale/default heavy state (what the gap exposed).
    with request_context_scope(RequestContext(org_id="default")):
        # Sanity: ambient really does resolve to heavy before the drill scopes.
        assert metric_registry.get_current_org_template() == "heavy_industry"
        asyncio.run(
            chart_drill.execute_drill(
                parent_query_id="p1",
                parent_question="Top 5 khách hàng theo doanh thu",
                dimension="customer_name",
                value="ACME",
                date_from=None,
                date_to=None,
                target_grain=None,
                db_path=":memory:",
                access_context={"org_id": MECH_ORG, "user_id": "u", "role": "admin"},
                session_id="s1",
            )
        )

    assert captured["template"] == "mechanical_manufacturing"  # not heavy_industry
