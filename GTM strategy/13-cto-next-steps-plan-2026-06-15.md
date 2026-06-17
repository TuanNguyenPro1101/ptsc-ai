# 13 · CTO Next-Steps Plan (post heavy-first net + chat durability)

**Date:** 2026-06-15 · **Author:** CTO · **Source branch:** worktree `gtm/next-steps-2026-06-15` off `v7-fast-track` @ `7bd4a0c` · **Status:** FOR OWNER REVIEW — nothing here is implemented yet.

**How this was produced:** 5 parallel read-only repo audits (analytics presentation · SQL portability + heavy-first residue · tests/CI · pilot-readiness import/observability/durability · tech-debt + security) + evaluation of **two dev proposals** (Dev A: "AnalyticResultArtifact contract"; Dev B: "6 new risks"). Every claim below is evidence-grounded with `file:line`. Severity = P0 (pilot blocker) / P1 (important) / P2 (hygiene). Effort = S (<½ day) / M (1–2 days) / L (sprint+).

---

## 0 · TL;DR verdict

1. **No new pilot-stopping defect found** — but there is **one verified P0 presentation bug on a LIVE feature** (drill charts render OEE/currency with the wrong format) and **one untested surface that has burned prod five times** (import → first query). Both are small to close.
2. **Dev A is directionally right but over-scoped.** ~60% of the "AnalyticResultArtifact" already exists. Build **only the render-boundary validator slice** (the genuinely new, high-value part) — it independently catches the P0 above. Defer the full contract.
3. **Dev B found 2 real items out of 6.** The dialect risk is real but **heavy-only** (the mechanical pilot is unaffected); the cache-version smell is real (and I was wrong about it — see §1). The other 4 are over-stated or retired.
4. **The owner's stance holds:** stability / reduce fire-drills; Tier-2 heavy-first refactor stays deferred. This plan is mostly **detect-and-degrade + close the test gaps + make CI a real gate** — the cheapest path to "discover before the customer."
5. **The single highest-leverage structural fix is CI:** today CI is **not a trustworthy gate** (gitleaks not in CI, Postgres lane not enforced as required, a data-safety test permanently deselected). Fixing that retires a whole category of future fire-drills.

---

## 1 · Integrity corrections (I was wrong twice last session — correcting on the record)

CTO verifies its own prior claims, not just the team's. Two statements I made last session were wrong; the audit caught them and I re-verified:

- **`semantic_overrides.py` is NOT dead.** I called it dead code. It is **live**: imported and called from `metric_registry.py:347` (the KPI-resolution path — a DB semantic override is *step 1* of metric resolution) and `routers/orgs.py:1219,1244` (admin override endpoints). It is also **SQLite-only** (`sqlite3.connect(settings.DB_PATH)` at `semantic_overrides.py:19,105`, no Postgres path) — so it carries **the same ephemeral-wipe bug `chat_sessions` had**: any admin-approved semantic override written on prod is lost on the next deploy. → My "chat_sessions was the only live `sqlite3.connect(DB_PATH)` user-data store" was also wrong. (Severity is lower than chat_sessions — admin-only, low-frequency, and **partly superseded by the durable Postgres `org_memory_store`** — but it is a real latent gap **and** a "two systems doing the same job" ambiguity. See T1-6.)
- **The `pipeline_cache_version: "demo_sql_v7"` literal IS in the cache key** — it is not inert. I told you (Dev B / R2) it was write-only/diagnostic. Verified: `run_pipeline` puts it in `cache_meta` (`sql_engine.py:1923`), and `_normalize_cache_meta` serializes the **whole** `cache_meta` dict into the hashed key (`cache.py:48-61`). It is a **constant salt in the key** — it never changes, so it never actually invalidates anything, and `CACHE_KEY_VERSION` remains the real knob — but Dev B's "two version strings both governing the key" observation is **literally correct**, and removing the stale literal is the right cleanup. My "inert" was wrong; "redundant constant baked into every key" is accurate. (See T1-7.)

