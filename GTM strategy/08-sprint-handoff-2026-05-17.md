# Sprint Handoff — 6 tasks (4-5 engineering days)
## Year 1 Control Plane Foundation · 2026-05-17

> **Cho bạn dev (cold-start):** Mỗi task dưới đây tự đứng được — không cần đọc context conversation trước. Đọc từ trên xuống, làm theo thứ tự. Sau mỗi task chạy verify trước khi commit. Hỏi PM nếu acceptance criteria không rõ; **không tự ý nới lỏng AC** để pass nhanh.
>
> **Sequencing (làm tuần tự):** Task 1 (S0) → Task 2 (F-SEM.1) → Task 3 (F-GOV.1) → Task 4 (F-TRUST.2) → Task 5 (F-AGENT.1) → Task 6 (F-MCP.1)
>
> **Lý do thứ tự:** S0 đầu vì block external pilot claims. F-SEM.1 ngay sau để CI lock-down semantic regressions. F-GOV.1 validate production readiness. F-TRUST.2 và 2 spike còn lại (F-AGENT/F-MCP) song song được.
>
> **Working directory:** `ptsc-chat-data/` — tất cả lệnh chạy từ đây trừ khi nói khác. Python venv: `.venv/bin/python` và `.venv/bin/pytest`.
>
> **Coding principles (CLAUDE.md):** Think before coding · Simplicity first · Surgical changes · Goal-driven verification. Không refactor adjacent code. Không thêm error handling cho scenario impossible.

---

## Task 1 — S0: Fix Heavy Industry eval regression

**Effort:** 1-2 ngày · **Status:** 🔴 P0 · **Owner:** Backend

### Goal
`tests/eval/heavy_industry_eval.py` hiện 4/6 PASS (66.7%) → đưa lên **≥5/6 PASS (≥80%)**. Đây là blocker cho external pilot claims (Luxta).

### Context
- **Branch:** `v7-fast-track`
- **2 failing questions (theo audit 2026-05-17):**
  - **Q3:** expected columns billing/AR; actual columns trả về là `project_name`, `period`, `cost`, `cost_prev_month`, `cost_change_pct`
  - **Q4:** expected cost columns; actual columns trả về là `project_name`, `contract_progress`
- **Files liên quan:**
  - Test: [ptsc-chat-data/tests/eval/heavy_industry_eval.py](ptsc-chat-data/tests/eval/heavy_industry_eval.py)
  - Template: [ptsc-chat-data/templates/heavy_industry/](ptsc-chat-data/templates/heavy_industry/) (metrics.yml, schema.sql, starter_questions.json)
  - Planner: [ptsc-chat-data/backend/planner.py](ptsc-chat-data/backend/planner.py) + planner_intent.py + planner_sql.py
  - Cache version: [ptsc-chat-data/backend/cache.py](ptsc-chat-data/backend/cache.py:9) — `CACHE_KEY_VERSION`
- **3 nguyên nhân khả dĩ (phải tự diagnose):**
  - (a) **Planner intent drift:** intent detect sai → SQL không generate đúng columns
  - (b) **Template schema drift:** metrics.yml/schema.sql thiếu mapping cho metric mong đợi
  - (c) **Eval expectation drift:** test yêu cầu cột mà semantic không còn — chỉ relax test nếu SME confirm (PM/Brian)

### Acceptance criteria
- [ ] `cd ptsc-chat-data && .venv/bin/python tests/eval/heavy_industry_eval.py` → **≥80% PASS** (ít nhất 5/6)
- [ ] `cd ptsc-chat-data && .venv/bin/python scripts/verify_demo_9q_local.py` → **9/9 PASS** (không regression)
- [ ] `cd ptsc-chat-data && .venv/bin/python tests/eval/commerce_logistics_eval.py` → vẫn 6/6 PASS
- [ ] `cd ptsc-chat-data && .venv/bin/python tests/eval/real_estate_services_eval.py` → vẫn 6/6 PASS
- [ ] `cd ptsc-chat-data && .venv/bin/python tests/eval/hybrid_eval.py` → vẫn 15/15 PASS
- [ ] `cd ptsc-chat-data && .venv/bin/pytest tests/backend -q` → vẫn 696 passed, 23 skipped
- [ ] Nếu thay đổi planner/SQL/KPI semantics → **bump `CACHE_KEY_VERSION`** trong `backend/cache.py:9` (ví dụ `sql-v22-planner-split` → `sql-v23-heavy-eval-fix`)
- [ ] Commit message ghi rõ root cause (a/b/c), không paper over

