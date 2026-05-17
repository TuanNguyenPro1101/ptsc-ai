# ADR-010: Decision Layer — confidence-based routing (auto / explain / clarify)

- **Status:** Accepted
- **Date:** 2026-05-17 (codified retroactively; shipped as L5)
- **Deciders:** Brian Nguyen

## Context

ORCA's planner produces a `QueryPlan` with a `confidence: float` field. Before the Decision Layer, every plan was executed unconditionally — the user saw the answer regardless of whether the system was guessing or confident.

This produced two failure modes:

- **High-confidence, low-evidence answers feel authoritative** — users trusted them and acted on them; some were wrong
- **Low-confidence answers stalled the user** — the system showed something, but the user couldn't tell whether to trust it or rephrase

We needed a routing layer between "plan produced" and "result rendered" that adapts the user experience to the system's own confidence level — without baking the threshold into business logic.

## Decision

Introduce a **Decision Layer (L5)** that routes by plan confidence:

| Confidence | Mode | UX |
|---|---|---|
| `≥ DECISION_AUTO_CONFIDENCE` (default 0.8) | **AUTO** | Run SQL, render result. No badge. |
| `DECISION_CLARIFY_CONFIDENCE ≤ c < DECISION_AUTO_CONFIDENCE` (default 0.5 ≤ c < 0.8) | **AUTO_WITH_EXPLAIN** | Run SQL, render result + visible `ExplainBadge` ("Tôi đã đoán: …, đúng không?") |
| `< DECISION_CLARIFY_CONFIDENCE` (default 0.5) | **CLARIFICATION** | Don't run SQL. Return clarification prompt + 2-4 options. Frontend renders a Clarification UI. |

Thresholds are **config-driven** via env vars `DECISION_AUTO_CONFIDENCE` and `DECISION_CLARIFY_CONFIDENCE`. They are not constants in code, because we expect to retune them on production telemetry.

Recalibration is **data-driven**: `scripts/recalibrate_decision_layer.py` joins `audit_log × feedback`, segments by confidence bucket, and proposes new thresholds maximizing the rate of (high-confidence ∧ thumbs-up) plus (clarification ∧ user-engaged-with-option). Designed to run weekly once production telemetry is flowing.

The frontend renders three distinct UI states (`ExplainBadge` component for the middle band; clarification component for the bottom band) so the user always knows what kind of result they're looking at.

## Consequences

**Positive:**
- Trust calibration: users learn "no badge = system is sure; badge = system is guessing; question = system is unsure"
- Avoids the "false-precision" failure mode where a wrong answer is rendered as confidently as a right one
- Threshold tuning is a knob, not a code change — production telemetry can move it without a release
- Clarification flow turns low-confidence into a useful interaction (user picks the right entity / period), not a dead end
- Pairs well with persona (ADR-006): persona changes tone, decision layer changes UX intensity — orthogonal concerns

**Negative / cost:**
- The `confidence` value from the planner is heuristic — it's not a calibrated probability. Buckets are rough proxies, not statistical guarantees
- Clarification flow adds a round-trip; high-frequency users complain if thresholds are too aggressive
- Recalibration script needs production telemetry to work; until we have paying customers it relies on internal dogfood data
- Three UI states triples the frontend testing surface for the chat flow

**Neutral / future work:**
- Train an LLM-based confidence rerank using thumbs-up/down feedback once corpus is large enough
- Per-tenant threshold overrides (some tenants are more risk-averse than others)
- Surface "why am I being asked to clarify?" in the UI (display the ambiguity reason, not just options)
- Track the rate of clarification-bypass ("yes, do it anyway") to detect over-conservative thresholds

## Alternatives considered

1. **Always render the answer; let the user judge** — what we had before. Caused trust regressions.
2. **Hard binary cutoff (run or don't run)** — too crude; loses the middle "auto but explain" band that handles most ambiguous cases gracefully
3. **Hardcoded thresholds in code** — would require a release every time the optimal threshold moves
4. **LLM-as-confidence-judge** — extra LLM call per query for what is fundamentally a routing decision. Defer until heuristic confidence proves insufficient.
5. **Per-intent thresholds** (analytics vs document_lookup) — possibly correct, but adds knobs without yet having data to tune them per intent. Defer.

## References

- `backend/planner.py` — produces `QueryPlan.confidence`
- `backend/config.py` — `DECISION_AUTO_CONFIDENCE`, `DECISION_CLARIFY_CONFIDENCE`
- `backend/main.py` — routing on intent + clarification dispatch (`_clarification_prompt_from_ambiguity`)
- `frontend/src/components/ExplainBadge.tsx` — middle-band UI
- `scripts/recalibrate_decision_layer.py` — F2 scaffold for weekly threshold tuning
- `backend/operational_store.py` — `audit_log` records `decision_mode`
- docs/rollout-roadmap.md — references L5 Decision Layer + F2 recalibration
- Related: ADR-008 (`QueryPlan` is a Pydantic model carrying confidence across modules), ADR-009 (intent classification feeds the decision layer)