Everything else I reported last session (heavy-first Tier-1 G+F, the stability net, the chat_sessions Postgres migration, instance-I already-closed) re-verified clean.

---

## 2 · The two dev proposals — verdict

### Dev A — "AnalyticResultArtifact" contract
**Verdict: adopt the *render-boundary validator* slice; defer the full schema.** The proposal correctly names the current weak spot (the analytics *presentation* layer is distributed and implicit), but:
- **~60% already exists** (independently confirmed by the audit): `EvidencePackage` (`schemas.py:14-66`) = manifest/sources/validation-ready; `ChartConfig` (`schemas.py:100-115`) = the chart_contract shape; `unit_metadata: dict[str,MetricUnit]` (`schemas.py:445`) = the unit slice, already on the wire; `InsightResponse` (`schemas.py:91`) = the blocks slice; T2 abstain + `source_kind` provenance + SQL-authority guard already ship.
- **Genuinely new = (a)** a `validation` enum (`ready|partial|blocked`) computed at assembly time, and **(b) a FE render-boundary check**: before drawing a chart, require every `y_key` to have a `unit_metadata` entry; if not, **degrade to table + honest note** instead of guessing.
- **Root-cause caveat (important):** Dev A's own P0 examples ("theo máy" not encoded, "OEE legend = doanh thu", drill labels wrong) are instances of the **heavy-first class**, whose cause is **upstream in the planner**, not at the render boundary. A contract *catches* them (good, fail-loud — same philosophy as our heavy-leak detector); it does **not** fix them. So the validator is a **safety net**, paired with the upstream template-gating we already do — not a replacement.
- **Smallest high-value slice** (audit's words): the FE render-boundary guard — it would have caught the verified P0 (T0-1) and the data-label scaling bugs *with data already in the response payload*, no new type required.

### Dev B — "6 new risks"
| # | Claim | Verdict | Lands in |
|---|---|---|---|
| R1 | heavy builders hardcode strftime/julianday/GROUP_CONCAT → fail on PG | **Real but heavy-only** (mechanical pilot unaffected); audit pinned the precise residual: LLM-emitted `julianday`/`strftime` *variants* slip past the regex adapter + **zero heavy-builder PG test coverage** | T2-1 |
| R2 | double cache version | **Real smell — and I was wrong** (§1): the literal IS in the key | T1-7 |
| R3 | main.py compat-wrapper fragility | **Real maintainability risk** (3-level indirection; test/prod desync) | T1-5 |
| R4 | self_verify "black box" / over-abstain | **Low** — I read it: anomaly set is narrow (`empty_on_LLM_path`, `null/zero headline`, `kpi_out_of_range`), deterministic builders are *excluded*, retry-once, fully fail-open + flag-gated | T2-3 |
| R5 | VAS metric hidden → unclear gap | **Minor, intentional**; mechanical pilot doesn't use it as a headline KPI | T3 |
| R6 | CHART_DRILL off + KeyError if on | **Retired** — live on prod since 2026-06-13; `.pop("_pipeline_result", {})` (`query.py:1425`) cannot KeyError | — |

---

## 3 · The plan — prioritized

### Tier 0 — before the design-partner's first live session (small, certain, pilot-facing)

| ID | Item | Why / evidence | Sev · Effort | Trade-off / note |
|---|---|---|---|---|
| **T0-1** | **Drill charts: pass `unit_metadata` through to `ChartView`** | VERIFIED: `DrillResultModal.tsx:118` omits the `unitMetadata` prop; `ChartView` needs it (`ChartView.tsx:185,205,237`) → OEE 0.87 renders as a count, VND raw, on a **live** feature. | P0 · S | Confirm `ChartDrillResponse` carries `unit_metadata`; if not, add it server-side. Pure FE thread-through otherwise. |
| **T0-2** | **Cold-start dry-run on the customer's REAL Excel** (the one untested surface) | Import → mapping → provision → **first `/api/query`** is the exact path that burned prod 5×; no test covers it (`test_pilot_revenue_e2e.py:333` stops at row counts, never fires a query). | P0 · M | This is the **go/no-go gate** for the pilot. Process, not code — needs the partner's file. Run it supervised before go-live. |
| **T0-3** | **Name the silently-dropped FK rows on import** | `data_uploader.py:1335` drops `fact_production_run` rows whose `machine_code` doesn't resolve, surfacing only an aggregate count → a bad import yields empty KPI charts with no diagnosable cause. | P1 · S | Log the offending `machine_code` values so the wizard can name them. Turns a mystery into a fix-it message. |
| **T0-4** | **Prod env for durable sessions:** set `CONVERSATION_STORE=redis` + `PRODUCTION_MODE=true` on Railway | Prod runs `CONVERSATION_STORE=in_memory` → the multi-turn follow-up window is **lost on any restart/OOM** (chat *history* is now durable, but the in-process context isn't). `PRODUCTION_MODE=true` also enforces the durable-store startup validator. | P1 · S | Config only (Railway). Verify Redis add-on exists. Low risk, high pilot value. |
| **T0-5** | **gitleaks in CI** (not just pre-commit) | `.pre-commit-config.yaml` runs gitleaks locally only; it is **absent from `ptsc-chat-data-ci.yml`** → a `--no-verify` or a hook-less machine can push an `sk-` key to public history. | P0 (security) · S | First CI job. Cheap, closes a real exposure. (Owner constraint: secrets never in commits — this enforces it.) |

### Tier 1 — reduce fire-drills + presentation reliability (during/around the pilot, on a `sprint/*` branch)

| ID | Item | Why / evidence | Sev · Effort | Trade-off / note |
|---|---|---|---|---|
| **T1-1** | **FE render-boundary validator** (Dev A's core slice) | One guard at the `ChartView` call site: if any chart `y_key` lacks a `unit_metadata` entry → render **table + honest note** instead of a mis-formatted chart. Catches T0-1 + the data-label class as a *class*. | P1 · M | Detection/graceful-degrade, **not** an upstream fix. Risk: false-degrade if `unit_metadata` coverage is thin — so land the chart fixes (T1-2) first/with it. Aligns with the heavy-leak-detector philosophy. |
| **T1-2** | **Chart/label correctness cluster** (the "SQL right, presentation wrong" class) | Five small, independent bugs: (a) `_has_declared_metric_unit` token gate too broad — `unit_price`/`order_type_code` pass (`insight.py:226`); (b) `_fallback_chart_configs` uses `columns[0]` as x-axis → an ID, not the name (`insight.py:1285`); (c) LLM chart prompt doesn't force `line` for time axes → bars, kills brush (`insight.py:1408`, `charts.py`); (d) fusion headline leaks raw snake_case column names to the narrative (`fusion.py:386`); (e) FE `formatDataLabel` ignores per-column units → English `M/k` vs Vietnamese `tỷ/tr` on the same chart (`ChartView.tsx:228`). | P1 · S each | Each traces to one site. **Bump `CACHE_KEY_VERSION`** (answer/chart semantics change). Touches the live chart path → batch on a sprint branch, full gates, **CTO merge** — not hot edits during a live session; sequence **after** T0-2 so the pilot baseline is set. |
| **T1-3** | **Remove the `_has_declared_metric_unit → True` stubs from 5 chart tests** | `test_chart_drill.py:170,195,216,236,271` still stub the unit gate to `True` → a regression that drops a mechanical KPI stays green while prod charts vanish. Same class as the prod incident we already hit. | P1 · S | Pairs with T1-2 (the stubs would mask exactly those fixes). Replace with real whitelisted columns. |
| **T1-4** | **Make CI a real gate** | (a) Postgres lane not confirmed as a *required* branch-protection check (`ptsc-chat-data-ci.yml:130`, only a comment); (b) a cascade-delete **data-safety** test is permanently `--deselect`-ed (`ci.yml:130`); (c) PG init runs `\|\| true`, swallowing migration errors (`ci.yml:112`). | P1 · S–M | The structural fire-drill reducer. (b) requires fixing the CI Postgres bootstrap that caused the deselect. Verify branch protection in GitHub Settings (manual). |
| **T1-5** | **Fix the main.py compat-wrapper / test-patch desync** (Dev B R3) | Tests patch `main.run_pipeline` / `main.generate_insight_payload`; prod routes through 3-level indirection (`main.py:327-365`, re-exports at `:45-57`, `query.py` via `import main as _main`). A future module split = green tests, broken prod. | P1 · M | Migrate tests to patch the **canonical** module (`sql_engine.run_pipeline`, `insight.generate_insight_payload`); drop the `# noqa: F401` re-exports. Pure refactor, no behavior change. |
| **T1-6** | **Resolve `semantic_overrides` (durability + dedup)** (§1 correction) | Live + SQLite-only (`semantic_overrides.py:19,105`) → admin overrides wiped on deploy; **overlaps** the durable Postgres `org_memory_store`. | P1 · M | First **determine which the live WorkspaceHub "Từ điển" UI writes to.** If org_memory → retire the semantic_overrides write path (keep read shim or migrate rows). If still used → make it dual-dialect like `chat_sessions`. Don't migrate blindly — decide one source of truth. |
| **T1-7** | **Delete the stale `pipeline_cache_version: "demo_sql_v7"` literal** (Dev B R2, §1) | It's a constant baked into every cache key (`sql_engine.py:1923` → `cache.py:48-61`); two "version" fields confuse the next bumper. | P1 · S | Remove the key from `cache_meta`. Net effect on keys is a one-time invalidation (harmless) — fold into the next `CACHE_KEY_VERSION` bump. |
| **T1-8** | **Lock the cold-start path in CI** (the test for T0-2) | After T0-2's manual dry-run, add a test: signup → import sample mechanical Excel → **POST `/api/query`** → assert `sql_executed != null` and `rows != []`. | P1 · M | Closes the 5×-burning gap permanently. Use the existing `test_pilot_revenue_e2e` scaffold. |

### Tier 2 — important, not pilot-gating; defer until a trigger fires (owner's standing stance)

| ID | Item | Why / evidence | Sev · Effort | Trigger to start |
|---|---|---|---|---|
| **T2-1** | **Heavy-on-Postgres dialect coverage** (Dev B R1) | LLM `julianday(a)-julianday(b)` / `strftime(...,COALESCE(...))` variants slip past the regex adapter (`data_connector.py:162,237`); **no PG test exercises heavy builders Q1–Q9** (heavy demo is SQLite-only). | P1 · M | **Before any heavy-industry enterprise pilot on Postgres.** Mechanical pilot is unaffected (no heavy tenant on PG). Add a general `julianday→::date` rule + heavy-builder PG-lane tests. |
| **T2-2** | **`INTENT_PATTERN` template gate (instance H)** | Ungated heavy globals (`planner_intent.py:24-34`, used `:590` + `planner.py:375`): a mechanical user asking "tài sản"/"nhân sự" routes to a heavy entity path. | P1 · M | Cheap 1-line gate available now; **the heavy-leak detector already catches it loudly** → safe to defer per "Tier-2 when triggered." Recommend doing the gate opportunistically if T1-2 touches the planner. |
| **T2-3** | **self_verify threshold tune + E metric-followup map** | `kpi_out_of_range` bounds could force a needless retry on a legit-extreme value; E (`_apply_metric_followup`, `planner.py:360`) is deferred pending a metric→dimension map. | P2 · M | When SELF_VERIFY is enabled on prod / when a 2nd template needs metric-followup. Both fold into the Tier-2 `profile_for(template)` consolidation. |
| **T2-4** | **Extend heavy-leak detector to drill + briefing paths** | Detector only wraps `_execute_sql_query` (`sql_engine.py:418`); drill + briefing execute SQL independently → blind spots. | P2 · M | When the detector fires on prod, or a 2nd template lands. Extract the check to a shared util. |
| **T2-5** | **Tier-2 heavy-first `profile_for(template)` consolidation** | The ~129 heavy-global read-sites; the structural root cause. | L | Owner's defined triggers: 2nd paid template / detector fires on prod / next QA round surfaces a new instance. **Not now.** |

### Tier 3 — hygiene backlog (P2, batch opportunistically)

- Import-error → Sentry (4xx import failures invisible today, `routers/orgs.py:877`).
- `fna_excel_importer.py` legacy path dedup (one script still imports it; `data_uploader.py` is the replacement).
- `privacy_ops._postgres_connect` counter-intuitive `include_public=org_id is None` default → invert to fail-closed (`privacy_ops.py:42`).
- `WEB_SEARCH_AGENT_DEFAULT_ON=True` while the feature flag is off — a foot-gun the day web search is enabled (`config.py`).
- Insight deterministic fallback hardcodes heavy revenue vocabulary (`insight.py:1684`) — template-branch the causes text (LLM path is fine).
- Fusion single-pipeline degraded mode lacks `source_kind` provenance (`fusion.py:496`).
- Mechanical eval set is thin (regression golden set = 10 Q, no SQL execution; `eval/regression/golden_sets/mechanical_manufacturing.json`) — expand + add executed-SQL assertions.
- Fix the CLAUDE.md/MEMORY "semantic_overrides is dead" note (§1).

---

## 4 · Recommended sequencing vs the pilot

- **Now → before partner go-live (Tier 0):** T0-1 (drill format), T0-3 (FK naming), T0-4 (Railway redis/prod-mode), T0-5 (gitleaks CI) — all small; then **T0-2 the cold-start dry-run on the real file = the go/no-go gate.** No `CACHE_KEY_VERSION` bump needed except T0-1 if it changes chart output.
- **During the supervised pilot (Tier 1, on `sprint/presentation-reliability-2026-06`):** T1-2 chart cluster + T1-1 render-boundary validator + T1-3 test de-masking together (one cache bump); T1-4 CI-as-gate + T1-5 main.py desync + T1-6 semantic_overrides + T1-7 cache literal as independent commits. CTO re-runs full gates incl. the PG lane, then **CTO merges to v7** (per the branch rule). T1-8 cold-start CI test lands with/after T0-2.
- **Triggered/later (Tier 2):** heavy-PG dialect *before* any heavy enterprise pilot; the rest on the owner's defined triggers.
- **Backlog (Tier 3):** opportunistic.

## 5 · Explicitly NOT now (and why)
- **Full AnalyticResultArtifact schema** — build only the render-boundary slice (T1-1); the rest is ~60% already present. Revisit the full contract when a 2nd template lands (it shares the Tier-2 `profile_for` spine) and reconcile its name with the existing control-plane `Artifact`.
- **Tier-2 heavy-first refactor** — deferred to trigger (owner's call).
- **Stripe files** — untouched (dormant by design).
- **Reseeding the demo DB** — frozen fixture.

## 6 · Open decisions for the owner (your feedback drives these)
1. **Pilot gate:** is T0-2 (cold-start dry-run on the partner's real Excel) something you'll arrange the file for, or do we onboard live + supervise? This is the single biggest risk lever.
2. **Tier-1 timing:** land the presentation-reliability sprint (T1-1/2/3) **before** the partner sees the product, or **during** the supervised pilot using real feedback to prioritize which chart bugs matter? (I lean: T0-1 before; the rest during, feedback-driven.)
3. **T1-6 source-of-truth:** confirm the WorkspaceHub "Từ điển" is the intended glossary surface so we can retire `semantic_overrides` in favor of the durable `org_memory_store` (vs. keeping both).
4. **Scope appetite:** approve Tier 0 + Tier 1 as the next two work units, or trim to Tier 0 + the cold-start test only and hold the rest?

---

## Appendix · Full audit findings (evidence catalog)

> Five parallel audits; condensed. IDs map to the tiers above where promoted; the rest are Tier 3 / informational.

**A — Analytics presentation:** metric-unit token gate too broad (`insight.py:226`); fallback x-axis = `columns[0]` ID (`insight.py:1285`); combo dual-axis FE label scaling (`ChartView.tsx:184`); **drill modal omits unit_metadata (P0, `DrillResultModal.tsx:118`)**; insight has no post-parse field validation (empty summary can propagate, `schemas.py:91`); LLM chart prompt doesn't force line for time axes (`insight.py:1408`); fusion headline leaks raw column names (`fusion.py:386`); single-pipeline fusion lacks source_kind (`fusion.py:496`); FE data-label ignores units (`ChartView.tsx:228`); deterministic fallback hardcodes heavy vocab (`insight.py:1684`). Artifact-proposal verdict: ~60% exists; new = validation enum + render-boundary check.

**B — SQL portability + heavy-first:** strftime complex-arg slips adapter (`data_connector.py:162`); **julianday LLM variant = most likely heavy-PG failure (`data_connector.py:237`)**; Q6/Q8 heavy builders have zero PG coverage; `INTENT_PATTERN` (H) ungated (`planner_intent.py:590`) — highest-risk residue for mechanical; REGISTRY/ENTITY_TYPE_TO_DIMENSION ungated but benign post-G (`planner_sql.py:1047,1135`); E confirmed still deferred (`planner.py:360`); DETAIL_COVERAGE already gated. Bottom line: 2 ungated read-sites remain (H highest-risk); mechanical pilot otherwise covered by G + the deterministic builders.

**C — Tests/CI:** PG init `|| true` swallows errors (`ci.yml:112`); cascade-delete safety test deselected (`ci.yml:130`); **5 chart tests still stub the unit gate (`test_chart_drill.py:170+`)**; **import→first-query cold-start untested (P0, `test_pilot_revenue_e2e.py:333`)**; `execute_drill` never runs on real data; fusion gate tests over-mocked; PG lane not confirmed required; mechanical eval thin (10 Q, no SQL exec). Verdict: **CI is not a trustworthy gate today.**

**D — Pilot-readiness:** AI mapper tier-gated growth/business — trial/starter = deterministic-only, column-name mismatch blocks a table (`SetupWizard.tsx:1198`); **machine_code FK silent drop (`data_uploader.py:1335`)**; schema-convergence 409 opaque, no self-service (`routers/orgs.py:877`); RAG not auto-indexed on import; query_log/trace ephemeral (PRODUCTION_MODE off); import 4xx not in Sentry; heavy-leak detector misses drill/briefing; diskcache ephemeral (by design); **`CONVERSATION_STORE=in_memory` → follow-up context lost on restart (P1)**. All durable *user* stores are Postgres-backed; ephemeral = logs, LLM cache, conversation window.

**E — Tech-debt + security:** **`semantic_overrides.py` LIVE + SQLite-only (§1)**; `fna_excel_importer.py` legacy dup; **`demo_sql_v7` literal in cache key (§1)**; main.py compat-wrapper desync (`main.py:327`); flag table (CHART_DRILL/USER_MEMORY/MARKITDOWN/AI_EXCEL live on prod; SELF_VERIFY/DECOMPOSITION/SEMANTIC_CACHE/web-search dark); TODOs clean; business read-path isolation clean (`include_public=False` verified); privacy_ops include_public default counter-intuitive; **gitleaks not in CI (P0 security)**. Biggest security risk = gitleaks-in-CI; highest-value debt = main.py compat pattern.
