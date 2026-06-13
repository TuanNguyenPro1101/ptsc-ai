# AGENTS.md — Hướng dẫn cho AI Coding Agents

> Dành cho: Cursor, Copilot, Codex, Gemini, và các AI coding agent khác làm việc trong repo này.
> Claude Code có CLAUDE.md riêng với nhiều context hơn — đọc cả hai nếu dùng Claude.

---

## 0. Đọc trước khi làm bất cứ thứ gì

Thứ tự bắt buộc:

1. `README.md` — tổng quan stack, quick start, endpoints
2. `AGENTS.md` (file này) — nguyên tắc + scope từng role
3. `CLAUDE.md` — critical rules, cascade points, current state
4. `MEMORY.md` — collective engineering memory: gotchas, known failure patterns, locked decisions, recent learnings. **Đọc §2 (Constraints), §3 (Known Failure Patterns), §8 (Anti-patterns) trước khi đụng planner/SQL/RAG/tenant code** — đây là những thứ agent hay quên và đã gây bug lặp lại.

Nếu chưa đọc cả bốn, **dừng lại**. Không bắt đầu bất kỳ task nào.

**Trước khi sửa luồng query/insight/chart**, đọc thêm `ptsc-chat-data/docs/ORCA_E2E_PIPELINE.md` (bản đồ request→response dựng từ source). Bài học lặp lại: fix ở tầng component (heuristic_plan / build_deterministic_sql / `_has_declared_metric_unit`) có thể PASS trong khi pipeline thật `run_pipeline` (LLM planner + vòng validate/correct + insight/fusion) vẫn FAIL — **luôn verify bằng `/api/query` thật**, và đừng monkeypatch chính hàm đang nghi lỗi trong test (sẽ che bug, để CI xanh mà prod đỏ).

> Lưu ý cascade quan trọng (xem MEMORY.md §3): pipeline được xây heavy_industry-first. Khi sửa cho template non-heavy (`commerce_logistics`, `real_estate_services`, `mechanical_manufacturing`), audit ĐỦ các tầng sinh SQL (metric catalog → prompt → deterministic builders → QUERY_COMPILER → LLM), đừng chỉ sửa prompt. Repro RAG/intent phải bật `ENABLE_RAG=true` (local mặc định false).

> Lưu ý setup local/prod (Mac): local manual-test hiện dùng frontend `http://localhost:5173` trỏ backend `http://localhost:8010/api`, auth header-mode (`VITE_AUTH_ENABLED=false`), user `codex@local`, org `default`, role `Admin`, template mặc định **heavy_industry + mock/sample data**. Không nhầm với prod: Railway/Vercel dùng Supabase JWT, `DATA_CONNECTOR=postgres`, tenant thật theo `orgs.industry` (có thể là mechanical/manufacturing), không mặc định heavy. Muốn test RAG/Web Fusion local phải bật flag tương ứng (`ENABLE_RAG=true`, `WEB_FUSION_ENABLED=true` + allowlist).

---

## 1. Khai báo vai trò

Ở đầu mỗi task, ghi rõ:

```
Role: <BE | FE | QA | DevOps | PM | BA | Designer>
Task: <mô tả 1 dòng>
Files in scope: <danh sách file/dir dự kiến chỉnh sửa>
```

Nếu task yêu cầu chạm vào file ngoài scope của role mình → **hỏi trước**.

---

## 2. Nguyên tắc làm việc (bắt buộc cho mọi role)

### 2.1 Suy nghĩ trước khi code
Trước khi implement bất cứ thứ gì không hiển nhiên:
- Nêu rõ các giả định
- Nếu có nhiều cách hiểu, trình bày tất cả — đừng chọn âm thầm
- Nếu không chắc, **hỏi** — đừng đoán

### 2.2 Tối giản — chỉ viết code giải quyết đúng vấn đề
- Không thêm feature ngoài yêu cầu
- Không tạo abstraction cho code dùng một lần
- 50 dòng đủ thì không viết 200
- Tự hỏi: "Senior engineer có gọi cái này là over-engineered không?" → Nếu có, đơn giản hóa

