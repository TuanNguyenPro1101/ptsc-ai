# PTSC AI - Roadmap trien khai 3 phase

Ngay cap nhat: 2026-05-04
Pham vi: repo `ptsc-ai`, source of truth la `ptsc-chat-data/`.
Owner: Brian Nguyen (PM). Hai team thuc thi: **Business** va **Tech**.

> Ghi chu doc: moi nhiem vu trong roadmap deu duoc gan team-in-charge va huong dan ngan gon "lam gi/lam nhu the nao". Khi mot nhiem vu can ca hai team thi gan `[Business + Tech]` va tach ro phan moi ben.

---

## 0. Tom tat dieu hanh (cho PM)

San pham hien o muc prototype tot, du de demo dieu hanh nhung **chua du de pilot voi du lieu that**. Lo trinh chia thanh 3 phase:

1. **Phase 1 - Now (truoc demo, 1-2 tuan):** dong goi demo on dinh, vai sua loi ky thuat nhanh, va chot 8 quyet dinh nghiep vu de mo khoa Phase 2.
2. **Phase 2 - Limited pilot F&A (4-8 tuan sau khi 8 quyet dinh duoc chot):** pilot 10-20 nguoi dung Tai chinh ke toan tren du lieu that gioi han, thiet lap feedback loop tu ngay 1, nang loi ky thuat (DuckDB, Redis, semantic cache, few-shot retrieval).
3. **Phase 3 - Full PTSC deployment (3-6 thang sau pilot dat tieu chi):** mo rong sang PMO/Procurement/Asset/Manpower, sau do enterprise rollout co SSO, RBAC, row-level security, governance, CI/CD.

**Cac nut cham co the chan tien do** (theo thu tu uu tien): chot he thong nguon F&A, chot policy LLM-tren-prod-data, chot owner KPI F&A. Khong co 3 cai nay thi tech team chi co the chuan bi nen tang chu khong xay duoc Phase 2 thuc su.

**Khuyen nghi quan trong nhat tu CTO assessment:** trien khai **feedback thumbs-up/thumbs-down tu ngay dau Phase 2**. Sau 4 tuan se co 200-300 cap (cau hoi, SQL, rating) - day chinh la training data bien san pham tu "demo tot" thanh "he thong nguoi dung tin de ra quyet dinh".

### Vi tri canh tranh va two-track adoption strategy

PTSC AI **khong canh tranh truc tiep** voi Microsoft Copilot/M365. Hai san pham giai quyet hai bai toan khac nhau:

- **PTSC AI:** chat-to-data tren **DWH noi bo + KPI nghiep vu PTSC** + (Phase 3) hop dong/tai lieu nghiep vu. Cai Microsoft khong lam duoc voi schema/KPI rieng cua PTSC.
- **Microsoft Copilot:** soan email, tom tat meeting Teams, search SharePoint. Cai PTSC AI khong lam.

**Khuyen nghi PM:** neu PTSC da co M365 license, **deploy Copilot song song** trong khi PTSC AI pilot - quick win cho lanh dao thay AI chay nhanh, giam suc ep "tai sao chua xong". Hai track khong xung dot ngan sach vi Copilot la per-seat license san co. Ghi vao change-management plan o §4.1 (B3.6) khi sang Phase 3.

**Capability moat Phase 3:** **hybrid SQL+RAG response fusion** - vi du cau hoi "Hop dong PVN nam ngoai co dieu khoan bao lanh thuc hien khong, va du an do hien tai loi nhuan bao nhieu?" tra ve mot response ket hop SQL (loi nhuan) + RAG (dieu khoan trong PDF hop dong). Khong he thong nao tren thi truong lam duoc tren custom DWH cua PTSC. Day la ly do dau tu Phase 3.

---

## 1. Hien trang ky thuat (snapshot 2026-05-04)

### Da co

