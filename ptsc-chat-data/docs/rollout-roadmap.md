# ORCA Rollout Roadmap — 3 phases (legacy PTSC pilot reference)

Ngay cap nhat: 2026-05-09
Pham vi: repo `ptsc-ai`, source of truth la `ptsc-chat-data/`.
Owner: Brian Nguyen (PM). Hai team thuc thi: **Business** va **Tech**.

> **Doc Note (2026-05-17):** roadmap nay duoc soan khi ORCA con o trang thai PoC voi khach hang demo dau tien (PTSC). Cac muc tham chieu den "PTSC" ben duoi mo ta cu the pilot deployment cho stakeholder do — giu nguyen vi gia tri lich su ve quyet dinh + outcome thuc te. Tu Phase 2 enrichment (2026-05-16) ORCA da pivot sang multi-tenant chat-to-data analytics platform (3 industry templates + VAS overlay + personas runtime); xem [docs/template-enrichment/README.md](template-enrichment/README.md) cho phase tiep theo.
>
> Ghi chu doc: moi nhiem vu trong roadmap deu duoc gan team-in-charge va huong dan ngan gon "lam gi/lam nhu the nao". Khi mot nhiem vu can ca hai team thi gan `[Business + Tech]` va tach ro phan moi ben.

---

## 0. Tom tat dieu hanh (cho PM)

**Trang thai 2026-05-09:** **Tech stack Phase 2 da xong toan bo (T2.1 - T2.15 + Hardening)**. Demo V4 9-cau van 9/9 PASS tren SQLite path; backend 421/421 pytest pass + 36/36 frontend test; CI gate matrix (sqlite + postgres-stub) da wired. **Chan tien do duy nhat la 8 quyet dinh nghiep vu**: khi #1, #2, #5 dong, Tech co the flip Phase 2 trong vong **2-3 ngay** (seed pilot_user_policy + import Excel that + run reconciliation + flip RAG embedding sang OpenAI sau khi Compliance ky #5).

Lo trinh chia thanh 3 phase:

1. **Phase 1 - Now (truoc demo, 1-2 tuan):** dong goi demo on dinh, vai sua loi ky thuat nhanh, va chot 8 quyet dinh nghiep vu de mo khoa Phase 2. **Da xong Tech-side**, dang cho Business cap quyet dinh.
2. **Phase 2 - Limited pilot F&A (4-8 tuan sau khi 8 quyet dinh duoc chot):** pilot 10-20 nguoi dung Tai chinh ke toan tren du lieu that gioi han, thiet lap feedback loop tu ngay 1. **Tech stack da san sang:** Postgres+pgvector connection pool, audit_log + retention 90 ngay, RBAC row-level, multi-tier model routing, semantic cache + few-shot, decision layer (auto/explain/clarify), RAG voi intent routing + Vietnamese corpus + RagAnswerCard, FNA validator + reconciliation, cost tracking dashboard.
3. **Phase 3 - Full PTSC deployment (3-6 thang sau pilot dat tieu chi):** mo rong sang PMO/Procurement/Asset/Manpower, sau do enterprise rollout co SSO, RBAC, row-level security, governance, CI/CD, hybrid SQL+RAG fusion (capability moat).

**Cac nut cham co the chan tien do** (theo thu tu uu tien): chot he thong nguon F&A, chot policy LLM-tren-prod-data, chot owner KPI F&A. Khong co 3 cai nay thi pilot khong the bat dau du tech da san sang.

**Khuyen nghi quan trong nhat tu CTO assessment:** trien khai **feedback thumbs-up/thumbs-down tu ngay dau Phase 2** - **da co (T2.10 done)**. Cong them cost dashboard tracking real-time (T2.12 + D2 done) de PM theo doi budget LLM hang ngay. Sau 4 tuan se co 200-300 cap (cau hoi, SQL, rating) - day chinh la training data bien san pham tu "demo tot" thanh "he thong nguoi dung tin de ra quyet dinh", va `scripts/recalibrate_decision_layer.py` (F2) tu dong de xuat threshold moi tu data nay.

### Vi tri canh tranh va two-track adoption strategy

PTSC AI **khong canh tranh truc tiep** voi Microsoft Copilot/M365. Hai san pham giai quyet hai bai toan khac nhau:

- **PTSC AI:** chat-to-data tren **DWH noi bo + KPI nghiep vu PTSC** + (Phase 3) hop dong/tai lieu nghiep vu. Cai Microsoft khong lam duoc voi schema/KPI rieng cua PTSC.
- **Microsoft Copilot:** soan email, tom tat meeting Teams, search SharePoint. Cai PTSC AI khong lam.

**Khuyen nghi PM:** neu PTSC da co M365 license, **deploy Copilot song song** trong khi PTSC AI pilot - quick win cho lanh dao thay AI chay nhanh, giam suc ep "tai sao chua xong". Hai track khong xung dot ngan sach vi Copilot la per-seat license san co. Ghi vao change-management plan o §4.1 (B3.6) khi sang Phase 3.

**Capability moat Phase 3:** **hybrid SQL+RAG response fusion** - vi du cau hoi "Hop dong PVN nam ngoai co dieu khoan bao lanh thuc hien khong, va du an do hien tai loi nhuan bao nhieu?" tra ve mot response ket hop SQL (loi nhuan) + RAG (dieu khoan trong PDF hop dong). Khong he thong nao tren thi truong lam duoc tren custom DWH cua PTSC. Day la ly do dau tu Phase 3.

---

## 1. Hien trang ky thuat (snapshot 2026-05-09)

### Da co (Phase 2 stack — toan bo)

**Backend & frontend foundation**
- Backend FastAPI: `/api/query`, `/api/query/stream`, `/api/logs`, `/api/ops/summary`, `/api/feedback`, `/api/rag/search`, `/api/evals/run`, `/api/health`.
- Frontend React/Vite: chat panel, result panel, table/chart/insight, logs+cost panel, retry, export, **RagAnswerCard** voi citation.
- Pipeline: planner/router, deterministic SQL templates, fallback LLM SQL, guardrails (chi SELECT/WITH, allowlist tables, validate cols, timeout, row limit), correction retry, cache.

**Data & infra**
- DataConnector abstraction (SQLite + DuckDB + Postgres). **Postgres connection pool** (`postgres_pool.ConnectionPool`, sized 2-20) shared cho data_connector + learning_store + document_store.
- Postgres+pgvector docker-compose stack ([infra/postgres/init/](../infra/postgres/init/)): `001_learning_store.sql`, `002_fna_schema.sql`, `003_audit_extensions.sql`, `004_rag_embedding_dim.sql`.
- F&A Excel/CSV importer + data contract ([backend/fna_data_contract.py](../backend/fna_data_contract.py), [backend/fna_excel_importer.py](../backend/fna_excel_importer.py)) + seed mock Postgres ([scripts/seed_postgres_fna.py](../scripts/seed_postgres_fna.py)).

**Auth, RBAC, audit**
- Header-based auth (`X-PTSC-User` / `X-PTSC-Role`); 3 role: Finance Viewer, Finance Analyst, Admin.
- RBAC row-level: query rewriter inject `WHERE business_unit_id IN (...)` / customer_id / project_id qua `pilot_user_policy`. Test phong leakage [tests/backend/test_rbac_scope_enforcement.py](../tests/backend/test_rbac_scope_enforcement.py).
- audit_log mo rong: `decision_mode`, `llm_tier`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `cache_layer` + retention 90 ngay (background task `_audit_retention_loop`).