### Steps
1. **Reproduce:** chạy `.venv/bin/python tests/eval/heavy_industry_eval.py` và đọc output Q3+Q4. Capture expected vs actual columns chính xác.
2. **Đọc test:** mở `tests/eval/heavy_industry_eval.py`, tìm Q3+Q4 — xem expected_columns hoặc validation logic.
3. **Trace planner cho mỗi câu hỏi:**
   - Run script ngắn (hoặc dùng test fixture) để gọi `build_query_plan(question, ...)` cho Q3 và Q4
   - Inspect intent, mode, KPIs detect được
   - Xem có khớp expected dimension/metric không
4. **Quyết định root cause** trước khi sửa:
   - Nếu (a) planner drift → fix detection rules trong `planner_intent.py` (DEFAULT_KPI_BY_INTENT, KPI_KEYWORDS)
   - Nếu (b) template drift → cập nhật `templates/heavy_industry/metrics.yml` (thiếu metric cho billing/AR hoặc cost dimension)
   - Nếu (c) eval drift → hỏi PM (Brian) trước khi relax test
5. **Smallest fix:** thay đổi 1 file ở 1 nơi nếu có thể. Không refactor lan rộng.
6. **Verify FULL matrix** (cả 4 evals + demo 9q + pytest) trước khi commit.
7. **Cache key bump** nếu touched planner/SQL/KPI semantics.
8. **Commit format:**
   ```
   fix(eval): heavy_industry eval Q3+Q4 cols — <root cause summary>
   
   - <what changed>
   - heavy_industry_eval: 4/6 → 5/6 (or 6/6)
   - Bumped CACHE_KEY_VERSION → <new>
   ```

### Verify (chạy theo thứ tự)
```bash
cd ptsc-chat-data
.venv/bin/python tests/eval/heavy_industry_eval.py
.venv/bin/python tests/eval/commerce_logistics_eval.py
.venv/bin/python tests/eval/real_estate_services_eval.py
.venv/bin/python tests/eval/hybrid_eval.py
.venv/bin/python scripts/verify_demo_9q_local.py
.venv/bin/pytest tests/backend -q
.venv/bin/python scripts/check_schema_sync.py
```

### Out-of-scope
- ❌ Đổi eval acceptance criteria (chỉ fix code; relax test cần PM/SME approve)
- ❌ Refactor planner, prompt, hoặc cache architecture
- ❌ Đụng frontend
- ❌ Commerce / Real Estate templates (chỉ verify chúng vẫn xanh)

---

## Task 2 — F-SEM.1: Semantic release gate

**Effort:** 0.5 ngày · **Status:** 🔴 P0 sau khi S0 xong · **Owner:** Backend + DevOps

### Goal
Lock semantic regressions vào CI/PR template để không bao giờ ship lại scenario như S0 (eval rớt mà không biết). **Phải chạy sau S0 vì cần Heavy eval xanh để add lại vào CI matrix.**

### Context
- **Đã có:** [ADR-001](ptsc-chat-data/docs/adr/ADR-001-cache-key-versioning-protocol.md) định nghĩa cache-key bump rule
- **Cần check:** `.github/workflows/` có eval matrix nào không, đang gate template nào
- **Cần check:** `.github/PULL_REQUEST_TEMPLATE.md` đã tồn tại chưa
- **Templates đang ship:** heavy_industry, commerce_logistics, real_estate_services + _shared overlay
- **Demo gate:** `scripts/verify_demo_9q_local.py` (9 câu hỏi gold standard)

### Acceptance criteria
- [ ] PR template (`.github/PULL_REQUEST_TEMPLATE.md`) có checklist cho semantic-change PRs:
  - [ ] Có bump `CACHE_KEY_VERSION` không (nếu touched planner/SQL/KPI/prompt)?
  - [ ] `verify_demo_9q_local.py` 9/9 PASS chưa?
  - [ ] Template evals (heavy/commerce/real_estate/hybrid) liên quan vẫn PASS chưa?
  - [ ] Schema sync check chưa (`check_schema_sync.py`)?
