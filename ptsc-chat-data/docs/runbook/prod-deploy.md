# Production Deploy (ORCA AI) — the real flow

Authoritative procedure for shipping to **production**. Supersedes the generic
Docker/Cloud-Run examples in [../DEPLOYMENT.md](../DEPLOYMENT.md) (those are legacy).
For running locally see [local-dev-mac.md](local-dev-mac.md).

> **v7-fast-track auto-deploys to prod on every git push.** Only the CTO/owner
> merges to it. Dev work never pushes here directly (see AGENTS.md §5b.0).

## What deploys, and where

| Surface | Host | Trigger | Live URL |
|---|---|---|---|
| Backend (FastAPI) | **Railway** service `orca-ai` (project `orca_ai`, env `production`) | push to `v7-fast-track` → Docker build (`ptsc-chat-data/Dockerfile`, `pip install -r requirements.txt`) | `https://api.orca.thegeng.com` |
| Frontend (Vite/React) | **Vercel** project `orca-ai` | push to `v7-fast-track` | `https://orca.thegeng.com` · `https://www.thegeng.com` |

Both fire from the **same** push. No manual deploy step. `DATA_CONNECTOR=postgres`
(Supabase), `ENABLE_RAG=true`.

## Merge → deploy procedure (CTO only)

1. Dev delivers on a `sprint/*` or `feature/*` branch off v7 HEAD (never v7 itself).
2. **CTO re-runs every gate independently** (never trust dev "green"):
   ```bash
   cd ptsc-chat-data
   .venv/bin/python -m pytest tests/backend -q                  # ~1434 pass baseline
   docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
     .venv/bin/python -m pytest tests/backend -m postgres -q     # 57 pass
   .venv/bin/python scripts/check_schema_sync.py --all
   .venv/bin/python scripts/eval_sql_accuracy.py --strict
   .venv/bin/python scripts/verify_demo_9q_local.py              # 9/9; then `git restore '*.json'`
   cd frontend && npm run test:run && npm run build              # build, not just test
   .venv/bin/python -m ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402  # CI lint gate — DON'T skip (see below)
   ```
3. Bump `CACHE_KEY_VERSION` (`backend/cache.py`) if planner/SQL/KPI/prompt semantics changed.
4. **Dry-run the merge on a throwaway branch first** (v7 is prod):
   ```bash
   git fetch origin
   git checkout -b _dryrun-v7-merge origin/v7-fast-track
   git merge --no-ff <sprint-sha> -m "merge: <summary> into v7"   # v7 convention = --no-ff merge commit
   # re-run the gate suite on the merge commit, confirm clean
   ```
