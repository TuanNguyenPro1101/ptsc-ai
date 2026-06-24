# Bug-class sweep after PR #11–16 (2026-06-24)

After shipping the mechanical dashboard pilot (PR #11–16), this is a sweep for **other live
instances of the bug classes those PRs fixed**. Driven by the CTO; prod facts gathered read-only
via `railway run` against the real Supabase DB. One class is **high-value and live** (#1); the rest
are contained.

---

## CLASS 1 — Unqualified control-plane reads under a tenant `search_path` (HIGH, LIVE)

**The PR #16 (#5) bug, generalized.** `usage_metrics._postgres_count_documents` read `documents`
unqualified on a pooled connection whose `search_path = org_<tenant>, public` (set per tenant
request by the isolation layer), so it counted the **tenant-schema shadow** `org_<tenant>.documents`
(2 rows) instead of `public.documents` (7). Fix: pin `SET search_path TO public` + qualify
`public.documents` (mirrors `document_store._connect`).

**This is NOT isolated to `documents`.** Read-only inspection of The GenG's tenant schema
(`org_org_5494ae8b8d97e5de`) found **14 control-plane tables shadowed inside the tenant schema**:

```
artifacts, artifact_content, artifact_evidence, artifact_lineage,
audit_log, briefing_run, briefing_schedule, documents, document_chunks,
feedback, import_mapping_plans, org_memory, org_memory_seed_state, user_memory
```

**Mechanism (confirmed in source):** every one of these stores issues
`CREATE TABLE IF NOT EXISTS <table>` **unqualified** and **does not pin `search_path`**. When a
store's `ensure_tables()` first runs inside a tenant request, the unqualified CREATE lands in the
**tenant** schema (first on the search_path), not `public`. Subsequent unqualified reads/writes hit
that shadow under a tenant request, but hit `public` under a non-tenant request → **control-plane
data silently splits between `public` and the tenant schema depending on which pooled connection's
search_path was active at write time.** #5 (documents: 7 in public, 2 in the shadow) is one visible
symptom; the same split can produce wrong counts, missing rows, or "lost" artifacts/memory/audit
entries for any of these features.

### Store-by-store status

| Store | Tables | Pins `public`? | Qualifies `public.`? | Shadow exists? | Verdict |
|---|---|---|---|---|---|
| `document_store` | documents, document_chunks | ✅ yes | reads via pin | yes | **safe** (pinned) |
| `usage_metrics` | documents (count) | ✅ (PR #16) | ✅ (PR #16) | yes | **fixed** |
| `dashboard_summary_store` | org_dashboard_summary | ✅ | ✅ | no | **safe** (built pinned) |
| `artifact_store` | artifacts, artifact_* | ❌ | ❌ | **yes** | **VULNERABLE** |
| `org_memory_store` | org_memory, *_seed_state | ❌ | ❌ | **yes** | **VULNERABLE** |
| `operational_store` | audit_log, feedback | ❌ | ❌ | **yes** | **VULNERABLE** |
| `briefing_store` | briefing_schedule/run/delivery | ❌ | ❌ | **yes** (2/3) | **VULNERABLE** |
| `user_memory_store` | user_memory | ❌ | ❌ | **yes** | **VULNERABLE** |
| `import_mapping_store` | import_mapping_plans | ❌ | ❌ | **yes** | **VULNERABLE** |
| `feature_settings_store` | org_feature_settings | ❌ | mixed (CREATE public.) | no | fragile, not leaking |
| `routers/sessions` | chat_sessions | ❌ | mostly `public.` | no | fragile, not leaking |

Impact is bounded by feature frequency (artifacts / org-memory / briefings are admin-only or
low-frequency) and by whether the split actually carries data — but it is **silent** (wrong/missing
data, no error), exactly the failure mode the session keeps hitting.

### Remediation direction (recommended)

1. **Systematic pin + qualify.** Every control-plane store on the Postgres path pins
   `SET search_path TO public` on the connection AND qualifies `public.<table>` for CREATE **and**
   every read/write — the `document_store` / `dashboard_summary_store` pattern. Make all
   control-plane data live in `public`, tenant-scoped by `tenant_id` + RLS, never in tenant schemas.
   Surgical, no behaviour change for already-public data.
2. **Reconcile the split data.** For each shadowed table with rows in BOTH places (start with the 14
   above on the live tenant), decide canonical = `public`, merge/migrate the shadow rows by
   `tenant_id`, then `DROP` the tenant-schema shadows. One-off reconciliation script, run per tenant.
3. **Fail-loud guard.** Add a CI/test that greps control-plane stores for an unqualified
   `FROM/INTO/UPDATE <controlplane_table>` without a `public.` prefix (cheap static gate), and/or a
   startup/periodic detector that warns (log + Sentry) if any control-plane table is found in a
   tenant schema — mirrors the `heavy_leak` detector. Makes the class fail loud, not silent.

**Sequencing:** (1) is the durable fix and is low-risk; do it across the 6 vulnerable stores in one
pass with a regression test each (the PR #16 `test_rag_count_search_path` is the template). (2) is
data cleanup — needed so existing split rows converge. (3) prevents regression. Recommend (1)+(3)
together; (2) as a follow-up reconciliation once (1) stops new splits.

---

## CLASS 2 — Spreadsheet column mapping by name vs position (CONTAINED)

PR #11 M0.1 fixed `_profile_sheet` mapping cells by normalized header **name** (misaligns on
duplicate/normalized headers) → switched to **positional** + fail-closed on duplicate source headers.
Sweep: the other reader, `data_uploader._read_xlsx`, is already positional. The AI-mapping wizard
(`excel_schema_import`) is the one M0.1 hardened. **No other name-keyed cell mapping found.** Low
residual risk; covered by `test_mapping_positional_integrity`.

## CLASS 3 — ChartView collapses to 0px without a sized parent (CONTAINED, FE)

PR #13 #1 fixed blank dashboard charts: `ChartView` uses `flex flex-col h-full` and needs an
explicitly-sized parent. Direction if it recurs elsewhere: any new `ChartView` host must wrap it in
a min-height/height container (the dashboard now uses `min-h-[280px] h-[300px] sm:h-[340px]`). Not a
data-correctness class; visible immediately. No silent risk.

## CLASS 4 — Metric label vs displayed column mismatch (CONTAINED)

PR #13 #3: a risk/snapshot card showed the registry metric **name** ("Số ngày tồn kho", days) over a
different `value_column` (`inventory_value`, currency). Direction: cards whose `value_column` ≠ the
metric's natural unit must carry a curated `label` (the dashboard now prefers `spec.label`). Contained
to the 9 curated dashboard cards; chat uses `field_labels` per actual column. Low risk.

## CLASS 5 — Honest-state logic conflating "no comparison" with "data problem" (CONTAINED)

PR #13 #4: snapshot cards with a real value but no prior-period delta were wrongly marked "partial".
Fixed: a value + no DataIssue = "ok". Direction: keep "partial/locked" tied to readiness + real
DataIssues, never to the mere absence of a trend. Contained to `dashboard._card_state`.

## CLASS 6 — LLM free-text inventing numbers over computed data (CLASS-LEVEL GUARDED)

PR #16 #3's dashboard summary could fabricate figures; guarded with a digit gate + deterministic
fallback (mirrors the insight prompt's number discipline). Sweep: insight (`prompts/insight.py`) and
fusion already carry number-safety; the new summary now does too. **Direction going forward:** any
new LLM-generated text rendered over computed numbers must (a) be fed pre-formatted values, (b) be
told never to invent a number, and (c) carry a post-gate or abstain. Treat as a standing rule, not a
one-off.

---

## Recommendation

- **Act on CLASS 1** — it is live, silent, and affects the control plane (the fundraising narrative
  surface). Proposed: a focused sprint = pin+qualify the 6 vulnerable stores + a regression test each
  + the static CI guard, then a per-tenant reconciliation script for the split rows. Needs a separate
  go (touches 6 live stores).
- **CLASSES 2–6 are contained** — already fixed at their site, each with a standing rule above. No
  immediate action; fold the standing rules into review.