**Conversation memory**
- Root/current scope, follow-up, ambiguity clarification, Redis-backed store (optional, CTO-compliant: chi serialize scope IDs khong serialize raw rows).
- **B3:** RAG breadcrumb `last_rag_doc_ids` cho follow-up "trong hop dong do, dieu 5 noi gi".

**LLM & SQL accuracy**
- Multi-tier model routing: `INTENT_MODEL` / `SQL_MODEL` / `REASONING_MODEL` qua env feature flags.
- Semantic SQL cache (vector similarity) + few-shot retrieval (vector store) — local hash fallback + pgvector path.
- Schema-constrained SQL validator (`SchemaParser`) chan ~80% hallucination truoc execute.
- Structured outputs (function calling) cho planner JSON.
- **MetricRegistry** single source of truth ([backend/metric_registry.py](../backend/metric_registry.py)).

**Decision Layer (L5)**
- Confidence-based routing: `>=0.8` AUTO / `0.5-0.8` AUTO_WITH_EXPLAIN / `<0.5` CLARIFICATION; thresholds duoc config-driven (`DECISION_AUTO_CONFIDENCE` / `DECISION_CLARIFY_CONFIDENCE`).
- Frontend Clarification UI + ExplainBadge.
- **F2** scaffold: [scripts/recalibrate_decision_layer.py](../scripts/recalibrate_decision_layer.py) chay weekly, join `audit_log × feedback`, de xuat threshold moi.