- Backend FastAPI: `/api/query`, `/api/query/stream`, `/api/logs`, `/api/evals/run`, `/api/health`.
- Frontend React/Vite: chat panel, result panel, table/chart/insight, logs, retry, export.
- Pipeline: planner/router, deterministic SQL templates, fallback LLM SQL, guardrails (chi SELECT/WITH, allowlist tables, validate cols, timeout, row limit), correction retry, cache.
- Metadata registry: entity graph + metric specs cho customer/project/contract/vendor/asset/work package/employee/business unit/service type.
- Conversation memory: root/current scope, follow-up, ambiguity clarification, Redis-backed store (optional).
- Observability: stage latency, token/cost, query logs, trace JSONL.
- Test: backend 322 passed / 16 skipped, frontend 19 passed.
- Demo V4 9-question script: 9/9 PASS ([demo-results/demo-9q-local-verify.json](demo-results/demo-9q-local-verify.json)).

### Khoang trong (theo nhom)

| Nhom | Khoang trong chinh |
|---|---|
| LLM strategy | Single-tier model, khong route theo do kho; chua dung tool_use/structured outputs (van parse JSON tu free-form text); khong co semantic cache. |
| Text-to-SQL | Khong co few-shot retrieval tu lich su query thanh cong; khong co schema-constrained validator chan hallucination truoc khi cham DB. |
| Memory | State machine implicit, nam rai trong nhieu method; chua co lineage graph cho scope. |
| Data layer | SQLite local file - khong scale cho multi-user/du lieu that; chua co connector abstraction sang DWH/ERP. |
| Semantic layer | KPI hardcode trong Python rai rac (KPI_DEFINITIONS + MetricSpec + planner logic) - **khong co single MetricRegistry**; them KPI = code deploy. |
| Decision UX | Khi confidence thap, he thong **execute thang khong hoi lai**. Khong co clarification flow, khong co explain "tai sao chon metric nay". User khong tin va khong sua duoc. |
| Document Q&A | **Khong co RAG**. Hop dong PDF/Word, quy trinh ISO, manual HSE - khong truy van duoc. Khoang trong nay chan **moat capability hybrid SQL+RAG cua Phase 3.** |
| Observability | Co latency/token nhung **chua co user feedback signal** va **chua co auto few-shot extraction**. |
| Security | Chua co auth, chua co RBAC, chua co row-level security, CORS chi mo localhost. |

---

## 2. Phase 1 - Truoc demo (NOW)

**Thoi gian:** 1-2 tuan tu 2026-05-04.
**Muc tieu:** demo dieu hanh on dinh tren dataset frozen, dong thoi mo khoa 8 quyet dinh nghiep vu de Phase 2 co the bat dau ngay khi demo xong.

**Ngay buoc ra khoi Phase 1:** demo chay 2 lan lien tiep khong loi tren script 9 cau (V4) + 8 quyet dinh nghiep vu da co cau tra loi tu PTSC.

