# Fusion Model Policy — 2026-05-17

## TL;DR

**Default: `gpt-4o-mini`.** Switch to `gpt-4o` for high-stakes queries (board reporting, audit evidence, multi-contract disputes) via a per-org or per-plan config flag. Decision pending actual measurement — see metrics section below.

> **Action required:** Run `python scripts/compare_fusion_models.py`, fill in the
> metric table below from the raw output, then ping Tech Lead to confirm or
> revise the recommendation.

---

## Metrics (20 VN hybrid questions — fill after running comparison script)

```bash
python scripts/compare_fusion_models.py \
  --out docs/decisions/fusion-model-comparison-raw.txt
```

| Metric | gpt-4o-mini | gpt-4o |
|---|---|---|
| Accuracy (non-empty, no error) | _/20 | _/20 |
| Avg quality (1-5, manual) | — | — |
| P50 latency | — ms | — ms |
| P95 latency | — ms | — ms |
| Total cost (20 questions) | $— | $— |
| Cost per query (avg) | ~$0.001 | ~$0.015 |

---

## Recommendation (provisional — revise after measurement)

**Default:** `gpt-4o-mini` for all plans and domains.

**Upgrade to `gpt-4o` when:**
- Query mode is `board_report` or `audit_evidence` (high-stakes interpretation needed)
- Org plan is `business` and user explicitly triggers deep-analysis mode
- Hybrid eval pass rate drops below 80% with mini after a prompt change

**Never upgrade automatically** based on question complexity — cost is 15× higher and latency adds ~1s. Only upgrade via explicit config or per-org override.

---

## Trade-offs

| Dimension | gpt-4o-mini | gpt-4o |
|---|---|---|
| Cost | ~$0.001/query | ~$0.015/query (15× more) |
| Quality | Good for standard VN business narratives | Marginally better for complex multi-clause interpretation |
| Latency | Lower | +500-1500ms expected |
| Context window | 128K | 128K |
| VN language quality | Adequate | Slightly more fluent |

---

## Cost projection

At 1,000 queries/month (pilot scale):
- gpt-4o-mini: ~$1/month
- gpt-4o: ~$15/month (14× more for marginal quality gain)

At 50,000 queries/month (growth):
- gpt-4o-mini: ~$50/month
- gpt-4o: ~$750/month

---

## When to revisit

- After 50 real customer queries from first pilot tenant
- If hybrid_eval drops below 80%
- If a customer explicitly reports narrative quality as the blocker (not SQL accuracy)
- If OpenAI releases a smaller model that beats mini on VN quality

---

## Implementation note

The model is hardcoded in `backend/fusion.py:fuse_responses()` as `"gpt-4o-mini"`. To implement the per-org/per-plan override:

1. Add `FUSION_MODEL: str = "gpt-4o-mini"` to `backend/config.py` Settings
2. In `fuse_responses()`, replace hardcoded string with `settings.FUSION_MODEL`
3. Per-org override: check `org.get("fusion_model_override")` field

**No code change should happen until measurement confirms benefit.** This document is the decision gate.