**RAG (T2.15 - Phase 2 full)**
- Intent classifier `document_lookup` voi keyword tieng Viet + override pattern cho strong analytics signals.
- Planner branch ngat sang `document_store.search_documents()` voi `response_type="rag"`.
- Embedding hot-swap: `local-hash-v1` (test/dev) / `text-embedding-3-small` (Phase 2 production, cho gating #5) / `multilingual-e5-base` (offline fallback).
- Frontend `RagAnswerCard` render citation [1][2] voi score badge + source path.
- Vietnamese mock corpus 11 docs ([docs/sample-rag/](sample-rag/)).

**Observability + cost**
- Feedback thumbs-up/down + auto-promote positive examples vao few-shot store (idempotent qua UNIQUE constraint).
- LogsSummary + LogsView dashboard: latency p50/p95, cache hit ratio, LLM query ratio, top failure patterns, **cost tile (today / 7d / per-query / per-tier)**, decision_mode counts, cache_layer counts.
- D3: `_find_query_log_entry` thay JSONL O(n) scan bang indexed query tren audit_log.

**Test & CI**
- Backend pytest: **421 passed / 0 failed / 18 skipped** (16 demo + 2 Postgres-gated), frontend vitest **36 passed / 9 files**.
- Demo V4 9-question script: 9/9 PASS ([demo-results/demo-9q-local-verify.json](demo-results/demo-9q-local-verify.json)).
- CI gate ([github workflow](../../.github/workflows/ptsc-chat-data-ci.yml)): backend pytest + frontend vitest + frontend build + Demo V4 9Q matrix (sqlite green, postgres stub).

### Khoang trong (closed - check off)

| Nhom | Khoang trong cu | Trang thai 2026-05-09 |
|---|---|---|
| LLM strategy | Single-tier model, khong route theo do kho; chua dung tool_use/structured outputs; khong co semantic cache. | **CLOSED** — multi-tier routing + structured outputs + semantic cache (T2.6 / T1.3 / T2.7). |
| Text-to-SQL | Khong co few-shot retrieval tu lich su query thanh cong; khong co schema-constrained validator. | **CLOSED** — T2.8 + T2.9 done; idempotent promotion (A4). |
| Memory | State machine implicit, khong co lineage. | Phase 3 (T3.8) — explicit conversation state machine van la item Phase 3. RAG threading (B3) da co cho Phase 2 RAG flow. |
| Data layer | SQLite local file, khong scale, khong co connector abstraction. | **CLOSED** — DataConnector + Postgres pool (T2.1 / A1). DuckDB optional staging. |
| Semantic layer | KPI hardcode rai rac, khong co single MetricRegistry. | **CLOSED** — T2.14 done. dbt YAML van la Phase 3 (T3.2). |
| Decision UX | Confidence thap thi execute thang, khong hoi lai. | **CLOSED** — T2.13 + F1 + F2 (recalibration script). |
| Document Q&A | Khong co RAG. | **CLOSED Phase 2** — T2.15 promoted full. Hybrid SQL+RAG fusion + chunk-RBAC + OCR van Phase 3 (T3.21 / T3.20). |
| Observability | Khong co user feedback signal, khong co auto few-shot extraction, khong co cost tracking. | **CLOSED** — T2.10 + T2.11 + T2.12 + D1 + D2. |
| Security | Khong co auth, RBAC, row-level security. | **CLOSED Phase 2** — T2.4 + T2.5 + A3 (test) + A5 (retention). SSO/OIDC van Phase 3 (T3.6). |
| Data quality | Khong co validator beyond schema, khong co reconciliation. | **CLOSED** — C1 (FK + range + null rate) + C3 (reconciliation script). |

---

## 2. Phase 1 - Truoc demo (NOW)

**Thoi gian:** 1-2 tuan tu 2026-05-04.
**Muc tieu:** demo dieu hanh on dinh tren dataset frozen, dong thoi mo khoa 8 quyet dinh nghiep vu de Phase 2 co the bat dau ngay khi demo xong.

**Ngay buoc ra khoi Phase 1:** demo chay 2 lan lien tiep khong loi tren script 9 cau (V4) + 8 quyet dinh nghiep vu da co cau tra loi tu PTSC.

### 2.1 Cong viec Business team

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| B1.1 | Chot kich ban demo va persona nguoi xem | Lam viec voi ban dieu hanh PTSC: xac dinh ai trong phong, ho quan tam metric gi, demo bao nhieu phut. Output: 1 trang demo brief gom audience, key message, 9 cau hoi V4 + ly do moi cau. |
| B1.2 | Lay cau tra loi cho **8 quyet dinh nghiep vu** (xem §5) | Gap tung stakeholder (CFO/IT/Data owner). 3 quyet dinh uu tien: (1) he thong nguon F&A, (2) policy LLM tren prod data, (3) owner KPI F&A. Ghi vao file `docs/rollout-roadmap.md` §5 voi ten nguoi va ngay chot. |
| B1.3 | Chuan bi 1 trang Q&A du phong cho lanh dao | Liet ke 10-15 cau hoi co the bi hoi (gia ca, tien do, ban quyen du lieu, AI sai thi sao, bao mat). Moi cau co cau tra loi 1-2 dong. |
| B1.4 | Validate tieng Viet UI voi 1 nguoi PTSC | Cho 1 user F&A noi bo PTSC mo browser, doc qua het cac man hinh, ghi nhan tu nao chua chuan, chua quen tai. Tech sua theo. |
| B1.5 | Chuan bi noi dung kich ban backup | Neu OpenAI cham/down: 3 anh chup man hinh ket qua moi cau hoi de present static. Neu mat mang: video record demo 5 phut. |

### 2.2 Cong viec Tech team

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| T1.1 | Freeze dataset demo va cache | Khong reseed `ptsc_demo.db`. Bump `CACHE_KEY_VERSION` neu can. Run `python scripts/verify_demo_9q_local.py`, luu output vao `docs/demo-results/`. |
| T1.2 | Sua loi `pytest` temp directory tren Windows/CI | 35 setup error hien co la do moi truong, khong phai logic. Tao `pytest.ini` set `tmp_path_retention_policy=failed` va `tmp_path_retention_count=1`, hoac override `basetemp` vao `%TEMP%\ptsc-pytest`. Backend suite phai pass sach trong CI. |
| [X] T1.3 | Quick win 1 - structured outputs cho LLM JSON | Thay tat ca path parse JSON tu free-form text bang function calling (OpenAI). Xoa `_extract_json_payload` va correction retry tuong ung. Anh huong: `backend/planner.py`, `backend/llm.py`. Tiet kiem 1 retry/query trung binh. |
| [X] T1.4 | Quick win 2 - early return trong `build_query_plan` | Neu `heuristic_plan` tra confidence > 0.9 thi return ngay khong goi LLM. Anh huong: `backend/planner.py`. Tiet kiem 1 LLM call/query cho ~80% cau hoi deterministic. |
| [X] T1.5 | Quick win 3 - dedup `semantic.py` + sua `field_labels` | Loai bo ban sao trong `KPI_DEFINITIONS` va `FIELD_METADATA`. Sua label tieng Viet bi sai/trung. Re-run backend tests. |
| [X] T1.6 | Quick win 4 - them `tai sao` vao HARD_PATTERN | Trong planner work-mode classifier, neu cau hoi co tu khoa "tai sao", "vi sao", "ly do", route sang HARD_PATTERN/reasoning model. Cau hoi V4 #2 yeu cau giai thich nguyen nhan can dung route nay. |
| T1.7 | Auth toi thieu cho demo URL | Them API key header check trong middleware FastAPI (`X-PTSC-Key`). Frontend doc tu `VITE_PTSC_KEY`. Du de chong cao bi roi link trong luc demo. Khong tinh la Phase 2 auth. |
| T1.8 | Smoke run truoc demo | 1 ngay truoc demo: chay full pytest + frontend test + `verify_demo_9q_local.py` + `production_smoke.py`. Luu log. Neu co bat ky failure nao, dung roll. |
| T1.9 | UI polish: loading state + Vietnamese copy | Theo feedback tu B1.4. Loading bubble co text "dang phan tich..." thay vi spinner trang; export PDF co header PTSC. |

### 2.3 Tieu chi hoan thanh Phase 1

- Demo 9-question chay 2 lan lien tiep khong loi.
- Backend pytest pass sach trong CI (khong con 35 setup error).
- 8 quyet dinh nghiep vu da co cau tra loi va owner duoc ghi vao §5.
- Demo brief 1 trang da duoc duyet boi PM va 1 stakeholder PTSC.

---

## 3. Phase 2 - Limited pilot F&A

**Thoi gian:** 4-8 tuan, **chi bat dau khi 8 quyet dinh nghiep vu da chot xong**.
**Muc tieu:** 10-20 user F&A su dung tren du lieu that gioi han, ket qua duoc Tai chinh ky chap nhan, va co data feedback de cai tien tu dong.

**Trang thai Tech (2026-05-09):** **stack 100% xong, da test, da co CI gate**. Phase 2 chi cho Business action (xem §5 + §7).

**Ngay buoc ra khoi Phase 2:** >= 80% cau hoi trong scope F&A duoc tra loi dung/duoc chap nhan, khong leak du lieu ngoai phan quyen, va co reconciliation report sai lech trong nguong da ky.

### 3.1 Quyet dinh nghiep vu phai chot truoc khi khoi dong (xem §5)

Khong dong y bat dau Phase 2 cho den khi #1, #2, #5 da chot. #3, #4, #6, #7, #8 nen co truoc tuan thu 2 cua phase.

### 3.2 Pham vi nghiep vu pilot

- Revenue/cost/profit/margin theo project/customer/business unit.
- Billing progress, billing gap, AR aging neu co du lieu.
- Drill-down customer -> contract -> project (3 cap).
- Export/print bao cao ket qua truy van.

**Khong nam trong Phase 2:** forecast tu do, action recommendation co tinh quyet dinh, du lieu luong/nhan su.

### 3.3 Cong viec Business team

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| B2.1 | Chi dinh F&A Business Owner cho pilot | 1 nguoi tu phong Tai chinh: ky cong thuc KPI, nghiem thu cau tra loi, la nguoi ket noi voi nguoi dung pilot. Output: ten + ngay nhan vai tro vao §5. |
| B2.2 | Xay dictionary KPI co chu ky | Voi F&A Business Owner: lap bang Excel cho 10-15 KPI uu tien (ten, dinh nghia, cong thuc, grain, source table, owner, nguong sai lech chap nhan). Tech dung lam input cho semantic layer. |
| B2.3 | Chuan bi golden question suite F&A | Cung F&A: viet 50 cau hoi pilot dien hinh + cau tra loi mong doi + bang/so tham chieu. Phan loai 3 muc: must-pass (>=90%), nice-to-have, edge-case. |
| B2.4 | Reconciliation voi bao cao chuan | Lap mapping: moi KPI trong dictionary -> bao cao tai chinh dang co. Moi tuan trong pilot, F&A so so chat trong san pham vs bao cao chuan, ghi sai lech. |
| B2.5 | Tuyen 10-20 user pilot va onboarding | Mix giua Finance Viewer (xem) va Finance Analyst (drill-down). Buoi onboarding 30 phut, gui demo brief Phase 1 + huong dan dung feedback button. |
| B2.6 | Quy trinh xu ly feedback thumbs-down | Voi Tech: dinh ngay thu 6 hang tuan review batch feedback negative, phan loai (sai SQL / sai dinh nghia KPI / data sai / cau hoi ngoai scope). Output: backlog cho Tech tuan sau. |
| B2.7 | Pilot success review buoi cuoi | Chuan bi bao cao 1 trang: % pass rate, top 5 use case lap lai, top 5 failure pattern, recommendation Phase 3 yes/no. |

### 3.4 Cong viec Tech team

#### Plumbing & data (tuan 1-3)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.1 | Doi SQLite -> DuckDB | Thay `aiosqlite.connect(db_path)` bang `duckdb.connect(db_path)`. Cung SQL dialect cho query analytical, doc Parquet truc tiep neu can. Chay lai full test va eval. **Effort: 3h - ROI cao nhat trong nhom plumbing.** |
| [X] T2.2 | Dinh nghia data contract va dung F&A Excel import toi thieu | Pilot gan nhat **khong connect truc tiep F&A mart**. Business/Data owner cung cap workbook Excel/CSV theo contract trong `docs/fna-data-contract.md`; Tech import vao **Postgres runtime schema** (SQLite chi con la local fallback), validate schema/row count, backup DB cu. Seed mock Postgres bang `scripts/seed_postgres_fna.py`; khi co mart that, switch `DATA_CONNECTOR=postgres` + `DATABASE_URL` neu schema logical khong doi. |
| [X] T2.3 | Redis session store | Bat `CONVERSATION_STORE=redis`. Chi serialize scope IDs + entity types + turn metadata, **khong serialize raw rows** (CTO assessment). Rows giu trong cache thoi gian gioi han rieng. |
| [X] T2.4 | Auth that + audit log | Login noi bo (username/password trong Postgres) hoac SSO so dang neu IT PTSC ho tro. Moi query log: user_id, session_id, timestamp, SQL, row_count, duration. Bang `audit_log` tach rieng, retention >= 90 ngay. |
| [X] T2.5 | RBAC theo role + row-level scope | 3 role: Finance Viewer, Finance Analyst, Admin. Row-level: filter business_unit/customer/project theo role mapping (chot tai quyet dinh #3). Implement bang query rewriter inject `WHERE business_unit IN (...)` truoc khi execute. |

#### LLM & SQL accuracy (tuan 2-5)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.6 | Multi-tier model routing | 3 tier: `INTENT_MODEL` (Haiku/4o-mini cho classify), `SQL_MODEL` (Sonnet/4o cho gen SQL), `REASONING_MODEL` (Opus/o1 cho HARD_PATTERN). Lo gic route trong `_infer_work_mode`. Tat tier rieng theo feature flag de A/B. |
| [X] T2.7 | Embedding-based semantic SQL cache | Da co local embedding fallback + pgvector path trong Postgres learning store; `CACHE_KEY_VERSION` da bump. Bat bang `ENABLE_SEMANTIC_SQL_CACHE=true`, `LEARNING_STORE=postgres`, `LEARNING_DATABASE_URL=...`. |
| [X] T2.8 | Few-shot retrieval tu vector store | Da luu/retrieve `question_embedding`, SQL, tables_used; pgvector path dung Postgres, local fallback dung hash embedding + cosine. Khi query moi den retrieve top-K theo `FEWSHOT_TOP_K` va inject vao SQL prompt. |
| [X] T2.9 | Schema-constrained SQL validator | Xay `SchemaParser` doc DDL, extract tat ca `table.column` hop le. Validate output LLM truoc execute. Chan ~80% hallucination truoc khi cham DB. |

#### Observability & feedback loop (tuan 1-2, **uu tien cao nhat**)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.10 | **Feedback thumbs-up/down (frontend + backend)** | Frontend: them 2 nut sau moi response, gui `POST /api/feedback {query_id, rating, reason?}`. Backend: bang `feedback (query_id, question, sql, rating, reason, user_id, ts)`. **Day la khuyen nghi quan trong nhat tu CTO assessment - phai co tu ngay 1 cua pilot.** |
| [X] T2.11 | Auto-promote positive examples vao few-shot store | Feedback positive duoc promote vao few-shot store khi `ENABLE_FEWSHOT_RETRIEVAL=true`; background loop promote batch cu, Postgres path dung pgvector. |
| [X] T2.12 | Dashboard van hanh cho PM | Single page: cache hit rate, % cau hoi co LLM, p50/p95 latency, LLM cost/ngay, top failure pattern. Brian xem hang ngay trong pilot. |

#### Decision Layer & semantic foundation (tuan 3-5)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.13 | **L5 Decision & Interaction Layer** (confidence-based UX) | Sau khi resolve_metric tra ve confidence, route theo nguong: `>=0.8` AUTO execute; `0.5-0.8` AUTO_WITH_EXPLAIN (execute kem 1 dong "'tre' duoc hieu la billing_gap, neu y khac chon ben duoi"); `<0.5` CLARIFICATION (hoi lai voi 2-3 lua chon). Frontend hien clarification chip + "nhap tay". Anh huong: `backend/planner.py`, frontend `components/Clarification.tsx`. **Day la UX win lon nhat tu consultant - giam silent-failure va tang trust F&A.** |
| [X] T2.14 | Consolidate **MetricRegistry single source of truth** | Hien tai metric definitions nam o 3 cho: `KPI_DEFINITIONS` trong `semantic.py`, `MetricSpec` trong `planner.py`, va metric-pick logic an trong `_build_*_sql`. Gop thanh 1 module `backend/metric_registry.py` voi schema `(metric, source_table, expression, compatible_intents, grain, priority)`. Tat ca call site doc tu day. **Tien de bat buoc cho T2.13 va T3.2 (dbt YAML Phase 3).** |
| [X] T2.15 | **RAG cho tai lieu nghiep vu (Phase 2 full)** | Da promote tu retrieval-only thanh RAG-trong-chat: (a) intent classifier `document_lookup` voi keyword tieng Viet (hop dong/quy che/cong van/kiem toan/...), (b) planner branch ngat sang `document_store.search()` voi `response_type="rag"` thay vi SQL, (c) conversation threading qua `last_rag_doc_ids` cho follow-up "trong hop dong do, dieu 5 noi gi", (d) embedding switch hot-swap qua `RAG_EMBEDDING_MODEL` env (`local-hash-v1` / `text-embedding-3-small` / `multilingual-e5-base`) + migration `004_rag_embedding_dim.sql`, (e) corpus mau Vietnamese 11 docs (5 hop dong + 3 quy che + 2 cong van + 2 kiem toan + 1 thong tu BTC + 1 quy dinh tai san), (f) frontend `RagAnswerCard` citation. **Phu thuoc:** OpenAI embedding cho Phase 2 production phai cho gating decision #5 dong; e5-base scaffolded la fallback offline. **Carve-outs Phase 3:** T3.21 hybrid SQL+RAG fusion, OCR, T3.19 cross-encoder reranker, T3.20 chunk-level RBAC. Xem [docs/RAG.md](RAG.md). |

#### Hardening pass (2026-05-09 — closed sau audit 3 Explore agent)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] A1 | Postgres connection pool | `backend/postgres_pool.py` - registry `psycopg_pool.ConnectionPool` lazy-init, mot pool / URL. Settings: `POSTGRES_POOL_MIN=2`, `POSTGRES_POOL_MAX=20`, `POSTGRES_POOL_TIMEOUT_SECONDS=30`. Refactor data_connector + learning_store + document_store dung pool. Shutdown hook dong pool sach. |
| [X] A2 | `datetime.utcnow()` deprecation fix | Helper `utcnow()` / `utcnow_iso()` trong `backend/observability.py`; thay 10 instance `datetime.utcnow().isoformat() + "Z"` qua learning_store / main / fna_excel_importer. Format on-wire bao toan. |
| [X] A3 | RBAC leakage integration test | `tests/backend/test_rbac_scope_enforcement.py` (6 case): deny-all empty policy, BU/customer/project scope, leakage giua 2 user, scope khong inject khi cot khong co. |
| [X] A4 | Idempotent few-shot promotion | SQLite path: `UNIQUE INDEX idx_fewshot_query_id_unique` + `INSERT OR IGNORE` (Postgres da co `ON CONFLICT DO NOTHING`). Test `test_promote_feedback_example_is_idempotent_for_same_query_id`. |
| [X] A5 | audit_log retention 90 ngay | `_audit_retention_loop` background task; settings `AUDIT_RETENTION_DAYS=90` / `AUDIT_RETENTION_INTERVAL_SECONDS`. Test `tests/backend/test_audit_retention.py` (2 case). |
| [X] C1 | FNA validator data quality | `scripts/validate_fna_source.py` mo rong: row-count delta vs lan truoc, FK integrity, value range, null rate. JSON report `docs/fna-validation/<ts>-<connector>.json`. Test (6 case). |
| [X] C2 | Postgres FNA importer test (gated) | `tests/backend/test_fna_importer_postgres.py` - gated bang `PTSC_TEST_POSTGRES_URL`. Reuse seed_postgres_fna.py + validate qua PostgreSQLConnector. Skip sach khi env unset. |
| [X] C3 | Reconciliation report (P2) | `scripts/fna_reconciliation.py` - doc JSON control totals, join voi DataConnector, flag delta vuot tolerance, exit code 2 khi failure. Chay weekly trong pilot. |
| [X] D1 | audit_log schema mo rong | Them 6 cot (`decision_mode`, `llm_tier`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `cache_layer`) + ALTER migration cho DB cu. `_append_audit_log` nhan `observability` / `decision`, tu extract token/cost/tier. |
| [X] D2 | LLM cost panel | LogsSummary them 7 truong cost rollup; `_get_cost_summary_sync` aggregate today + 7d + tier breakdown + decision_mode + cache_layer counts. Frontend LogsView them panel "Chi phi LLM" voi tile + tier badges. |
| [X] D3 | Replace O(n) `_find_query_log_entry` (P2) | Indexed query tren audit_log (UNIQUE `idx_audit_query_id`). Fallback JSONL cho query truoc thoi D1. Cai thien feedback POST latency tu ~50ms (10K log entries) xuong <1ms. |
| [X] E1 | Triage 14 fail tests | metadata_graph_v2 (2): align asssertion voi canonical Q7 template. phase2_fixes (1): set `__module__="llm"` tren fake generate_sql. planner_stream (8): `ALLOWED_METRICS` union voi `KPI_KEYWORDS` cho heuristic KPIs (`duration_vs_plan` / `project_value`); extend `_build_project_ranking_sql` ho tro project_value via CTE; align test `routes_risk_metric_by_entity` voi current behavior. v2_suite (3): them strong-source-pattern (require explicit determiner) cho `detect_source_entity_type`. |
| [X] E2 | Demo verify parametrized | `verify_demo_9q_local.py --connector sqlite\|postgres` + `--db-path` + `--database-url` + `--out`. Output: `docs/demo-9q-local-verify-<connector>.json`. SQLite path van ghi file legacy de bao backward compat. |
| [X] E3 | Postgres pool stress test (gated) | `test_postgres_pool_handles_concurrent_queries`: 50 concurrent reads, assert khong co `OperationalError`, pool max <= 10. |
| [X] E4 | CI gate Demo V4 + matrix | `.github/workflows/ptsc-chat-data-ci.yml` them job `demo-9q-verification` matrix theo connector (sqlite green, postgres stub khi gating #5 dong + service-job docker-compose), upload artifact. |
| [X] F1 | Decision thresholds config-driven | Da co san: `settings.DECISION_AUTO_CONFIDENCE` / `settings.DECISION_CLARIFY_CONFIDENCE` trong `_decision_metadata`. Logging effective values vao audit_log gop vao D1. |
| [X] F2 | Decision recalibration script (P2) | `scripts/recalibrate_decision_layer.py` chay weekly: join audit_log × feedback theo query_id, tinh precision/recall per mode, de xuat threshold moi (heuristic step ±0.01-0.05 dua tren gap so voi target). KHONG tu update — chi in recommendation cho PM duyet. |
| [X] B6 | Vietnamese mock RAG corpus | 11 docs (5 hop dong PVN/VSP/PTTEP/BSR/Nghi Son + 3 quy che + 2 cong van + 2 kiem toan + 1 thong tu BTC + 1 quy dinh tai san) thay cho 4 toy markdown ban dau. |
| [X] B7 | Vietnamese RAG integration test | `tests/backend/test_rag_integration_vi.py` - 14 test gom 8-cau fixture intent classifier, corpus chunking sanity, conversation threading, schema round-trip. |
| [X] B8 | Update roadmap + RAG.md | T2.15 promoted len Phase 2 full, document carve-outs Phase 3 (T3.21 hybrid fusion, OCR, T3.19 reranker, T3.20 chunk-RBAC). Ghi ro dependency vao gating #5. |

#### CTO notes - Phase 2 tech readiness (cap nhat 2026-05-09)

- **Tech-side ready 100%.** 421/421 backend pytest, 36/36 frontend test, Demo V4 9-cau van 9/9 PASS. Hardening pass dong tat ca 10 critical/high blocker tu audit ngay 2026-05-07.
- **Runtime pilot nen dung Postgres**, khong dung SQLite. Excel/CSV la source import tu Business/Data team; app query Postgres qua `DATA_CONNECTOR=postgres` + `DATABASE_URL`. Connection pool da configured (2-20 conns), pool stress test da viet (gated bang `PTSC_TEST_POSTGRES_URL`).
- **Postgres infra:** Docker local `redis + postgres/pgvector`, 4 init scripts (`001_learning_store.sql` + `002_fna_schema.sql` + `003_audit_extensions.sql` + `004_rag_embedding_dim.sql`), seed mock + validator + reconciliation script san sang.
- **SQLite** con ton tai de local fallback/test, khong xem la pilot runtime. **DuckDB** giu vai tro optional staging/analytics, khong phai runtime multi-user.
- **Truoc khi mo pilot that** Tech can 3 ngay setup: (1) lay Excel file that tu F&A Owner, (2) `import_fna_excel.py` -> `validate_fna_source.py --checks` -> kiem tra report sach, (3) seed `pilot_user_policy` theo danh sach user/scope tu Business/IT (KHONG seed mapping = non-admin bi deny-all), (4) chot KPI formula voi F&A Owner, (5) bump `CACHE_KEY_VERSION` neu can.
- **pgvector / few-shot / semantic cache:** da san sang ve plumbing; chat luong se phu thuoc feedback positive thuc te trong 1-2 tuan dau pilot. `recalibrate_decision_layer.py` chay weekly de de xuat threshold moi.
- **T2.15 RAG full Phase 2:** intent routing `document_lookup`, RagAnswerCard frontend voi citation, conversation threading, embedding hot-swap. **Phu thuoc gating #5** (LLM-on-prod-data policy) de flip `RAG_EMBEDDING_MODEL=text-embedding-3-small`; e5-base scaffolded la fallback offline neu Compliance reject. Migration `004_rag_embedding_dim.sql` xu ly vector dim change (256 -> 1536 / 768) khi swap.
- **Cost tracking:** PM dashboard hien hien hien chi phi LLM hom nay / 7 ngay / per-query / per-tier (intent / sql / reasoning) tu audit_log. `cost_per_query_today` la signal nhanh nhat de phat hien drift.
- **Phase 3 carve-outs van la Phase 3:** Hybrid SQL+RAG fusion (T3.21), OCR (T3.22), cross-encoder reranker (T3.19), chunk-level RBAC (T3.20), SSO/OIDC (T3.6), dbt YAML semantic (T3.2), explicit conversation state machine (T3.8).

### 3.5 Tieu chi pilot dat

- 10-20 user F&A active >= 4 tuan, >= 50 query/tuan/group.
- >= 80% cau hoi trong scope co rating positive hoac duoc F&A xac nhan dung.
- 0 incident leak du lieu ngoai phan quyen.
- Reconciliation hang tuan: sai lech trong nguong da ky voi F&A Business Owner.
- LLM cost/thang trong budget (chot voi IT trong tuan 1).

---

## 4. Phase 3 - Full PTSC deployment

**Thoi gian:** 3-6 thang, sau khi Phase 2 dat tieu chi.
**Muc tieu:** mo rong domain (PMO/Procurement/Asset/Manpower) va dat enterprise readiness (SSO, RBAC, governance, CI/CD, DR).

Phase 3 chia thanh 3 lop song song:

- **Lop 3A - Domain expansion:** them PMO/Procurement/Asset/Manpower len cung nen tang.
- **Lop 3B - Enterprise hardening:** kien truc, bao mat, governance, van hanh.
- **Lop 3C - RAG + Hybrid SQL+RAG (capability moat):** truy van tai lieu nghiep vu va ket hop voi SQL trong 1 response. Day la differentiator chinh so voi Microsoft Copilot va cac san pham generic.

### 4.1 Cong viec Business team

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| B3.1 | Chot data owner cho moi domain moi | PMO, Procurement, Asset, Manpower - moi domain 1 owner. Theo mau B2.1. |
| B3.2 | Mo rong dictionary KPI sang 4 domain | Phoi hop voi tung owner: 30-50 KPI/domain. Theo mau B2.2. |
| B3.3 | Golden question suite tung domain | 30-50 cau/domain, phan loai must-pass/nice-to-have/edge. Theo mau B2.3. |
| B3.4 | Champion network | Moi domain chon 1-2 user senior lam champion: train va dung, phan hoi truc tiep cho tech. |
| B3.5 | Operating model | Chot vai tro: Product Owner, Technical Owner, Data Owners (tung domain), Support L1/L2. SLA chinh thuc voi end user. |
| B3.6 | Change management va adoption tracking | KPI adoption thang: # active user, # query/user, % positive feedback. Survey hang quy. **Two-track tip:** neu PTSC da co M365 license, deploy Microsoft Copilot cho use case email/Teams/SharePoint song song voi PTSC AI - khong xung dot vi giai quyet 2 bai toan khac nhau, va tao quick win trong khi PTSC AI mo rong domain. Ghi vao adoption plan. |
| B3.7 | Process tiep nhan KPI moi/cau hoi moi | Form: ai yeu cau, KPI gi, source data, owner. Tech estimate effort, PM uu tien hang tuan. |
| B3.8 | Security/data sign-off | Voi IT va Phap che PTSC: ky review SSO, RBAC, row-level, masking, retention truoc khi go-live moi domain. |

### 4.2 Cong viec Tech team

#### Lop 3A - Domain expansion

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| T3.1 | DataConnector abstraction | Tao `DataConnector` Protocol voi `execute / get_schema / test_connection`. Implement: `DuckDBConnector`, `PostgreSQLConnector`, `BigQueryConnector` neu PTSC dung GCP, `CSVConnector` cho ERP exports. Registry cho phep mot session truy van nhieu source. |
| T3.2 | dbt-style YAML semantic layer | Chuyen `KPI_DEFINITIONS` va `FIELD_METADATA` tu Python sang `metrics.yml` co schema (name, label, model, expression, dimensions, time_grains). LLM doc YAML tai query time. **Them KPI = sua YAML, khong can deploy code.** |
| T3.3 | Domain data mart cho 4 domain moi | Theo mau T2.2 nhung apply cho PMO/Procurement/Asset/Manpower. Owner moi mart la data owner Business da chot. |
| T3.4 | Mo rong metadata registry voi domain ontology | Them entity moi (work_package, vendor, asset, headcount), relationship cross-domain (project -> vendor, project -> asset). |
| T3.5 | Dashboard templates per persona | CFO, PMO, Procurement Manager, Asset Manager: moi persona 1 first-screen dashboard. Dung lam fallback khi user khong hoi cau hoi cu the. |

#### Lop 3B - Enterprise hardening

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| T3.6 | SSO/OIDC tich hop AD PTSC | Lam viec voi IT PTSC: SAML hoac OIDC, group-to-role mapping (AD group -> Finance Analyst etc.). Thay auth toi thieu cua Phase 2. |
| T3.7 | RBAC + Row-level security day du | Mo rong tu Phase 2 sang tat ca domain. Policy table `(user_id, scope_type, scope_value)`. Query rewriter trung tam. Test bang attacker scenarios. |
| T3.8 | Explicit conversation state machine | Refactor `SessionContextStore`: Enum `ConversationState` (FRESH, ENTITY_ANCHORED, RELATIONSHIP_DRILLDOWN, METRIC_FOCUS, COMPARISON, RESET). State transitions tap trung mot cho. Scope lineage thanh DAG thay vi flat stack - "quay lai du an ban dau" la graph traversal khong phai pattern matching tieng Viet. |
| T3.9 | Container deployment + CI/CD | Dockerfile + docker-compose cho dev. Production: K8s hoac VM voi blue-green. CI: build/test/eval gate (>=85% pass moi domain) truoc khi merge. |
| T3.10 | Centralized observability | Logs -> ELK hoac Grafana Loki. Metrics -> Prometheus + Grafana dashboards. Alert: latency p95 > 5s, error rate > 5%, LLM cost spike > 50% baseline. |
| T3.11 | Model/prompt governance | Prompt va eval suite version trong git. Release gate: phai pass eval >=85% truoc khi promote prompt moi vao prod. |
| T3.12 | DR + backup | RPO/RTO da ky voi IT. Backup data mart hang ngay, audit log hang ngay. Restore drill 1 lan/quy. |
| T3.13 | DLP/masking PII | Phoi hop voi Phap che: liet ke truong PII (luong, ho ten ca nhan neu co). Masking trong cac response/log. Khong log raw prompt co PII. |
| T3.14 | Frontend perf cho conversation dai | Virtualize message list (`react-virtual`) khi >50 message. Code splitting cho `vendor-recharts` (giam 576kB). URL-based state: session_id trong URL params de share/bookmark. |
| T3.15 | Optimistic UI cho SuggestionChip | Khi user click suggestion, append message vao chat ngay khong cho API (200ms saving). |
| T3.16 | Rate limiting per-user | Mo rong rate limit hien tai (per session/IP) sang per-user va per-org. |

#### Lop 3C - RAG + Hybrid SQL+RAG

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| T3.17 | Document ingestion pipeline | Pipeline: detect format (PDF text / DOCX / XLSX / HTML) -> hierarchical chunking (chuong -> muc -> doan) -> dual embedding (dense `text-embedding-3-small` + sparse BM25 index). Metadata moi chunk: `{source, page, section, doc_id, doc_date, allowed_departments, project_ids}`. Source tai lieu: SharePoint connector hoac local mount. |
| T3.18 | Migrate vector store pgvector -> **Qdrant** | Khi data mart RAG vuot 100K chunks va can advanced filtering/multi-tenant collection. Qdrant ho tro hybrid search BM25+dense natively va filter theo payload. Giu pgvector cho SQL cache (T2.7) - phan tach concern. |
| T3.19 | Hybrid retrieval pipeline | Per query: query rewriting (expand acronym, inject conversation context) -> dense search + BM25 search -> Reciprocal Rank Fusion -> top-20 candidate -> **cross-encoder reranker** (`ms-marco-MiniLM` hoac tuong duong) -> top-5 -> context compression -> LLM answer voi inline citation `[source: doc_name, page]`. |
| T3.20 | **Document RBAC** | Chunk metadata gan `allowed_departments` va `project_ids`. Query time: filter chunks theo `user.department` va `user.accessible_project_ids`. Test bang attacker scenario: user ke toan khong duoc thay hop dong cua phong khac. Phoi hop voi T3.7. |
| T3.21 | **Hybrid SQL+RAG response fusion** (capability moat) | Intent classifier them mode `hybrid`. Vi du: "Hop dong PVN nam ngoai co dieu khoan bao lanh khong, va du an do loi nhuan bao nhieu?" -> chay song song: SQL (loi nhuan) + RAG (dieu khoan hop dong) -> Response Fusion module ghep thanh 1 cau tra loi voi citation. **Day la differentiator chinh so voi Copilot - khong san pham generic nao lam duoc voi schema PTSC.** |
| T3.22 | OCR cho PDF scan (stretch) | Chi lam neu khao sat thuc te phat hien hop dong PTSC nhieu ban scan. Dung Unstructured.io (Tesseract backend). Effort 1-2 tuan. Bo qua neu hop dong da text-based. |

#### Lop 3C-bonus - Intelligence & self-improvement

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| T3.23 | User preference memory | Khi user chon clarification option o T2.13, luu `(user_id, intent_context, chosen_metric)`. Lan sau gap intent tuong tu, boost score metric do trong scoring (vi du +0.15). Reset khi user explicit "khac di". |
| T3.24 | Shadow testing v1 vs v2 rules | Run heuristic_plan (v1) song song voi llm_plan (v2) tren cung cau hoi. Log diff (metric mismatch, SQL khac biet). Khong anh huong response thuc te (chi v1 chay). Review log hang tuan -> nang rule khi v2 consistently dung hon. **Cong cu de cai thien rules ma khong phai doan.** |

### 4.3 Tieu chi enterprise readiness

- Security sign-off (IT + Phap che PTSC).
- Data owner sign-off cho moi domain.
- Uptime/SLA da thong nhat va dat trong 1 quy.
- Audit log day du theo user/session/query/result, retention >= 1 nam.
- Chi phi LLM + ha tang trong budget.
- Eval pass rate >= 85% moi domain, on dinh 4 tuan lien tiep.
- RAG precision@5 >= 0.85 tren golden question suite tai lieu (Lop 3C).
- Hybrid SQL+RAG response demo duoc voi >= 5 use case thuc cua PTSC.

---

## 5. Quyet dinh nghiep vu phai chot (gating)

8 quyet dinh nay khoa kha nang Phase 2 khoi dong. Business team (B1.2) chiu trach nhiem lay cau tra loi tu PTSC stakeholders.

| # | Quyet dinh | Cau hoi can chot | Owner PTSC | Trang thai | Ngay chot |
|---|---|---|---|---|---|
| 1 | He thong nguon F&A | ERP / accounting DB / DWH / Excel controlled / read replica? | _CFO + IT_ | _OPEN_ | _-_ |
| 2 | Owner KPI source-of-truth | Ai ky cong thuc KPI tai chinh? | _F&A_ | _OPEN_ | _-_ |
| 3 | Permission model | Ai duoc xem du lieu nao theo customer/project/BU? | _CFO + IT_ | _OPEN_ | _-_ |
| 4 | Refresh cadence | Near real-time / hang ngay / hang tuan? | _Data team_ | _OPEN_ | _-_ |
| 5 | LLM-tren-prod-data policy | Cho phep LLM sinh SQL truc tiep tren prod, hay chi template/approved SQL? | _IT + Compliance_ | _OPEN_ | _-_ |
| 6 | Approval workflow cho insight/recommendation | Insight tu dong duoc display luon, hay can review truoc? | _F&A_ | _OPEN_ | _-_ |
| 7 | Pilot SLA + support model | Ho tro gio nao, response time bao lau? | _PM + IT_ | _OPEN_ | _-_ |
| 8 | Pilot success threshold | Tieu chi gi de sang Phase 3? | _CFO + PM_ | _OPEN_ | _-_ |

**Uu tien:** #1 + #5 + #2 phai chot truoc khi Tech team commit capacity Phase 2. #3, #4, #6, #7, #8 chot trong tuan 1-2 cua Phase 2.

---

## 6. Rui ro xuyen suot

**Cap nhat 2026-05-09:** rui ro nao ket thuc bang `[CLOSED]` la mitigation da deploy va co test. Rui ro `[OPEN]` la van con phu thuoc Business action hoac chi quan sat duoc khi pilot chay.

- **Drift KPI** `[OPEN — phu thuoc B2.2]`: cong thuc trong demo khac cong thuc thuc te cua F&A. Mitigation: B2.2 dictionary co chu ky tu Phase 2 + reconciliation script (C3) chay weekly.
- **Hallucination tren du lieu that** `[CLOSED]`: T2.9 schema-constrained validator + T2.8 few-shot tu lich su thanh cong. **Bo sung 2026-05-09:** RBAC leakage test (A3) confirm scope inject dung; FNA validator (C1) catch FK + value range + null rate violation truoc khi pilot bat dau.
- **Stakeholder churn** `[OPEN]`: owner thay doi giua phase. Mitigation: §5 ghi ten + ngay; B3.5 operating model formalize sau pilot.
- **LLM cost vuot kiem soat** `[CLOSED]`: T2.6 multi-tier routing, T2.7 semantic cache, **T2.12 + D2 cost dashboard real-time** (today / 7d / per-tier). PM xem hang ngay; threshold cost-per-query trigger alert.
- **Khong co feedback signal** `[CLOSED]`: T2.10 thumbs-up/down + T2.11 auto-promote + F2 recalibration script. Pilot day 1 da co.
- **Postgres connection exhaustion duoi pilot load** `[CLOSED]`: A1 connection pool 2-20, E3 stress test 50 concurrent reads, monitor `pg_stat_activity` qua dashboard.
- **OpenAI embedding cho RAG cho gating #5** `[OPEN — phu thuoc gating #5]`: neu Compliance reject, fallback `multilingual-e5-base` da scaffolded; switch la 1-line config + re-ingest. Migration `004_rag_embedding_dim.sql` xu ly vector dim change.
- **Demo regression khi push tech moi** `[CLOSED]`: E2 demo verify parametrized + E4 CI gate fail merge khi 9-cau khong PASS.
- **Audit log bloat** `[CLOSED]`: A5 retention 90 ngay, background task xoa rows qua han, indexed query cho lookup.

---

## 7. Backlog uu tien (cho PM)

### Trang thai 2026-05-09

**Tech:** Phase 2 stack (T2.1 - T2.15) **+ Hardening pass (A1-A5, B1-B8, C1-C3, D1-D3, E1-E4, F1-F2)** da xong toan bo. Backend 421 pass / 0 fail / 18 skipped, frontend 36/36, Demo V4 9/9 PASS, CI gate matrix wired.

**Business:** 8 quyet dinh van OPEN (xem §5). Khong co quyet dinh, khong flip Phase 2 duoc.

### Tuan nay - Business action (BLOCKING)

- [Business] **B1.2 dat lich gap CFO + IT + Compliance** cho 3 quyet dinh uu tien:
    - **#1 Nguon F&A**: Excel/CSV controlled? read replica DWH? ERP API?
    - **#5 LLM-tren-prod-data policy**: cho phep OpenAI embedding tren noi dung hop dong khong? Neu khong, dung `multilingual-e5-base` offline.
    - **#2 Owner KPI source-of-truth**: ai ky cong thuc 10-15 KPI uu tien.
- [Business] B2.1 chot F&A Business Owner cho pilot.
- [Business] B2.2 chuan bi Excel dictionary 10-15 KPI uu tien (ten, dinh nghia, cong thuc, grain, source, owner, nguong sai lech).
- [Business] B2.3 viet 50-cau golden question suite F&A (must-pass / nice-to-have / edge-case).

### Khi 8 quyet dinh dong (T+0 -> T+3 ngay)

Tech execution co the chay trong **3 ngay**:

- **Ngay 1:**
    1. F&A Owner cap Excel that.
    2. `python scripts/import_fna_excel.py --source <file>.xlsx --db-path ...`.
    3. `python scripts/validate_fna_source.py --connector postgres --database-url ... --checks` -> kiem tra `errors==[]`, `fk_violations==[]`, `null_rate_violations==[]`.
    4. Set `RAG_EMBEDDING_MODEL=text-embedding-3-small` neu Compliance ky #5; otherwise giu `multilingual-e5-base`. Run migration `004_rag_embedding_dim.sql` neu doi.
    5. Re-ingest RAG corpus: `python scripts/ingest_rag_documents.py --source ./pilot-docs ...`.
- **Ngay 2:**
    1. Seed `pilot_user_policy` theo danh sach 10-20 user pilot tu Business/IT.
    2. Run `python scripts/verify_demo_9q_local.py --connector postgres` -> 9/9 PASS.
    3. Manual smoke: 5 cau hoi tu B2.3 golden suite.
    4. `production_smoke.py` + `verify_demo_9q_local.py` chay 2 lan lien tiep.
- **Ngay 3:**
    1. F&A cap control totals JSON cho `scripts/fna_reconciliation.py` -> reconciliation pass tolerance 1%.
    2. Onboarding 30 phut cho 10-20 user pilot.
    3. Bat pilot — feedback thumbs-up/down day 1.

### Pilot week 1-2 (sau go-live)

- [Tech] Quan sat cost dashboard moi sang (today + 7d + per-tier). Trigger alert neu cost_per_query > baseline 50%.
- [Tech] Run `scripts/recalibrate_decision_layer.py --window-days 7` thu Sau hang tuan, paste recommended thresholds vao `.env` sau khi PM duyet.
- [Tech] Run `scripts/fna_reconciliation.py` thu Sau hang tuan, F&A xem deviation report.
- [Business] B2.6 review batch feedback thumbs-down thu Sau hang tuan, phan loai (sai SQL / sai KPI / data sai / ngoai scope).
- [Business] B2.4 reconciliation voi bao cao chuan F&A — moi tuan.

### Khong lam trong Phase 1/2 (xac nhan lai)

- SSO enterprise, dbt YAML semantic, explicit state machine, virtualized message list, DR drill - tat ca la Phase 3.
- **Hybrid SQL+RAG fusion (T3.21), advanced RAG voi Qdrant (T3.18) / cross-encoder (T3.19), document chunk-level RBAC (T3.20), OCR (T3.22), shadow testing v1 vs v2 (T3.24), user preference memory (T3.23)** - tat ca la Phase 3 Lop 3C.
- Forecast tai chinh tu do, action recommendation tu dong - khong nam trong roadmap nay neu chua co model validation va approval workflow.

---

## 8. Ghi chu ky thuat (giu nguyen tu ban truoc)

- Giu deterministic SQL la duong mac dinh cho KPI chuan; chi dung LLM cho cau hoi hard reasoning hoac ngoai template.
- Moi KPI production phai co owner, cong thuc, grain, source table, reconciliation report va golden tests.
- Tat ca truy van production read-only, co timeout, row limit, audit, va explain/debug trace.
- Khong log prompt/result co PII hoac du lieu nhay cam neu chua co masking/retention policy.
- Redis bat buoc cho Phase 2 tro di neu can memory nhieu instance.
- SQLite chi nen dung demo/local; pilot/production can DuckDB hoac DB managed.

---

## 9. Anchor file lien quan

**Docs**
- [QUICK_REF.md](QUICK_REF.md) - cheat sheet
- [API.md](API.md) - endpoint surface, streaming envelope
- [DATABASE.md](DATABASE.md) - schema, KPI catalog
- [TESTING.md](TESTING.md) - pytest/vitest/demo scripts
- [DEPLOYMENT.md](DEPLOYMENT.md) - production env, gating, smoke
- [RAG.md](RAG.md) - Phase 2 RAG architecture, embedding backends, intent routing
- [fna-data-contract.md](fna-data-contract.md) - F&A Excel import contract

**Demo & validation outputs**
- [demo-results/demo-9q-local-verify.json](demo-results/demo-9q-local-verify.json) - demo V4 SQLite latest run
- `demo-9q-local-verify-postgres.json` - demo V4 Postgres run (sau khi seed)
- `fna-validation/<ts>-<connector>.json` - FNA quality reports (C1)
- `fna-validation/reconciliation-<ts>-<connector>.json` - reconciliation reports (C3)
- `decision-recalibration/recalibration-<ts>.json` - threshold recommendations (F2)

**Backend critical files**
- [../backend/cache.py](../backend/cache.py) - `CACHE_KEY_VERSION` (`sql-v11-rag-phase2`)
- [../backend/semantic.py](../backend/semantic.py) - `KPI_DEFINITIONS`, `FIELD_METADATA`, `ALLOWED_TABLES`, `SCHEMA_DDL`
- [../backend/planner.py](../backend/planner.py) - `_infer_work_mode`, `build_query_plan`, `_build_business_unit_comparison_sql`, `_build_project_ranking_sql`
- [../backend/metric_registry.py](../backend/metric_registry.py) - MetricRegistry single source of truth (T2.14)
- [../backend/data_connector.py](../backend/data_connector.py) - DataConnector abstraction (sqlite/duckdb/postgres)
- [../backend/postgres_pool.py](../backend/postgres_pool.py) - shared `psycopg_pool.ConnectionPool` (A1)
- [../backend/learning_store.py](../backend/learning_store.py) - few-shot + semantic SQL cache
- [../backend/document_store.py](../backend/document_store.py) - RAG ingestion + hybrid retrieval
- [../backend/rag_embeddings.py](../backend/rag_embeddings.py) - embedding backend hot-swap (B5)
- [../backend/conversation_context.py](../backend/conversation_context.py) - SessionContextStore + RAG threading (B3)
- [../backend/request_intent.py](../backend/request_intent.py) - `document_lookup` classifier (B1)
- [../backend/main.py](../backend/main.py) - audit_log mo rong (D1) + cost summary (D2) + retention loop (A5)
- [../backend/observability.py](../backend/observability.py) - `utcnow()` / `utcnow_iso()` helpers (A2)

**Frontend**
- [../frontend/src/components/RagAnswerCard.tsx](../frontend/src/components/RagAnswerCard.tsx) - RAG citation card (B4)
- [../frontend/src/components/LogsView.tsx](../frontend/src/components/LogsView.tsx) - PM dashboard + cost panel (D2)
- [../frontend/src/types.ts](../frontend/src/types.ts) - QueryResponse + LogsSummary types

**Scripts (pilot operations)**
- [../scripts/import_fna_excel.py](../scripts/import_fna_excel.py) - F&A Excel/CSV importer
- [../scripts/seed_postgres_fna.py](../scripts/seed_postgres_fna.py) - mock Postgres seed
- [../scripts/validate_fna_source.py](../scripts/validate_fna_source.py) - schema + data quality validator (C1)
- [../scripts/fna_reconciliation.py](../scripts/fna_reconciliation.py) - control-total reconciliation (C3)
- [../scripts/ingest_rag_documents.py](../scripts/ingest_rag_documents.py) - RAG corpus ingestion
- [../scripts/search_rag.py](../scripts/search_rag.py) - RAG search CLI
- [../scripts/verify_demo_9q_local.py](../scripts/verify_demo_9q_local.py) - Demo V4 9-cau verify (E2 parametrized)
- [../scripts/recalibrate_decision_layer.py](../scripts/recalibrate_decision_layer.py) - decision threshold recommender (F2)
- [../scripts/production_smoke.py](../scripts/production_smoke.py) - pre-flight smoke

**Infra**
- [../infra/postgres/init/](../infra/postgres/init/) - Postgres init SQL scripts
- [../docker-compose.yml](../docker-compose.yml) - Postgres + pgvector + Redis local
- [../../.github/workflows/ptsc-chat-data-ci.yml](../../.github/workflows/ptsc-chat-data-ci.yml) - CI gate (E4)