- [ ] CI workflow chạy ALL 4 evals (heavy_industry, commerce_logistics, real_estate_services, hybrid) + demo_9q + pytest backend
- [ ] Trigger gate trên PRs touching: `backend/planner*.py`, `backend/cache.py`, `backend/semantic*.py`, `backend/prompts/`, `templates/*/metrics.yml`, `templates/*/schema.sql`
- [ ] Document rule trong `ptsc-chat-data/docs/CI_SEMANTIC_GATE.md` (mới) — ai cần đọc, khi nào cần SME approval

### Steps
1. **Inspect CI:** `ls -la .github/workflows/` và đọc file YAML hiện tại. Nếu chưa có eval gate, tạo `eval-matrix.yml`.
2. **PR template:** tạo `.github/PULL_REQUEST_TEMPLATE.md` (hoặc cập nhật nếu có). Format ngắn gọn:
   ```markdown
   ## Summary
   <1-3 bullets>

   ## Semantic-change checklist (nếu touched planner/SQL/KPI/prompts/templates)
   - [ ] Bumped `CACHE_KEY_VERSION` in backend/cache.py
   - [ ] Demo 9Q passes: `python scripts/verify_demo_9q_local.py` → 9/9
   - [ ] Relevant template eval passes: <heavy/commerce/real_estate/hybrid>
   - [ ] Schema sync clean: `python scripts/check_schema_sync.py`
   - [ ] SME/PM approved metric formula or grain change (if applicable)

   ## Test plan
   - [ ] ...
   ```
3. **Workflow YAML:** thêm jobs chạy 4 evals + demo + pytest. Trigger trên paths affected (xem AC).
4. **Doc:** `docs/CI_SEMANTIC_GATE.md` giải thích rule, link tới ADR-001.

### Verify
```bash
cd ptsc-chat-data
# Lint YAML
yamllint .github/workflows/*.yml 2>/dev/null || python -c "import yaml; yaml.safe_load(open('.github/workflows/eval-matrix.yml'))"
# PR template visible
test -f .github/PULL_REQUEST_TEMPLATE.md && echo "PR template OK"
test -f docs/CI_SEMANTIC_GATE.md && echo "Doc OK"
```

### Out-of-scope
- ❌ Đổi CI vendor (Railway, Vercel, GitHub Actions — giữ nguyên)
- ❌ Implement semantic-change auto-detection (manual checklist đủ cho v1)
- ❌ Đụng existing test files

---

## Task 3 — F-GOV.1: Production governance smoke

**Effort:** 1 ngày · **Status:** 🔴 P0 trước external pilots · **Owner:** Backend + DevOps

### Goal
End-to-end smoke script chạy qua tenant lifecycle để chứng minh governance runtime (auth, RBAC, audit, billing) hoạt động đúng trong production-like env. Output: 1 script tự động + 1 runbook doc.

### Context
- **Endpoints liên quan (xem [docs/API.md](ptsc-chat-data/docs/API.md) hoặc grep `@router.` trong [backend/routers/](ptsc-chat-data/backend/routers/)):**
  - `POST /api/auth/post-signup` — tạo org + admin
  - `POST /api/orgs/current/template` — apply template
  - `POST /api/orgs/current/data/import` — upload Excel
  - `POST /api/query` — chạy query
  - `POST /api/feedback` — submit thumbs up/down
  - `GET /api/orgs/current/export` — export org bundle (admin-only)
  - `DELETE /api/orgs/current` — delete org (admin-only)
  - `POST /api/orgs/current/audit/prune` — prune audit log (admin-only)
  - `POST /api/webhooks/stripe` — Stripe webhook
- **Audit log:** xem [backend/routers/_audit.py](ptsc-chat-data/backend/routers/_audit.py) — `_append_audit_log()` ghi tenant_id/user/action/source mỗi step
- **RBAC:** non-admin role không được export/delete (test cụ thể)
- **Env:** chạy trên staging (Railway) hoặc local SQLite — KHÔNG production live trừ khi PM approve

