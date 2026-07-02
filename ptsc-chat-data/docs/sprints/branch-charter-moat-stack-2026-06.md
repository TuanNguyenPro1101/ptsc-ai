# Branch charter — `feature/moat-stack-2026-06` (post-pilot moat R&D)

**Status:** Active R&D · **Not for prod before cold-start pilot** · **Date:** 2026-07-01
**Owner:** CTO · **Product framing:** PM review 2026-07-01 (accepted)

---

## The rule

This branch is **Moat R&D**, not a v7 feature line. It does **not** merge to `v7-fast-track`
(prod auto-deploy) before the cold-start pilot produces real design-partner signal. Nothing here
touches prod until a specific pilot behavior justifies promoting a specific milestone.

> The failure mode this prevents: a speculative platform build-out landing in prod "because we
> already built it," ahead of any evidence a user wants it. Promotion is **signal-gated**, not
> effort-gated.

**Safety:** the local branch upstream has been unset (was tracking `origin/v7-fast-track` — a bare
`git push` would have hit prod). It now has no upstream; pushes must name a target explicitly.

---

## Three independent milestones (review + promote separately)

Do **not** review or merge as one 3,700-line cube. Each is an independently-promotable milestone
with a disjoint file-set.

| ID | Milestone | What it is | Prod risk |
|----|-----------|------------|-----------|
| **M1** | Org Memory / Semantic SSoT | dictionary (`formula_expression`/`value_type`), import-mapping capture, RAG term capture, formula override | **Higher** — carries the **`sql-v88` cache bump** (changes query semantics) |
| **M2** | Investigation evidence enrichment | driver decomposition + classified evidence bundle, degrade-safe | Low — additive to `agents/investigation.py`, no new tables |
| **M3** | Artifact cadence / board pack | recurring `artifact_series`/`_run`, deterministic engine, preview API, workspace UI | Low — **flag-off** (`ARTIFACT_SERIES_ENABLED=False`), additive control-plane tables |

**Split cost (be honest):** the commits are currently **interleaved** (M2's `463d3d1` sits between
M3's `8afeec3` and `fa1e101`). Clean 3-PR promotion requires **cherry-pick onto fresh branches off
v7**, not a free `git branch`. The file-sets are disjoint so the cherry-picks are clean, but it is
real work — only pay it when a milestone is actually being promoted.

---

## Guardrail checklist — already satisfied (verified 2026-07-01 nghiệm thu)

The PM's product guardrails map to invariants **already enforced in code**. This is a validation of
alignment, not a backlog. Post-pilot milestone review should confirm these still hold, not rebuild them.

### M1 — Org Memory must be human-confirmed (never auto-learn → change numbers)
- [x] Import-mapping capture creates **`proposed`** entries only (`suggest_glossary_from_import`).
- [x] RAG/legal term capture is **flag-off** (`ENABLE_RAG_GLOSSARY_CAPTURE=False`) + proposed-only.
- [x] Formula override effective **only after Admin approval** (`metric_registry` reads
      `get_approved(category="metric_definition")`).
- [x] Hot-path reads **fail-open** (never block the planner).
- [ ] **Deferred (new P1 UI):** provenance badges ("from import header / document / admin manual")
      + **show affected metrics before saving** a formula change. Genuine new work, not a quick fix.

### M2 — Investigation must stay epistemically humble
- [x] No "root cause" claim — copy already reads *"chưa phải kết luận nhân quả"*,
      *"cần loại trừ trước khi kết luận"* (`investigation_evidence.py`).
- [x] Weak/missing evidence → **degrade** (`degraded=True`, `missing`), baseline variance intact.
- [x] Deterministic only — no LLM in decomposition/evidence modules.
- [ ] **Light polish:** ensure the FE label frames it as "điều tra biến động có bằng chứng" and
      surfaces evidence-class → hypothesis when evidence is thin (mostly a copy pass).

### M3 — Artifact cadence stays preview-only until partner signal
- [x] `ARTIFACT_SERIES_ENABLED=False`; cron `_verify_internal_secret` + early-return when off.
- [x] Preview uses the **deterministic** path (numbers from `METRIC_SPECS`, no LLM) — tested.
- [x] Degraded artifact **stores what's missing** (`missing_rows:X` / `data_stale:X` / `no_data_as_of`);
      no silent pretty-but-wrong report — tested (`test_stale_or_missing_rows_finalize_as_degraded`).
- [x] **No email/slack/send flow** — the engine has no send path at all.

### M5 — Migration / control-plane bar (applied every nghiệm thu on this branch)
- [x] **Fresh Postgres volume** PG lane (`docker compose down -v`) — 100 passed.
- [x] ADR-019: new tables in `CONTROL_PLANE_TABLES`, `public.`-qualified, tenant-scoped, shadow guard green.
- [x] Migrations additive (`CREATE/ADD … IF NOT EXISTS`) → rollback-safe.
- [x] 4-template schema-sync clean + demo 9/9 (not Mechanical-only).

---

## Signal-gated promotion (go/no-go, post-pilot)

Promote a milestone **only if** the pilot demonstrates its need. If the pilot never touches the need,
the milestone **stays dormant** — do not merge it because it exists.

| Observed pilot behavior | Promote |
|---|---|
| User repeatedly fixes/confirms import mappings, or asks ORCA to "remember" a term/formula | **M1** Org Memory |
| User keeps asking "why did X move?" and wants evidence per driver | **M2** Investigation |
| User asks for a periodic report / board pack / monthly close | **M3** Artifact cadence |

> **M1 also has a concrete prod-durability driver (2026-07-02 durability sweep).** `tenant_overrides`
> KPI/label overrides are **ephemeral on prod** (FS, Railway has no volume → wiped every deploy). An
> interim loud `tenant_override_ephemeral_write` warning already shipped to v7 (`fix/prod-durability-2026-07-02`);
> **the durable fix IS M1** (migrate `formula_expression` → `org_memory`/Postgres). **Concrete trigger:**
> a pilot admin edits a definition (`PATCH /api/orgs/current/definitions`) → the warning fires → promote M1.
> See [../audit/durability-class-sweep-2026-07-02.md](../audit/durability-class-sweep-2026-07-02.md).

Promotion path per milestone: cherry-pick → fresh branch off v7 → full CI (billing fixed) →
fresh-vol PG lane + 4-template regression → CTO merge → prod verify (Railway serving SHA + FE + health).
**M1 additionally requires** treating the `sql-v88` cache bump as a query-semantics change (full smoke).

---

## Explicitly out of scope (do not build pre-pilot)
- Email/Slack/send flows for artifacts; auto-send cron.
- "Action Center / Command Center" framing on top of recurring artifacts.
- Capability-registry runtime / multi-agent orchestration (per CLAUDE.md).

## References
- Spec: [moat-stack-2-3-spec-2026-06-30.md](moat-stack-2-3-spec-2026-06-30.md)
- #3 dev brief: [moat-3-cadence-dev-brief-2026-07-01.md](moat-3-cadence-dev-brief-2026-07-01.md)
- ADR-020 (cadence sibling of briefing): [../adr/ADR-020-recurring-artifact-cadence.md](../adr/ADR-020-recurring-artifact-cadence.md)
- ADR-019 (control-plane in public): [../adr/ADR-019-control-plane-in-public.md](../adr/ADR-019-control-plane-in-public.md)
