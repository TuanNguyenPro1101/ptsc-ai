# Repo Housekeeping Smoke — 2026-06-09

Branch: `chore/repo-housekeeping`  
Base: `origin/v7-fast-track` @ `872e638`

## Scope

- Moved one-time sprint/CTO review briefs from `docs/*.md` to `docs/sprints/`.
- Removed the dead repo-root AI Studio/Vite scaffold after confirming deploy roots.
- Removed local iCloud duplicate frontend env examples (`.env 2.example` through `.env 8.example`).
- Pruned `MEMORY.md` §6 current-state history in place.

## Deploy-Root Evidence

- Railway deploys the backend from `ptsc-chat-data`:
  - `railway deployment list --json` on the linked project reports `configFile=/ptsc-chat-data/railway.toml`.
  - The deployment manifest reports `rootDirectory=/ptsc-chat-data` and `dockerfilePath=Dockerfile`.
- Vercel deploys the frontend from `ptsc-chat-data/frontend`:
  - `npx vercel project inspect orca-ai` reports `Root Directory ptsc-chat-data/frontend`, framework `Vite`, build command `npm run build`, output `dist`.
- Therefore the repository root is not a production build root.

## Verification

```text
.venv/bin/python scripts/check_mojibake.py
→ ✓ No mojibake detected.

test ! -e src && test ! -e package.json && test ! -e index.html && \
test ! -e metadata.json && test ! -e "logo orca.png" && \
test ! -e .env.example && test ! -e tsconfig.json && test ! -e vite.config.ts
→ root scaffold files absent

find ptsc-chat-data/docs/sprints -maxdepth 1 -type f | wc -l
→ 7
```

## Notes

- The brief expected 8 sprint/security documents, but the current tree contained 7 matching files; all 7 were moved.
- No runtime code, cache key, Railway config, or Vercel config changed.
- The untracked local fixture `ptsc-chat-data/scripts/test_data/ban_hang_t3_messy.xlsx` was intentionally left uncommitted.