### Acceptance criteria
- [ ] Script: `ptsc-chat-data/scripts/governance_smoke.py` chạy được standalone với env staging
- [ ] Script provision 1 test tenant (org_id ngẫu nhiên: `smoke-<timestamp>`)
- [ ] Script chạy hết 8 bước (signup → template → import → query → feedback → export → delete → audit prune) — assert mỗi bước thành công
- [ ] Sau mỗi bước, script query `audit_log` table và assert row mới với đúng tenant_id/user/action
- [ ] **RBAC test:** script tạo non-admin user, thử export/delete → expect HTTP 403
- [ ] **Stripe webhook replay:** trigger 1 event 2 lần qua `stripe trigger`, assert state chỉ apply 1 lần (idempotency)
- [ ] Script exit code 0 nếu tất cả pass, non-zero nếu fail
- [ ] Runbook: `ptsc-chat-data/docs/runbook/production-smoke-2026-05-17.md` ghi lại:
  - Khi nào chạy (trước mỗi prod deploy)
  - Cách chạy (env vars, command)
  - Output mong đợi
  - Cách diagnose nếu fail
- [ ] Cleanup: script xóa tenant test sau khi xong (để smoke chạy lặp lại được)

### Steps
1. **Inspect existing tests** để hiểu API contracts:
   - `tests/backend/test_auth_billing_org_scaffold.py` — signup pattern
   - `tests/backend/test_workspace_import_commit.py` — import pattern
   - `tests/backend/test_privacy_and_billing_webhooks.py` — export/delete pattern
   - `tests/backend/test_audit_retention.py` — audit assertions
2. **Tạo script `scripts/governance_smoke.py`:**
   - Dùng `httpx` (đã trong .venv) để gọi API endpoints
   - Mỗi step: gọi endpoint → assert HTTP 200 → query audit_log → assert row mới
   - Sử dụng env var `SMOKE_BASE_URL` (default `http://localhost:8000`) và `SMOKE_API_KEY`
   - Generate tenant_id, user_id, session_id từ uuid
3. **Stripe webhook section:** dùng `stripe-cli` hoặc mock payload với HMAC signature. Có thể stub `STRIPE_WEBHOOK_SECRET` để test idempotency dedup.
4. **RBAC section:** tạo user role="Finance Viewer", gọi export endpoint → expect 403.
5. **Cleanup:** DELETE /api/orgs/current at end (admin token).
6. **Runbook:** doc đơn giản theo template:
   ```markdown
   # Production Smoke — 2026-05-17

   ## When to run
   - Trước mỗi prod deploy
   - Sau mỗi schema migration
   - Trước onboard external pilot

   ## How to run
   ```bash
   export SMOKE_BASE_URL=https://api.orca.thegeng.com
   export SMOKE_API_KEY=<key>
   python scripts/governance_smoke.py
   ```

   ## Expected output
   ...

   ## On failure
   - Step 1 fails → check Supabase auth + create_org_with_admin
   - Step 2 fails → check template_catalog + apply_template_to_org
   - ...
   ```

### Verify
```bash
cd ptsc-chat-data

# Start backend local
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 &
SERVER_PID=$!
sleep 3

# Run smoke
.venv/bin/python scripts/governance_smoke.py
SMOKE_EXIT=$?

# Cleanup
kill $SERVER_PID
test $SMOKE_EXIT -eq 0 && echo "SMOKE PASS" || echo "SMOKE FAIL"
test -f docs/runbook/production-smoke-2026-05-17.md && echo "Runbook OK"
```

### Out-of-scope
- ❌ Run trên production live (staging only; PM approve nếu cần prod)
- ❌ Add to CI (script chạy manual trước deploy, không phải mỗi PR)
- ❌ Load testing (đó là F-GOV.2, separate task)
- ❌ Frontend test (script chỉ chạy API)

---

## Task 4 — F-TRUST.2: Fusion model policy

**Effort:** 0.5 ngày · **Status:** ⚪ PM decision needed · **Owner:** Backend

### Goal
Data-driven decision: dùng `gpt-4o-mini` (default) hay `gpt-4o` cho hybrid SQL+RAG fusion narrative. Output: 1 comparison script + 1 decision doc.