### 2.3 Thay đổi phẫu thuật — chỉ chạm vào thứ cần chạm
- Không cải thiện code lân cận, không reformat, không refactor thứ đang chạy tốt
- Giữ đúng style hiện tại dù bạn thích style khác
- Thấy dead code không liên quan → ghi chú báo owner, **không xóa**
- Mỗi dòng thay đổi phải trace được trực tiếp về yêu cầu

### 2.4 Định nghĩa done — chạy test trước khi báo xong
- "Fix the bug" = viết test reproduce được nó, rồi làm nó pass
- Baseline test suite phải xanh trước khi submit:
  ```bash
  cd ptsc-chat-data
  pytest tests/backend -q                 # ~1292 pass / 33 skip baseline (SQLite-only; needs sqlglot==25.34.1)
  cd frontend && npm run test:run         # ~137 pass baseline
  python scripts/verify_demo_9q_local.py  # 9/9 PASS (heavy regression)
  python scripts/check_schema_sync.py --all   # 4-template drift guard
  python scripts/eval_sql_accuracy.py --strict # SQL accuracy + non-heavy deterministic_rate
  ```
- **Nếu đụng SQL chạy trên prod** (deterministic builders, `briefing_defaults.py`, `sql_dialect.py`/`_adapt_sql`): chạy thêm **lane Postgres** vì suite mặc định chỉ SQLite nên giấu lỗi Postgres-only (vd `round(double precision, integer)`):
  ```bash
  docker compose up -d postgres
  DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai pytest tests/backend -m postgres -q
  ```
  Lane tự skip nếu không có Docker. Chi tiết: `docs/TESTING.md`.

---

## 3. Hỏi trước — gate bắt buộc

Trước khi bắt đầu code, **phải hỏi** nếu task liên quan đến:

| Vùng nguy hiểm | Lý do phải hỏi |
|---|---|
| `ptsc_demo.db` | Demo DB frozen — reseed phá script |
| `backend/cache.py` → `CACHE_KEY_VERSION` | Stale cache ẩn bug |
| `backend/semantic.py` → `ALLOWED_TABLES`, `SCHEMA_DDL` | SQL validator sẽ trip |
| Bất kỳ file nào trong `backend/prompts/` | Thay đổi prompt ảnh hưởng toàn bộ output |
| `templates/*/schema.sql` hoặc `metrics.yml` | Cascade sang mock_data + semantic + migrations |
| `infra/postgres/init/*.sql` (prod) + `backend/sqlite_migrations.py` (local) | Thứ tự migration có dependencies; per-tenant `orgs.industry` model — không UNION ALL across templates |
| Planner SQL paths cho template non-heavy (`metric_registry`, `metadata_registry`/QUERY_COMPILER, `planner_sql.py`, `prompts/sql.py`) | Hardcode heavy_industry — sửa sai làm vỡ template khác (xem MEMORY.md §3) |
| Thêm dependency mới (pip/npm) | Phải review ảnh hưởng bundle/prod |
| Xóa file hoặc rename module | Import chain có thể bị vỡ |

Nếu task liên quan đến bất kỳ mục nào trên mà chưa có explicit instruction → **dừng lại và hỏi**.

---

## 4. Playbook theo từng role

### PM (Product Manager)
**Làm gì:** Scope requirements, viết task brief, review roadmap, định nghĩa acceptance criteria.
**File được đọc:** Tất cả docs, issues, roadmap.
**File được viết:** `docs/`, `GTM strategy/` — không viết code.
**Không được:** Tự ý quyết định thay đổi scope kỹ thuật, đề xuất refactor lớn mà không có sign-off từ owner.
**Done khi:** Requirement document có đủ: mục tiêu, scope, out-of-scope, acceptance criteria, definition of done.

---

### BA (Business Analyst)
**Làm gì:** Phân tích yêu cầu, viết user stories, đọc schema/metrics để hiểu data model, draft spec cho feature mới.
**File được đọc:** `templates/*/schema.sql`, `templates/*/metrics.yml`, `docs/DATABASE.md`, `docs/API.md`.
**File được viết:** `docs/` — không viết code.
**Không được:** Tự ý thay đổi schema hoặc metrics.
**Done khi:** User story có format: "As [persona], I want [action] so that [outcome]" + data requirements rõ ràng.