### 2.1 Cong viec Business team

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| B1.1 | Chot kich ban demo va persona nguoi xem | Lam viec voi ban dieu hanh PTSC: xac dinh ai trong phong, ho quan tam metric gi, demo bao nhieu phut. Output: 1 trang demo brief gom audience, key message, 9 cau hoi V4 + ly do moi cau. |
| B1.2 | Lay cau tra loi cho **8 quyet dinh nghiep vu** (xem §5) | Gap tung stakeholder (CFO/IT/Data owner). 3 quyet dinh uu tien: (1) he thong nguon F&A, (2) policy LLM tren prod data, (3) owner KPI F&A. Ghi vao file `docs/ptsc-rollout-roadmap.md` §5 voi ten nguoi va ngay chot. |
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
| T2.2 | Dinh nghia data contract va dung F&A data mart toi thieu | Voi data owner PTSC (xac dinh tu B2.1): tao read-only mart cho AR, AP, revenue, cost, project, contract, customer. Refresh theo cadence chot tai quyet dinh #4. Mart la PostgreSQL hoac DuckDB doc Parquet tu nightly export ERP. |
| [X] T2.3 | Redis session store | Bat `CONVERSATION_STORE=redis`. Chi serialize scope IDs + entity types + turn metadata, **khong serialize raw rows** (CTO assessment). Rows giu trong cache thoi gian gioi han rieng. |
| [X] T2.4 | Auth that + audit log | Login noi bo (username/password trong Postgres) hoac SSO so dang neu IT PTSC ho tro. Moi query log: user_id, session_id, timestamp, SQL, row_count, duration. Bang `audit_log` tach rieng, retention >= 90 ngay. |
| [X] T2.5 | RBAC theo role + row-level scope | 3 role: Finance Viewer, Finance Analyst, Admin. Row-level: filter business_unit/customer/project theo role mapping (chot tai quyet dinh #3). Implement bang query rewriter inject `WHERE business_unit IN (...)` truoc khi execute. |

#### LLM & SQL accuracy (tuan 2-5)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.6 | Multi-tier model routing | 3 tier: `INTENT_MODEL` (Haiku/4o-mini cho classify), `SQL_MODEL` (Sonnet/4o cho gen SQL), `REASONING_MODEL` (Opus/o1 cho HARD_PATTERN). Lo gic route trong `_infer_work_mode`. Tat tier rieng theo feature flag de A/B. |
| T2.7 | Embedding-based semantic SQL cache | Thay exact SHA-256 cache key bang cosine similarity tren question embedding. Tang cache hit rate tu ~15% len ~60%. Storage: pgvector trong cung Postgres voi data mart, hoac Qdrant standalone. **Bump `CACHE_KEY_VERSION` khi merge.** |
| T2.8 | Few-shot retrieval tu vector store | Moi query thanh cong (rated positive boi feedback hoac do user khong sua) -> luu (question_embedding, sql, schema_tables). Khi query moi den, retrieve top-3 similar pair voi filter theo required_tables, inject vao SQL prompt. **Anh huong cao nhat den SQL accuracy.** |
| [X] T2.9 | Schema-constrained SQL validator | Xay `SchemaParser` doc DDL, extract tat ca `table.column` hop le. Validate output LLM truoc execute. Chan ~80% hallucination truoc khi cham DB. |

#### Observability & feedback loop (tuan 1-2, **uu tien cao nhat**)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.10 | **Feedback thumbs-up/down (frontend + backend)** | Frontend: them 2 nut sau moi response, gui `POST /api/feedback {query_id, rating, reason?}`. Backend: bang `feedback (query_id, question, sql, rating, reason, user_id, ts)`. **Day la khuyen nghi quan trong nhat tu CTO assessment - phai co tu ngay 1 cua pilot.** |
| T2.11 | Auto-promote positive examples vao few-shot store | Cron hang ngay: filter rating=positive trong 24h, embed question, push vao vector store cho T2.8. |
| [X] T2.12 | Dashboard van hanh cho PM | Single page: cache hit rate, % cau hoi co LLM, p50/p95 latency, LLM cost/ngay, top failure pattern. Brian xem hang ngay trong pilot. |

#### Decision Layer & semantic foundation (tuan 3-5)

| # | Nhiem vu | Huong dan ngan gon |
|---|---|---|
| [X] T2.13 | **L5 Decision & Interaction Layer** (confidence-based UX) | Sau khi resolve_metric tra ve confidence, route theo nguong: `>=0.8` AUTO execute; `0.5-0.8` AUTO_WITH_EXPLAIN (execute kem 1 dong "'tre' duoc hieu la billing_gap, neu y khac chon ben duoi"); `<0.5` CLARIFICATION (hoi lai voi 2-3 lua chon). Frontend hien clarification chip + "nhap tay". Anh huong: `backend/planner.py`, frontend `components/Clarification.tsx`. **Day la UX win lon nhat tu consultant - giam silent-failure va tang trust F&A.** |
| [X] T2.14 | Consolidate **MetricRegistry single source of truth** | Hien tai metric definitions nam o 3 cho: `KPI_DEFINITIONS` trong `semantic.py`, `MetricSpec` trong `planner.py`, va metric-pick logic an trong `_build_*_sql`. Gop thanh 1 module `backend/metric_registry.py` voi schema `(metric, source_table, expression, compatible_intents, grain, priority)`. Tat ca call site doc tu day. **Tien de bat buoc cho T2.13 va T3.2 (dbt YAML Phase 3).** |
| T2.15 | (Stretch, optional) **Basic RAG cho hop dong F&A** | **Chi lam neu B2.5 user pilot xac dinh truy van noi dung hop dong la pain point uu tien.** Pham vi gioi han: PDF text-based (khong OCR), chunking paragraph-level, embedding `text-embedding-3-small`, store o pgvector cung Postgres voi audit log. Tra loi co citation `[CT-2024-018, p.12]`. Khong lam hybrid fusion - de Phase 3. Effort 1-2 tuan; cat neu khong fit timeline. |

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

- **Drift KPI:** cong thuc trong demo khac cong thuc thuc te cua F&A. Mitigation: B2.2 dictionary co chu ky tu Phase 2.
- **Hallucination tren du lieu that:** SQL pass guardrail nhung tra so sai vi LLM hieu sai cot. Mitigation: T2.9 schema-constrained validator + T2.8 few-shot tu lich su thanh cong.
- **Stakeholder churn:** owner thay doi giua phase. Mitigation: §5 ghi ten + ngay; B3.5 operating model formalize sau pilot.
- **LLM cost vuot kiem soat:** Mitigation: T2.6 multi-tier routing, T2.7 semantic cache (60% hit rate), T2.12 dashboard cost.
- **Khong co feedback signal:** demo tot nhung pilot khong cai tien. Mitigation: T2.10 thumbs-up/down tu ngay 1 Phase 2 - **non-negotiable.**

---

## 7. Backlog uu tien (cho PM)

### Tuan nay (Phase 1)

- [Tech] T1.1 freeze demo, T1.6 `tai sao` HARD_PATTERN, T1.4 early return planner, T1.5 dedup semantic, T1.3 structured outputs.
- [Business] B1.2 dat lich gap CFO/IT cho 8 quyet dinh, B1.4 walkthrough UI tieng Viet voi 1 user F&A.

### Tuan ke tiep (Phase 1 -> Phase 2 transition)

- [Tech] T1.2 fix CI pytest temp, T1.7 API key auth, T1.8 smoke run, T1.9 UI polish.
- [Business] B1.1 demo brief, B1.3 Q&A du phong, B1.5 backup plan.
- [Business + Tech] Review buoi demo thu noi bo truoc demo chinh thuc.

### Khoi dong Phase 2 (sau khi 8 quyet dinh chot)

Uu tien tuan 1-2 Phase 2:

1. **T2.10 thumbs-up/down (CRITICAL)** - day 1.
2. T2.1 DuckDB swap (3h, ROI cao).
3. T2.4 auth + audit, T2.5 RBAC + row-level (chan rui ro security truoc khi co user that).
4. T2.2 F&A data mart va data contract (cho phep tat data mock).
5. B2.1 chot F&A Business Owner, B2.2 dictionary KPI.

### Khoi dong Phase 2 (sau khi 8 quyet dinh chot) - tiep

Uu tien tuan 3-5 Phase 2:

6. T2.13 L5 Decision Layer (auto/explain/clarify) - giam silent failure, tang trust F&A.
7. T2.14 Consolidate MetricRegistry - tien de bat buoc cho dbt YAML Phase 3.
8. T2.6 multi-tier model routing, T2.7 semantic SQL cache, T2.8 few-shot retrieval - sau khi T2.10 da co rating data 2 tuan dau.
9. T2.15 (optional) basic RAG hop dong - chi lam neu pilot user yeu cau.

### Khong lam trong Phase 1/2

- SSO enterprise, dbt YAML semantic, DataConnector abstraction, explicit state machine, virtualized message list, DR drill - tat ca la Phase 3.
- **Hybrid SQL+RAG fusion, advanced RAG voi Qdrant/cross-encoder, document RBAC, OCR, shadow testing, user preference memory** - tat ca la Phase 3 Lop 3C.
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

- [QUICK_REF.md](QUICK_REF.md) - cheat sheet
- [API.md](API.md) - endpoint surface, streaming envelope
- [DATABASE.md](DATABASE.md) - schema, KPI catalog
- [TESTING.md](TESTING.md) - pytest/vitest/demo scripts
- [DEPLOYMENT.md](DEPLOYMENT.md) - production env, gating, smoke
- [demo-results/demo-9q-local-verify.json](demo-results/demo-9q-local-verify.json) - demo V4 latest verified run
- [../backend/cache.py](../backend/cache.py) - `CACHE_KEY_VERSION`
- [../backend/semantic.py](../backend/semantic.py) - `KPI_DEFINITIONS`, `FIELD_METADATA`, `ALLOWED_TABLES`
- [../backend/planner.py](../backend/planner.py) - `_infer_work_mode`, `build_query_plan`, `_build_business_unit_comparison_sql`
