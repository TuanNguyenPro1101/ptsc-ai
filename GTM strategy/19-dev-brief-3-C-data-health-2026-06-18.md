# 19 · Dev Brief 3 — C: Actionable Data Health (unified `DataIssue` model)

**Date:** 2026-06-18 · **Author:** CTO · **For:** the coding agent · **Design:** [16 · Phase 0 v2.2](16-cto-phase0-technical-design-2026-06-18.md) §5 · **Sequence:** Brief 3 of {C, A, D} — execute **C first** (A and D consume the `DataIssue` contract).
**Model:** one large scope → ordered commits → CTO nghiệm thu once. IMPLEMENT, do not redesign. STOP + report if blocked.

## Branch / base
Base = **`feature/operating-loop-integration-2026-06`** HEAD (currently `aa2eeec`; whatever HEAD is when you start — it has all of Tier-2+B). Work branch `feature/brief3-data-health-2026-06`. **Never push `v7-fast-track`.**

## Standing rules (Brief 1/2 lessons — non-negotiable)
- **Tests: `bash scripts/test-backend.sh -q` — NEVER raw `pytest`** (raw pytest + prod `.env` → import-time `PoolTimeout` that masks real failures; this hid 3 regressions in Brief 1).
- **PG lane must actually run** (Docker up, fresh volume): `DATA_CONNECTOR=postgres DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai bash scripts/test-backend.sh -q -m postgres`.
- **Do NOT change existing contracts** (import error codes, artifact shapes other features read, etc.). Add; don't mutate. STOP + flag CTO if you think an existing contract must change.
- Work dir `/Users/zik/ORCA`. No Stripe/`MCP_GATEWAY_ENABLED`. No `CACHE_KEY_VERSION` bump. Tenant-scope by `org_id`; endpoints `/api/orgs/current/*`, admin-gated, never trust client template/org. Co-author trailer; no `--no-verify`/amend/force-push.

## Commit plan
1. `feat(c): DataIssue contract + severity model (data_issue.py)`
2. `feat(c): data_quality + readiness + import-drops emit DataIssue`
3. `feat(c): /api/orgs/current/data-issues list + recheck endpoint`

---

## Commit 1 — the `DataIssue` contract (`backend/data_issue.py`)
One frozen dataclass + `to_dict()`; this is THE shared contract A (surfaces issues) and D (excludes defects) reuse.
```python
@dataclass(frozen=True)
class DataIssue:
    id: str
    title: str                       # business-language, VN
    severity: str                    # critical | high | medium | low
    scope: dict                      # {table, field, period, entity}
    impacted: dict                   # {count: int, pct: float}
    sample_values: tuple[str, ...]   # masked where sensitive (reuse data_uploader masking)
    affected_kpis: tuple[str, ...]   # metric ids from metric_registry
    business_impact: str | None      # deterministic+traceable, else None ("unknown")
    likely_cause: str
    remediation_steps: tuple[str, ...]
    actions: tuple[dict, ...]         # [{type: download_rows|open_mapping|accept_risk|recheck, ...}]
    owner: str | None
    status: str                       # open | resolved | accepted
    source_batch_id: str | None       # links to B's data_batches lineage
    created_at: str
    resolved_at: str | None
    evidence: tuple[dict, ...]        # [{sql, description}] — reuse data_quality._evidence shape
```
- **`severity_for(impacted_pct, scope_kind) -> str`**: f(business impact, coverage) — NOT raw error count. (e.g. a defect touching >20% of revenue rows = critical; <1% = low.)
- **Monetary `business_impact` only when deterministic + traceable** (a SQL-derivable number); otherwise `None` ("impact unknown"). Never an LLM estimate.

## Commit 2 — emitters conform to `DataIssue` (one model, no divergent copies)
- `agents/data_quality.py` → its findings become `DataIssue` (keep the `data_health` artifact; the artifact payload now carries `DataIssue[]`).
- `readiness.py` blockers → map to `DataIssue` (severity from the blocker kind).
- Import-drop records (T0-3, `data_uploader.py`) → map to `DataIssue` (`source_batch_id` = the import batch; `sample_values` = the named drops).
- **Business framing (required style):** not "18 FK rows dropped from fact_sales_order" but → "18 đơn hàng không thể tính vào doanh thu vì 7 mã SKU chưa có trong product master. Doanh thu tháng 6 có thể bị thiếu. Tải danh sách SKU thiếu → thêm vào sheet sản phẩm → upload batch sửa → chạy lại kiểm tra."

## Commit 3 — endpoints
- `GET /api/orgs/current/data-issues` → list current `DataIssue[]` for the tenant (from the latest `data_health` artifact + live readiness).
- `POST /api/orgs/current/data-issues/recheck` (optional `issue_id`) → re-run the deterministic check (reuse `data_quality`); ties to a B correction batch (an issue created from `source_batch_id` rechecks against the newest committed batch). Resolved issues retain audit history.

## ACs
- Every **critical** issue states what happened + business impact (or "unknown") + evidence + next action.
- Issues link to the exact import batch (`source_batch_id`) + affected data.
- A user can recheck an issue after a correction batch → resolved if fixed (status flips, audit retained).
- Severity = f(impact, coverage), not raw count.
- **One `DataIssue` model** — `data_quality`, `readiness`, import-drops all emit it (assert no divergent issue shapes remain).
- ORCA never estimates monetary impact unless deterministic+traceable.

## Gates (§11) + DoD
ruff 0 · `scripts/test-backend.sh` full suite · **PG lane fresh-volume** · schema-sync · `detect_heavy_leak` guard. New tests: DataIssue severity model, each emitter conforms, recheck-after-correction flips status, business-impact-only-when-deterministic. **Handback:** branch + commit SHAs + exact wrapper & PG-lane output (real pass counts) + confirmation no existing contract/artifact shape was mutated. No new migration expected (reuses artifact_store).