---

### BE (Backend Engineer)
**Scope:** `ptsc-chat-data/backend/`, `ptsc-chat-data/tests/backend/`, `ptsc-chat-data/scripts/`, `ptsc-chat-data/templates/`.
**Tránh:** `ptsc-chat-data/frontend/`; không tạo lại root `/src` hoặc root `/package.json` (legacy scaffold đã bị xoá).

**Các điểm nguy hiểm BE phải nhớ:**
- Sau khi thay đổi planner/SQL logic/prompt → **bump `CACHE_KEY_VERSION`** trong `backend/cache.py`
- Thêm bảng/cột vào `templates/*/schema.sql` → **cập nhật `SCHEMA_DDL` trong `semantic.py`** → chạy `python scripts/check_schema_sync.py`
- Không join trực tiếp `fact_contract_billing` với `dim_contract` khi dùng `SUM(contract_value)` — xem pattern trong `planner.py`
- Personas chỉ ảnh hưởng narrative tone, không ảnh hưởng SQL/numbers
- Migrations phải tương thích với `orgs.industry` per-tenant model — không UNION ALL across templates
- SQL chạy trên prod là **Postgres**, nhưng test mặc định là SQLite → viết `ROUND(expr, n)` thường (không tự thêm `::numeric`; `_adapt_sql` cast giúp), và chạy lane Postgres khi đụng SQL builder/briefing/dialect

**Done khi:** `pytest tests/backend -q` pass + `verify_demo_9q_local.py` 9/9 PASS + `check_schema_sync.py` không báo drift. **Nếu đụng SQL prod:** thêm `pytest tests/backend -m postgres` (lane Postgres).

---

### FE (Frontend Engineer)
**Scope:** `ptsc-chat-data/frontend/` (src, components, pages, styles, tests).
**Tránh tuyệt đối:** root `/src/`, root `/package.json`, root `/vite.config.ts` — legacy AI Studio scaffold đã bị xoá; frontend thật nằm trong `ptsc-chat-data/frontend/`.

**Quy tắc FE:**
- API contract nằm trong `docs/API.md` — không tự ý thay đổi endpoint shape
- State management hiện tại dùng React local state + API calls — không introduce thư viện state mới (Redux, Zustand, etc.) mà không hỏi
- Tailwind — giữ đúng class pattern đang dùng, không introduce custom CSS mới trừ khi cần thiết
- Recharts đã là charting lib — không thêm Chart.js hay D3

**Done khi:** `npm run test:run` pass + `npm run build` không lỗi TypeScript + đã test thủ công golden path trên browser.

---

### Designer
**Làm gì:** UI spec, component mockup, UX flow, CSS/Tailwind class suggestions trong frontend components.
**File được viết:** Frontend component files cho phần style — không thay đổi logic, state, hoặc API calls.
**Không được:** Thay đổi component props/types, xóa/rename component, thêm dependency.
**Done khi:** Visual change đúng spec + không break layout hiện có + FE/owner confirm.

---

### QA (Quality Assurance)
**Scope:** `ptsc-chat-data/tests/`, `ptsc-chat-data/scripts/verify_*.py`, `ptsc-chat-data/scripts/run_demo_*.py`.
**Được đọc:** Mọi file để viết test. **Chỉ viết** vào test files.
**Không được:** Sửa source code để pass test — báo cho BE/FE fix.

**Baseline cần duy trì:**
- Backend: 670 pass, 23 skip — không được để số pass giảm
- Frontend: 60 pass — không được để số pass giảm
- Demo script: 9/9 PASS — đây là regression gate cứng

**Done khi:** Test mới cover đúng requirement + không giảm baseline pass count + tất cả baseline tests vẫn xanh.

---

### DevOps
**Scope:** `ptsc-chat-data/start.sh`, `.env.example`, `Dockerfile*`, `.github/workflows/`, `requirements.txt`, `requirements-dev.txt`.
**Không được:** Thay đổi business logic, thay đổi API endpoints, thay đổi DB schema.