5. Push (fast-forward; the merge commit's first parent must == current `origin/v7-fast-track`):
   ```bash
   git push origin <merge-sha>:v7-fast-track
   ```
   This triggers the Railway + Vercel deploys.

## Feature flags = Railway env vars (NOT code)

Code defaults most optional features **OFF** (`backend/config.py`); prod **opts in**
via Railway → service → Variables. The exception is internal SQL+RAG fusion:
it is code-default ON but tier-gated to Growth/Business so Starter/Trial keep
single-modality SQL or RAG. Changing a var triggers a redeploy of the same commit.

**Current prod config (2026-06-05):**

| Var | Value | Meaning |
|---|---|---|
| `MARKITDOWN_ENABLED` | `true` | PDF/DOCX → clean markdown for RAG chunking + AI-import xlsx sidecar. Safe: dep in `requirements.txt`, **silent fallback** to old extractors on any failure. |
| `AI_EXCEL_IMPORT_ENABLED` | `true` | Premium AI column-mapping for messy Excel. Tier-gated. |
| `AI_EXCEL_IMPORT_TIERS` | *(unset)* → code default `growth,business` | **`starter` and `trial` are excluded** — AI import is growth/business only. |
| `ENABLE_SQL_RAG_FUSION` | *(unset)* → code default `true` | Premium fused answer for mixed SQL + RAG questions. Single SQL/RAG routes still work when locked. |
| `SQL_RAG_FUSION_TIERS` | *(unset)* → code default `growth,business` | **`starter` and `trial` fall back to the primary one-sided route** instead of fused answers. |
| `WEB_SEARCH_AGENT_ENABLED` | *(unset → false)* | Web search/fusion — **deferred, ship flag-off.** |
| `WEB_FUSION_ENABLED` | *(unset → false)* | " |
| `FIRECRAWL_ENABLED` | *(unset → false)* | URL→RAG via self-hosted Firecrawl — **deferred, ship flag-off.** |

Never set a flag's *value* secret. Do not enable `MCP_GATEWAY_ENABLED`. Stripe stays dormant.

## Verify a deploy (no Railway/Vercel dashboard needed)

```bash
# Backend (Railway CLI — installed, logged in as the project owner)
cd ptsc-chat-data
railway status                       # service Online, project orca_ai / production
railway deployment list              # latest row must be SUCCESS; note the id
railway deployment list --json       # → meta.commitHash must == the v7 merge SHA
railway variables --json             # confirm the 6 feature flags above (filter; do NOT print secrets)

# Frontend (Vercel CLI not globally installed → use npx)
cd frontend
npx --yes vercel ls --prod           # newest Production row = ● Ready
npx --yes vercel inspect <deploy-url>   # readyState READY, target production

# Health + version fingerprint (prod disables /openapi.json, so you can't list routes)
curl https://api.orca.thegeng.com/api/health          # → {"status":"ok"}
curl -o /dev/null -w "%{http_code}" -X POST https://api.orca.thegeng.com/api/orgs/current/data/import-ai-map
#   404 = OLD code still serving (build failed → check Railway)   401/405 = route exists = NEW code live
```

`railway logs -b <id>` (build) / `-d <id>` (runtime) — note: logs of a **REMOVED**
deployment are purged ("Deployment not found"); query the active SUCCESS one.

## CI and branch protection on v7

Verified 2026-06-18: CI is green and branch protection requires the lint, backend,
frontend, SQLite demo, Postgres, schema-sync, hybrid-eval, and four template-eval
checks before a normal merge to `v7-fast-track`. Keep the independent CTO local-gate
run in step 2: it verifies the exact sprint branch and catches environment differences.

Two owner-controlled gaps remain: `secret-scan` runs on every push/PR but is not yet a
required status check, and branch protection has `enforce_admins=false`. Until the owner
closes those gaps, an admin can bypass the merge gate. Developers still never push
directly to `v7-fast-track`.

## Deploy cadence & CI-cost discipline

GH Actions minutes are limited. **The cost driver is the NUMBER of PRs/merges to v7, not the size of the change** — because the `pull_request:` trigger in `ptsc-chat-data-ci.yml` runs the **full matrix on every PR to v7/main regardless of paths** (deliberate: path-filtered required checks would wedge a PR under branch protection). Every merge = one full CI run + one Railway/Vercel deploy, unavoidable. So minimize merges:

1. **One shipment = one PR = one CI run = one deploy.** Never split a batch across PRs. Bundle code + ALL its docs (audit briefs, `CLAUDE.md` cache pointer, the `CHANGELOG-prod.md` entry, `AGENTS.md` changes) into the batch's single PR.
2. **Never merge a docs-only change on its own.** A standalone docs PR still runs the full matrix + rebuilds Railway — a full deploy for zero product change.
3. **The serving-id / "LIVE" finalize is FOLD-FORWARD, never its own deploy.** `PR#`, merge-SHA, and the Railway serving-id are all unknowable until *after* merge+deploy, so a batch's `CHANGELOG-prod.md` entry can't be fully final at commit time. Write it in the batch marked *deploy-pending*; add the serving-id + `LIVE` marker as the **first edit of the NEXT batch's docs commit** (it rides that batch's single CI/deploy). Real-time LIVE proof = the deploy-verify report + the memory note. **The CHANGELOG "LIVE + serving-id" line lagging one batch is by design — zero cost.**
4. **Park interim docs on a holding branch, no PR.** A feature-branch push that touches `ptsc-chat-data/**` triggers the `push:` CI matrix; add `[skip ci]` to that commit to park it CI-free until it folds into the next batch's PR. (Root-only files — `CLAUDE.md`/`CHANGELOG-prod.md`/`AGENTS.md` — don't match the `push:` path filter, so a root-only branch push is already CI-free; but any *PR* to v7 runs the full matrix regardless.)
5. **Railway rebuilds on every v7 push** (no path filter by default). Separate one-time optimization: set the Railway `orca-ai` service **Watch Paths = `ptsc-chat-data/**`** so a root-docs push to v7 doesn't rebuild the backend.

> **Anti-pattern (2026-07-08, learned the hard way):** finalizing a batch's CHANGELOG `PENDING→LIVE` as a *separate step after* merge. It reverses the docs-first order, and under branch protection the finalize can't be pushed directly to v7 → prod docs stick at "PENDING". Fold it forward into the next batch instead. Also note: the direct-push in step 5 of "Merge → deploy procedure" above is now blocked by branch protection — merges go via a PR (`gh pr merge <n> --merge`) once required checks are green.

## Rollback

> **⚠️ NEVER "Redeploy" an OLD deployment from the Railway dashboard/CLI to recover.**
> Railway's redeploy re-runs *that deployment's exact commit* — an old row can be a
> months-stale commit, and it silently rolls prod back to that code, bypassing v7/CI.
> This turned a ~1h crash into a multi-hour outage on 2026-07-11 (redeployed a
> 2026-05-16 commit; QA then tested stale code — see `docs/incidents/2026-07-11-rag-index-startup-crash.md`).
> To restore, use one of the two below — both deploy the CURRENT v7 tree.

```bash
# Restore / redeploy the CURRENT v7 HEAD (does NOT roll back to an old commit):
railway redeploy --from-source --yes     # pulls the configured branch (v7) HEAD and builds it
# Frontend:
cd frontend && npx --yes vercel rollback
```

Fastest safe rollback for a bad code deploy: `git revert <merge-sha>` on v7 and push
(re-triggers a clean deploy of the reverted tree).
