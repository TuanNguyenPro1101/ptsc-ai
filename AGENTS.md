# AGENTS.md — Hướng dẫn cho AI Coding Agents

> Dành cho: Cursor, Copilot, Codex, Gemini, và các AI coding agent khác làm việc trong repo này.
> Claude Code có CLAUDE.md riêng với nhiều context hơn — đọc cả hai nếu dùng Claude.

---

## 0. Đọc trước khi làm bất cứ thứ gì

Thứ tự bắt buộc:

1. `README.md` — tổng quan stack, quick start, endpoints
2. `AGENTS.md` (file này) — nguyên tắc + scope từng role
3. `CLAUDE.md` — critical rules, cascade points, current state

Nếu chưa đọc cả ba, **dừng lại**. Không bắt đầu bất kỳ task nào.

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
  pytest tests/backend -q                 # 670 pass baseline
  cd frontend && npm run test:run         # 60 pass baseline
  python scripts/verify_demo_9q_local.py  # 9/9 PASS
  ```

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
| `backend/migrations/` | Thứ tự migration có dependencies |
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
**Tránh:** `ptsc-chat-data/frontend/`, root `/src/`, root `/package.json`.

**Các điểm nguy hiểm BE phải nhớ:**
- Sau khi thay đổi planner/SQL logic/prompt → **bump `CACHE_KEY_VERSION`** trong `backend/cache.py`
- Thêm bảng/cột vào `templates/*/schema.sql` → **cập nhật `SCHEMA_DDL` trong `semantic.py`** → chạy `python scripts/check_schema_sync.py`
- Không join trực tiếp `fact_contract_billing` với `dim_contract` khi dùng `SUM(contract_value)` — xem pattern trong `planner.py`
- Personas chỉ ảnh hưởng narrative tone, không ảnh hưởng SQL/numbers
- Migrations phải tương thích với `orgs.industry` per-tenant model — không UNION ALL across templates

**Done khi:** `pytest tests/backend -q` pass + `verify_demo_9q_local.py` 9/9 PASS + `check_schema_sync.py` không báo drift.

---

### FE (Frontend Engineer)
**Scope:** `ptsc-chat-data/frontend/` (src, components, pages, styles, tests).
**Tránh tuyệt đối:** Root `/src/`, root `/package.json`, root `/vite.config.ts` — đây là scaffold AI Studio không liên quan.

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