### Context
- **Hybrid eval hiện tại:** [tests/eval/hybrid_eval.py](ptsc-chat-data/tests/eval/hybrid_eval.py) — 15/15 PASS với `gpt-4o-mini`, P95 latency 10ms (rất nhanh, có thể không gọi LLM cho hầu hết case)
- **Fusion module:** [backend/fusion.py](ptsc-chat-data/backend/fusion.py) — function `fuse_responses(question, fusion)` gọi LLM để merge SQL + RAG answer thành narrative
- **Model config:** grep `gpt-4o-mini\|gpt-4o\|FUSION_MODEL\|fusion_model` trong `backend/config.py` để tìm env var
- **Cost reference (OpenAI pricing 2026):**
  - `gpt-4o-mini`: ~$0.15/1M input tokens, ~$0.60/1M output → ~$0.001/query average
  - `gpt-4o`: ~$2.50/1M input, ~$10/1M output → ~$0.015/query average (15-16× cost)

### Acceptance criteria
- [ ] Script: `ptsc-chat-data/scripts/compare_fusion_models.py` chạy 20 câu hỏi VN hybrid qua cả 2 models
- [ ] Output CSV/markdown table với cột:
  - question (truncated)
  - mini_pass (bool)
  - 4o_pass (bool)
  - mini_quality (1-5, manual rate)
  - 4o_quality (1-5, manual rate)
  - mini_latency_ms
  - 4o_latency_ms
  - mini_cost_usd
  - 4o_cost_usd
- [ ] Aggregate metrics: accuracy %, avg quality, P50/P95 latency, total cost
- [ ] Decision doc: `ptsc-chat-data/docs/decisions/fusion-model-policy.md` với:
  - Side-by-side metrics
  - Recommendation (default by plan/domain/risk)
  - Cost/quality trade-off math
- [ ] **No code change** trong production fusion module (decision doc only)

### Steps
1. **Identify 20 questions:** dùng `hybrid_eval` golden set (15) + bổ sung 5 câu hỏi VN khó (margin causal, multi-period compare, ambiguous KPI) — chọn từ `tests/eval/heavy_industry_eval.py` hoặc `templates/heavy_industry/starter_questions.json`.
2. **Tạo script `scripts/compare_fusion_models.py`:**
   - Loop qua 20 câu hỏi
   - Mỗi câu: chạy hybrid pipeline 2 lần (mini, 4o) — override model env var
   - Capture: response text, latency (time.perf_counter), tokens used (từ observability)
   - Compute cost từ tokens × per-1M price
3. **Manual review:** mở từng response narrative, rate 1-5 trên VN quality (grammar, business-natural, completeness).
4. **Aggregate:** in bảng tổng kết.
5. **Write decision doc** theo format:
   ```markdown
   # Fusion Model Policy — 2026-05-17

   ## TL;DR
   Default: `<gpt-4o-mini | gpt-4o>`. Switch to `<other>` for `<conditions>`.

   ## Metrics (20 VN hybrid questions)
   | Metric | gpt-4o-mini | gpt-4o |
   |---|---|---|
   | Accuracy | X/20 | Y/20 |
   | Avg quality (1-5) | a.b | c.d |
   | P50 latency | XXX ms | YYY ms |
   | P95 latency | ... | ... |
   | Total cost (20 Qs) | $0.0X | $0.YY |

   ## Recommendation
   <Concrete policy: default by plan/domain/risk>

   ## Trade-offs
   - Cost: 4o ~15× more expensive
   - Quality delta: ...
   - Latency delta: ...

   ## When to revisit
   - After 50 real customer queries
   - If hybrid_eval drops below 80%
   ```

### Verify
```bash
cd ptsc-chat-data
.venv/bin/python scripts/compare_fusion_models.py > docs/decisions/fusion-model-comparison-raw.txt
test -f docs/decisions/fusion-model-policy.md && cat docs/decisions/fusion-model-policy.md
```

### Out-of-scope
- ❌ Đổi default model trong production (PM/Tech Lead implement based on recommendation)
- ❌ Compare với non-OpenAI models (Anthropic, Gemini) — Year 2 backlog
- ❌ Tune prompts — chỉ swap model

