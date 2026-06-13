# Batch 2 smoke note — 2026-06-13

Branch: sprint/drill-polish-2026-06-13

## Changes

**C2 — OEE brush drill label fix:**
- Added `parent_metric` / `parent_metric_label` fields to `ChartDrillRequest` and `ChartDrillResponse` (schemas.py).
- `ChartView.tsx` now passes primary y_key + Vietnamese label through `onDrillClick` / `onBrushDrill` callbacks.
- `AppShell.tsx` forwards them to `drillChart()`.
- `chart_drill.py`: `_synthesise_drill_question` uses `parent_metric_label` to build an explicit question for brush drills ("Xu hướng OEE (hiệu suất thiết bị) theo ngày từ …") so the planner gets a clear metric signal instead of defaulting to revenue.
- `DrillResultModal.tsx`: brush context chip now shows parent metric label + date range.

**C3 — Heavy labels in mechanical customer drill:**
- Added B8 `_mechanical_drill_by_customer` builder in `planner_sql_nonheavy.py`.
- Fires when `conversation_context.drill == True` and `focus_dimension == "customer_name"`.
- Returns mechanical columns (`customer_name`, `channel`, `sales_revenue`, `order_count`) — bypasses LLM fallthrough that was generating heavy-industry columns.
- Registered first in the mechanical dispatch (before B7).

**C3-minor / L — Unformatted drill table values:**
- `DrillResultModal.tsx`: added `formatDrillCell(col, value)` helper.
- Currency columns → VND format (tỷ/tr); ratio/pct → %; counts → grouped integer.
- Applied to every table cell in the drill modal (desktop and mobile).

**Column labels fallback:**
- `routers/query.py` drill route now calls `field_labels(columns)` when pipeline returns empty `column_labels`.

**Cache bump:** v76-drill-polish (drill labels/answer changed).

## Gates

- ruff: 0 errors
- pytest tests/backend: 1612 passed, 33 skipped
- npm run build: success
- npm run test:run: 176 passed
- verify_demo_9q_local.py: 9/9
- check_schema_sync.py --all: clean

## NOT verified live (requires imported mechanical tenant data)
- C2: OEE brush drill actual label in prod — needs CHART_DRILL_ENABLED=true + mechanical tenant with OEE data
- C3: customer click modal on mechanical tenant — needs same env
- C3-minor: mobile layout — not verified (no mobile viewport test)

STATUS: READY for CTO gate.