**Quy tắc DevOps:**
- Không thêm secret thật vào bất kỳ file nào — chỉ placeholder trong `.env.example`
- Không thay đổi port defaults (8000 backend, 5173 frontend) — hardcoded trong nhiều chỗ
- Không đặt `PRODUCTION_MODE=true` trong local configs

**Done khi:** `bash start.sh` khởi động thành công + health check `GET /api/health` trả 200.

---

## 5. Quy tắc git — không được bỏ qua

- **Không amend commit đã push** — tạo commit mới
- **Không `--no-verify`** trừ khi owner explicit yêu cầu
- **Không force-push** trừ khi owner explicit yêu cầu
- **Không commit trực tiếp lên `main`** — luôn dùng branch + PR
- Commit message format: `type(scope): description` — ví dụ `fix(be): handle null contract_value in billing join`

---

## 5b. Dev commit discipline — sprint sign-off protocol

> Thêm vào 2026-05-19 sau incident "A-F sprint reported done với 0 commit landed". Toàn bộ work nằm uncommitted trong worktree, không có rollback path, có rủi ro mất do iCloud sync conflict. CTO phải stage + commit lại sau review.

Áp dụng cho **mọi sprint hoặc batch task** (>1 commit's worth of code).

### 5b.0 Branch isolation — KHÔNG push thẳng lên nhánh prod (`v7-fast-track`)

> Thêm vào 2026-05-28. `v7-fast-track` **auto-deploy thẳng lên prod** (Railway `orca-ai`). Một sprint pre-pilot push thẳng lên đây đã đẩy 1 test-pollution bug (108 false failures) + 1 metric guard cosmetic thẳng vào nhánh prod trước khi CTO kịp review.

- **Dev KHÔNG push lên `v7-fast-track`.** Mọi sprint/batch work push lên **nhánh riêng**: `sprint/<tên>-<ngày>` hoặc `feature/<scope>` (vd `sprint/pre-pilot-2026-05-28`), nhánh đó base off `v7-fast-track` HEAD.
- **CTO nghiệm thu trên nhánh đó** (chạy lại full gates incl. Postgres lane), fix gap nếu nhỏ, **rồi CTO mới quyết định merge** vào `v7-fast-track`.
- Chỉ **CTO** (hoặc owner) merge vào `v7-fast-track`. Dev mở PR hoặc báo SHA nhánh để CTO review.
- Hệ quả: nếu sprint có regression, nó **không chạm prod** cho tới khi CTO clear. Đây là điều kiện bắt buộc, không phải tùy chọn.
- **Mọi brief CTO viết cho dev PHẢI nêu rõ nhánh đích** (không phải `v7-fast-track`) ở phần đầu.

### 5b.1 Commit thường xuyên, không gộp cuối sprint

- **Mỗi task subgroup logically xong = 1 commit.** Không gộp 6 task vào "commit cuối sprint".
- Nếu task có 4 cluster (e.g. backend + frontend + tests + docs) → tối thiểu 4 commit, không phải 1.
- Lý do: rollback granularity, code review per concern, audit trail rõ.

### 5b.2 Không leave work uncommitted qua đêm

- Repo này nằm trong **iCloud Drive** (`~/Library/Mobile Documents/com~apple~CloudDocs/`). iCloud sync có thể tạo duplicate files (`X 2.tsx`) hoặc conflict mid-edit.
- Uncommitted work = no recovery khi iCloud conflict ăn file.
- Trước khi nghỉ / pause session: **commit hoặc stash, không leave dirty worktree.**
- Đã có precedent: pytest tmpdir flake bị fix bằng cách move ra khỏi iCloud (commit `52f455a`).

### 5b.3 Sprint report PHẢI kèm commit SHA

Không nhận sprint report dạng:
```
"Đã xong A-F. Backend 852 pass, frontend 72 pass, build clean."
```

PHẢI có format:
```
Task A — Workspace readiness: commit <SHA1>
Task B — RBAC lockdown: commit <SHA2>
...
Verified: pytest tests/backend -q → <N> pass / <M> skip
         frontend npm run test:run → <N> pass
         demo 9q → 9/9
         schema sync → clean
```

CTO sẽ verify từng commit SHA exist trong git log + chạy lại gates. **Không có SHA = report bị reject, work chưa được counted as done.**

### 5b.4 Verify gates FULL trước khi báo (không partial)

Dev hay chạy `pytest tests/backend/test_member_invites.py` (targeted) thấy pass rồi báo "done". CTO chạy `pytest tests/backend -q` (full) thấy fail vì test pollution / order-dependent.

**Trước mỗi sprint sign-off, BẮT BUỘC chạy FULL gate, không partial:**
```bash
cd ptsc-chat-data
.venv/bin/pytest tests/backend -q              # FULL, không filter
cd frontend && npm run test:run                # FULL
.venv/bin/python scripts/verify_demo_9q_local.py
.venv/bin/python scripts/check_schema_sync.py
```

Nếu task chạm `tests/load/` → chạy thêm `.venv/bin/pytest tests/load -m load -q`.

### 5b.5 Báo cáo phải honest về test count

Nếu dev báo "852 pass" nhưng full suite chạy thực tế trả "849 pass / 3 fail" → đây là **trust break**.

Trước khi báo:
- Run full suite 1 lần
- Copy số chính xác từ output (không estimate, không cache cũ)
- Nếu có flake → flag explicit ("852 pass + 1 flake in test_X, re-run pass") thay vì giấu

### 5b.6 Don't commit noise

Không commit các file sau (đã được gitignore hoặc cần ignore):
- `pytest_output.txt`, `test_output.txt` (debug logs)
- `pytest-tmp/`, `.pytest_cache/`
- `tenant_overrides/` (runtime artifacts)
- `docs/demo-results/*_YYYYMMDD.json` (eval result snapshots — chỉ commit khi explicit yêu cầu)
- iCloud duplicates: `X 2.tsx`, `X 3.tsx`, etc.

Nếu không chắc file gì → `git status` + hỏi owner.

### 5b.7 Sprint workflow chuẩn (cheatsheet)

```bash
# 1. Bắt đầu task — TẠO NHÁNH SPRINT, không làm trực tiếp trên v7 (auto-deploy prod)
git checkout v7-fast-track && git pull
git checkout -b sprint/<tên>-<ngày>     # vd sprint/pre-pilot-2026-05-28
# Read CLAUDE.md + AGENTS.md + relevant ADRs

# 2. Implement Task A
# ... code ...

# 3. Verify gate FULL
cd ptsc-chat-data && .venv/bin/pytest tests/backend -q

# 4. Commit Task A NGAY khi xong + verify pass
git add <files in scope>
git commit -m "feat(scope): Task A — <description>"

# 5. Implement Task B
# ... code ...

# 6. Verify gate FULL again (catch regression sớm)
# 7. Commit Task B

# Repeat for C, D, E, F

# 8. Final sprint report:
git log --oneline -<N>  # paste vào report
.venv/bin/pytest tests/backend -q  # paste output
# etc.
```

### 5b.8 Nếu phát hiện latent bug khi review

Khi CTO review tìm thấy bug latent (pre-existing, không phải dev gây ra):
- Dev/CTO fix inline trong sprint review nếu nhỏ (<1 ngày), commit riêng với prefix `fix(infra):` hoặc `fix(<area>):`
- Nếu lớn → flag follow-up task, KHÔNG silent-fix

Commit message phải explicit: "Latent bug surfaced by <test/sprint>, fix is CTO-discovered while reviewing".

---

## 6. Branding

Sản phẩm tên là **ORCA**. Tên **PTSC** là legacy demo customer — chỉ xuất hiện trong tên thư mục `ptsc-chat-data/` (không đổi vì deploy paths). Không dùng PTSC trong content mới (docs, UI strings, commit messages, comments).

---

## 7. Khi bị stuck

Thứ tự ưu tiên khi gặp vấn đề:

1. Đọc `docs/troubleshooting/common-errors.md`
2. Đọc ADR liên quan trong `docs/adr/` (12 ADRs, đọc trước khi propose thay đổi kiến trúc)
3. Chạy `python scripts/check_schema_sync.py` nếu nghi schema drift
4. **Hỏi owner** — đừng tự ý workaround

Không bao giờ xóa `ptsc_demo.db` hay `.cache/` để "fix" mà không hỏi — đây là dữ liệu demo production.
