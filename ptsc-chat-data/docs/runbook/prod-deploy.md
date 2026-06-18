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

Verified 2026-06-18: branch protection requires **12** status checks before a normal
merge to `v7-fast-track` — lint, backend-tests, frontend-tests, backend-tests-postgres,
the SQLite demo, schema-sync, hybrid-eval, the four template-evals, and **`gitleaks`**
(the secret scan, added as a required check 2026-06-18). Keep the independent CTO
local-gate run in step 2: it verifies the exact sprint branch and catches environment
differences.

> **Gotcha — required-check context = the *job* name, not the workflow name.** The secret
> scan lives in the `secret-scan` *workflow* but its check-run is named `gitleaks` (the
> job). A required status check matches the job name; requiring `"secret-scan"` would have
> matched no run and **silently blocked every merge**. When adding a required check, read
> the exact name from `gh api repos/<owner>/<repo>/commits/<sha>/check-runs --jq '.check_runs[].name'`.

One owner-controlled gap remains: branch protection has `enforce_admins=false` **and
direct pushes to `v7-fast-track` are allowed (no required PR)**. Required checks gate
*PR merges*, not admin direct-pushes — so an admin can still `git push` straight to v7,
which **auto-deploys to prod before CI completes** (observed twice on 2026-06-17:
health 200 while `ptsc-chat-data-ci` was still `in_progress`). Closing it = `enforce_admins=true`
+ require PRs (heavier workflow), or gate the Railway deploy on CI success (cleaner, keeps
direct-push). Until then, the CTO local-gate + sprint-branch CI (step 2) is the real
safety net. Developers still never push directly to `v7-fast-track`.

## Rollback

```bash
# Backend: redeploy a previous successful deployment from the Railway dashboard,
# or `railway down` removes the most recent (use with care — prod).
# Frontend:
cd frontend && npx --yes vercel rollback
```

Fastest safe rollback for a bad code deploy: `git revert <merge-sha>` on v7 and push
(re-triggers a clean deploy of the reverted tree).
