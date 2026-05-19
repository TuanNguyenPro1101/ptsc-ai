# ADR-017 — Activation Key Model (Replace Stripe Self-Checkout, Year 1 VN)

**Status:** Accepted  
**Date:** 2026-05-19  
**Deciders:** Engineering, Product  
**Sprint:** v7-fast-track  

---

## Context

ORCA AI is targeting the Vietnamese B2B market in Year 1 with a sales-assisted motion. Self-serve Stripe checkout creates friction for Vietnamese customers unfamiliar with foreign card processing, and requires email-triggered payment flows that are hard to support without local payment rails.

New users sign up → receive a 14-day trial with pre-loaded `heavy_industry` sample data → when they're ready to commit (or when the trial expires), they enter an activation key provided by the ORCA sales team.

---

## Decision

Replace Stripe self-checkout as the primary upgrade path with an **ops-issued activation key model** for Year 1 Vietnam customers:

1. **Key format:** `ORCA-{TIER}-{8_BASE32_CHARS}` — e.g. `ORCA-GROWTH-7K3M9P2A`
   - Tier values: `STARTER`, `GROWTH`, `BUSINESS`
   - Character alphabet: `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no O/I/0/1 to avoid transcription errors)

2. **Trial role:** New auto-provisioned orgs get `role="trial"` (previously `role="admin"`).
   - Trial orgs are seeded with `industry="heavy_industry"` sample data automatically.
   - Trial users can query for 14 days, then the `should_block_trial_expired` gate fires.

3. **Redemption:** `POST /api/orgs/current/activate` with `{ key }` body (trial role only).
   - Atomic SQLite transaction (`BEGIN IMMEDIATE`): marks key as redeemed, updates org tier/seat_limit/activated_at, promotes `trial` → `admin` role in `org_members`.
   - Optional email scoping: if key was issued with `--email`, only matching email can redeem.

4. **Key issuance:** CLI tool `scripts/issue_activation_key.py` for ops team — writes to `activation_keys` table with `tier`, `issued_to_email`, `issued_by`, `notes`, audit trail.

5. **Stripe code preserved:** Stripe integration remains dormant (not removed). Pilot/payment-method gates for non-VN customers are unchanged.

---

## Tier → Seat Limits

| Tier | Seat Limit |
|------|-----------|
| STARTER | 3 |
| GROWTH | 10 |
| BUSINESS | 25 |

---

## Consequences

**Good:**
- No Stripe card required for Vietnamese customers — sales team handles payment offline
- 14-day free trial with real data lowers the barrier to evaluation
- Simple ops workflow: `python scripts/issue_activation_key.py --tier growth --email customer@co.vn --issued-by sales@orca.ai`
- Key format is human-readable and copy-pasteable

**Bad / Trade-offs:**
- No automated billing — sales team must manually issue keys after payment confirmed
- No self-serve downgrade; ops must revoke/expire keys manually if needed
- Seat limit enforcement relies on `org_members` count at query time, not real-time

---

## Alternatives Considered

1. **Keep Stripe self-checkout** — Rejected. Vietnamese customers have low trust in foreign card processing; high drop-off in trials.
2. **Vietnamese payment rails (VNPay, MoMo)** — Deferred. Complex integration; not needed for Year 1 volume.
3. **Manual email-confirm flow (no keys)** — Rejected. No audit trail; hard for ops to track which customers activated which tier.

---

## Related

- `backend/activation.py` — core key logic
- `scripts/issue_activation_key.py` — ops CLI
- `docs/runbook/activation-keys.md` — ops runbook
- Migrations: `_m018_activation_keys`, `_m019_org_activation`, `_m020_trial_role`
- `backend/routers/orgs.py` — `POST /api/orgs/current/activate`
- `frontend/src/components/ActivateKeyModal.tsx` — user-facing key entry UI