---

## Task 5 — F-AGENT.1: Agent Capability Registry schema spike

**Effort:** 1 ngày · **Status:** ⚪ Design doc only · **Owner:** Backend + PM

### Goal
Design (schema + storage) cho Agent Capability Registry. **Không runtime implementation trong Year 1** — chỉ ADR + schema draft + mapping cho 5 ORCA capabilities hiện có. Reference: [Commercialization Strategy.md](GTM%20strategy/Commercialization%20Strategy.md) §6.

### Context
- **6 moats:** Agent Identity & Capability Registry là moat #6
- **Existing ORCA capabilities to model as first registry entries:**
  1. **SQL Analytics** (POST /api/query)
  2. **RAG Search** (POST /api/rag/search)
  3. **Template Apply** (POST /api/orgs/current/template)
  4. **Data Import** (POST /api/orgs/current/data/import)
  5. **Export/Delete** (GET /api/orgs/current/export, DELETE /api/orgs/current)
- **ADR pattern:** xem [docs/adr/ADR-001](ptsc-chat-data/docs/adr/ADR-001-cache-key-versioning-protocol.md) làm template
- **Audit log:** schema reference trong [backend/operational_store.py](ptsc-chat-data/backend/operational_store.py) — đã có tenant_id, user_id, action, source

### Acceptance criteria
- [ ] ADR file: `ptsc-chat-data/docs/adr/ADR-014-agent-capability-registry.md` theo format ADR-001..013
- [ ] Schema bao gồm các fields:
  - `name` (unique identifier, e.g. `orca.query`)
  - `display_name` (human-friendly)
  - `description` (purpose statement)
  - `owner` (team or person responsible)
  - `permissions` (list of scopes: `read:billing`, `write:audit`, etc.)
  - `restrictions` (e.g. `cannot_export_payroll`)
  - `reliability_score` (0-100, computed from audit history)
  - `cost_profile` (avg cost per call USD)
  - `audit_history_ref` (foreign key or pointer to audit_log)
  - `version` (semver)
  - `created_at`, `updated_at`
- [ ] **Storage decision:** DB table vs YAML vs both — document trade-offs
- [ ] **5 existing ORCA capabilities** mapped as concrete registry entries (full YAML/SQL example)
- [ ] ADR-014 link added to `docs/adr/README.md` index
- [ ] **No runtime code** — pure docs

### Steps
1. Đọc [Commercialization Strategy.md](GTM%20strategy/Commercialization%20Strategy.md) §6 (lines 181-216).
2. Đọc 2 ADR gần nhất để hiểu format: [ADR-012](ptsc-chat-data/docs/adr/ADR-012-planner-module-split.md), [ADR-013](ptsc-chat-data/docs/adr/ADR-013-main-router-split.md).
3. Draft schema:
   - Option A: SQLite/Postgres table — pros: queryable, joinable với audit_log
   - Option B: YAML (`registry/capabilities.yaml`) — pros: version-controlled, reviewable
   - Option C: hybrid — YAML source-of-truth, DB cache for runtime
4. Map 5 capabilities (cụ thể, đầy đủ fields).
5. Document decision rationale.
6. Cập nhật `docs/adr/README.md` index table.

### ADR template skeleton
```markdown
# ADR-014: Agent Capability Registry v0 — schema + storage

- **Status:** Proposed (Year 1 design only)
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen (+ contributors)

## Context
ORCA Year 1 north-star (Commercialization Strategy §6) requires an Agent
Identity & Capability Registry as one of six moats. Year 1 scope: design
+ inventory only; runtime governance comes in Year 2.

## Decision
<storage choice + schema>

## Consequences
- Positive: ...
- Negative: ...
- Future work: runtime enforcement (Year 2), agent reliability scoring (Year 2)

## Alternatives considered
- DB table only
- YAML only
- External registry vendor

## References
- Commercialization Strategy §6
- Backend audit_log schema in backend/operational_store.py
```

