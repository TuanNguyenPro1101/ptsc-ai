# C1 Smoke — 2026-06-10

## Build
- npm run build: exit 0

## Tests
- npm run test:run: 14 new ChartView tests + existing suite
- ChartView.test.tsx: 14 tests (chart types, empty/loading/error states, default props)

## Changes summary
- ChartView.tsx: CustomTooltip (colored dot + series label + formatMetricValue formatted value),
  entrance animations (Bar 600ms ease-out, Line/Area 700ms, Pie 500ms animationBegin=0),
  area gradient fills (linearGradient per series, opacity 0.25→0.03), loading/empty/error
  states (ChartSpinner/ChartEmpty/ChartError sub-components), axis refinements (XAxis padding
  left/right 10, YAxis width=56 fixed, CartesianGrid strokeDasharray 3 3), fade-in on mount,
  responsive compact mode preserved. All chart colors use CSS variables.
- ChartView.test.tsx: 14 new vitest tests

## Schema check
- ChartConfig unchanged: no schemas.py change, no generate_chart_configs change
- isLoading and error props are optional with defaults (false / null) — all existing call
  sites work without modification

## Issues
- jsdom emits harmless "The tag <defs> is unrecognized" warnings during area chart tests
  (SVG inside mock div context) — not failures, expected in jsdom environment