### Verify
```bash
cd ptsc-chat-data
test -f docs/adr/ADR-014-agent-capability-registry.md && echo "ADR file OK"
grep -q "ADR-014" docs/adr/README.md && echo "Index updated"
# Format check vs ADR-001
diff <(head -10 docs/adr/ADR-001-*) <(head -10 docs/adr/ADR-014-*) | grep -v "^[0-9]" || echo "Header format consistent"
```

### Out-of-scope
- ❌ Implement registry runtime (Year 2)
- ❌ Build admin UI for registry
- ❌ Agent reliability scoring algorithm

---

## Task 6 — F-MCP.1: MCP Gateway architecture spike

**Effort:** 1 ngày · **Status:** ⚪ Design doc only · **Owner:** Tech Lead + PM

### Goal
Architecture note giải thích cách external agents (Claude/OpenAI/copilots) gọi ORCA như governed tools thay vì gọi enterprise systems trực tiếp. **Year 1: design only**, PM quyết định Year 1 prototype hay Year 2 backlog.

### Context
- **6 moats:** MCP Gateway support Cross-Agent Orchestration (moat #4)
- **MCP spec:** Model Context Protocol — Anthropic's open standard for AI tools (https://modelcontextprotocol.io). Đọc spec ngắn để hiểu tool definition format, transport, auth.
- **3 first tools to expose:**
  - `orca.query` — analytics query (wraps POST /api/query)
  - `orca.rag.search` — document search (wraps POST /api/rag/search)
  - `orca.semantic.lookup` — get metric definition (new endpoint or wrap existing semantic registry)
- **Existing auth:** Supabase JWT, see [backend/auth.py](ptsc-chat-data/backend/auth.py) + [routers/_deps.py](ptsc-chat-data/backend/routers/_deps.py)

### Acceptance criteria
- [ ] ADR file: `ptsc-chat-data/docs/adr/ADR-015-mcp-gateway-architecture.md`
- [ ] Architecture diagram (text/ASCII or Mermaid) showing:
  - External agent (Claude/OpenAI) → MCP transport → ORCA gateway → existing routers
  - Auth flow (token → org_id propagation)
  - Policy enforcement points (RBAC, rate limit, audit log)
- [ ] **3 tool definitions** with full schema (input params, output, error codes, auth scope, audit fields)
- [ ] **Auth flow** documented: how external agent authenticates (OAuth2 vs API key vs JWT), how org_id flows
- [ ] **Policy flow** documented: where RBAC checks, where audit log writes, where rate limit applies
- [ ] **PM decision point** clearly labeled: Year 1 prototype (= small implementation effort estimate) or Year 2 backlog (= defer)
- [ ] ADR-015 link added to `docs/adr/README.md` index
- [ ] **No runtime code**

### Steps
1. Đọc [Commercialization Strategy.md](GTM%20strategy/Commercialization%20Strategy.md) §4 (lines 119-145) — Cross-Agent Orchestration Graph.
2. Đọc MCP spec basics — focus trên: tool definition format, transport options (stdio vs HTTP), auth.
3. Map 3 ORCA endpoints → MCP tools:
   - `POST /api/query` → tool `orca.query(question: str, persona_id?: str, session_id?: str) → QueryResponse`
   - `POST /api/rag/search` → tool `orca.rag.search(question: str, top_k?: int, doc_types?: list[str]) → list[RagHit]`
   - New: `orca.semantic.lookup(metric_name: str) → MetricDefinition` (read from semantic registry)
4. Define auth: external agent gets a scoped JWT/API key tied to org_id → gateway extracts → propagates to routers as if it's a normal user request
5. Define policy: same RBAC + rate limit + audit log as REST API (gateway = thin adapter)
6. Document trade-offs:
   - Stdio MCP vs HTTP MCP
   - JWT vs API key
   - Sync vs async tool execution
7. **PM decision section** at end:
   - Option A (Year 1 prototype): ~5-7 days effort, ships orca.query as MCP tool, validates architecture
   - Option B (Year 2 backlog): documented but not built; revisit when first MCP-using partner appears

### ADR template skeleton
```markdown
# ADR-015: MCP Gateway architecture — external agent governance

- **Status:** Proposed (Year 1 architecture only; runtime TBD per PM)
- **Date:** 2026-05-17
- **Deciders:** Brian Nguyen (+ Tech Lead)

## Context
Commercialization Strategy §4 (Cross-Agent Orchestration) requires ORCA
to coordinate external agents. The MCP gateway is the entry point for
external agents to access ORCA's governed tools instead of touching
enterprise systems directly.

## Decision
<gateway architecture summary>

## Tool definitions
### orca.query
...
### orca.rag.search
...
### orca.semantic.lookup
...

## Auth flow
<diagram>

## Policy enforcement
<RBAC + rate limit + audit log integration>

## PM Decision Point
- [ ] Year 1: prototype (~5-7 days)
- [ ] Year 2: backlog

## Consequences
...

## Alternatives considered
- Custom HTTP API (no MCP standard adoption)
- Vendor-specific integrations (OpenAI Functions, Anthropic Tools)

## References
- Commercialization Strategy §4
- MCP spec: https://modelcontextprotocol.io
- ADR-014 (capability registry) — registry feeds gateway tool list
```

### Verify
```bash
cd ptsc-chat-data
test -f docs/adr/ADR-015-mcp-gateway-architecture.md && echo "ADR file OK"
grep -q "ADR-015" docs/adr/README.md && echo "Index updated"
grep -c "^##" docs/adr/ADR-015-*.md  # Should have ≥7 sections (Status, Context, Decision, Tools, Auth, Policy, Consequences, Alternatives, References)
```

### Out-of-scope
- ❌ Implement gateway runtime (PM decision required)
- ❌ Build OAuth2 server (use existing Supabase JWT first)
- ❌ Wrap all ORCA endpoints (only 3 priority tools)

---

## After all 6 tasks — final verify

```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q
# Expected: 696 passed, 23 skipped (baseline preserved)

.venv/bin/python scripts/verify_demo_9q_local.py
# Expected: 9/9 PASS

.venv/bin/python tests/eval/heavy_industry_eval.py
# Expected: ≥5/6 PASS (≥80%)

.venv/bin/python tests/eval/commerce_logistics_eval.py
# Expected: 6/6 PASS

.venv/bin/python tests/eval/real_estate_services_eval.py
# Expected: 6/6 PASS

.venv/bin/python tests/eval/hybrid_eval.py
# Expected: 15/15 PASS

# New artifacts must exist:
test -f .github/PULL_REQUEST_TEMPLATE.md
test -f docs/CI_SEMANTIC_GATE.md
test -f scripts/governance_smoke.py
test -f docs/runbook/production-smoke-2026-05-17.md
test -f scripts/compare_fusion_models.py
test -f docs/decisions/fusion-model-policy.md
test -f docs/adr/ADR-014-agent-capability-registry.md
test -f docs/adr/ADR-015-mcp-gateway-architecture.md
```

## Commit strategy

Recommend **6 separate commits**, one per task, to ease revert:

1. `fix(eval): heavy_industry eval Q3+Q4 — <root cause>` (Task 1)
2. `ci: add semantic release gate + PR template` (Task 2)
3. `feat(ops): production governance smoke script + runbook` (Task 3)
4. `docs(decisions): fusion model policy comparison + recommendation` (Task 4)
5. `docs(adr): ADR-014 agent capability registry schema spike` (Task 5)
6. `docs(adr): ADR-015 MCP gateway architecture spike` (Task 6)

**Per [CLAUDE.md](CLAUDE.md):** never amend, never `--no-verify`, never force-push. If pre-commit hook fails, fix root cause + new commit.

---

## Questions for CTO/PM (gửi lại nếu blocker)

- Task 1: Nếu Q3/Q4 root cause là (c) eval drift, cần PM approve relax test trước.
- Task 3: Chạy trên staging hay local SQLite first? (Default: local first, staging sau.)
- Task 4: Cần OPENAI_API_KEY cho gpt-4o (chi phí ~$0.30 cho 20 Qs × 2 models — small).
- Task 6: Tool `orca.semantic.lookup` chưa có endpoint — design only or build minimal stub?

---

**End of handoff.** Khi xong tất cả 6 tasks, ping CTO để review + plan sprint tiếp theo (likely: F-CONN.1 PM decision, F-SEM.2 metric fields, F-TRUST.1 evidence package, F-GOV.2 load test).
