# PTSC AI - Assessment, Roadmap va ghi chu trien khai

Ngay danh gia: 2026-04-30

Pham vi danh gia: repo `ptsc-ai`, trong do source of truth la `ptsc-chat-data`.

## 1. Ket luan dieu hanh

Du an hien dang o trang thai prototype/technical preview kha tot cho demo dieu hanh va pilot co kiem soat trong khoi Tai chinh ke toan. Nen xem day la nen tang chat-to-data/analytics co san kha nang truy van tu nhien, sinh SQL co guardrail, hien thi bang/bieu do/insight, theo doi logs va ho tro hoi dap nhieu luot.

Chua nen rollout production toan Tong cong ty ngay. Cac thieu hut chinh nam o 5 nhom: xac thuc/phan quyen, ket noi du lieu that va data governance, do tin cay nghiep vu theo tung KPI, van hanh production/observability, va quy trinh pilot co owner ro rang. SQLite/mock data phu hop demo, nhung can thay bang data mart/warehouse co kiem soat truoc khi pilot chinh thuc.

Muc san sang de demo: cao, neu dung dataset demo va kich ban da chuan bi.

Muc san sang de pilot Tai chinh ke toan: trung binh-kha, can 3-6 tuan hardening va mapping du lieu that.

Muc san sang de mo rong cac ban du an/toan PTSC: chua du, can kien truc enterprise ve identity, RBAC, data contracts, audit, deployment, va operating model.

## 2. Hien trang ky thuat

### Da co

- Backend FastAPI voi cac endpoint chinh:
  - `POST /api/query`
  - `POST /api/query/stream`
  - `GET /api/logs`
  - `POST /api/evals/run`
  - `GET /api/health`
- Frontend React/Vite gom chat panel, result panel, table, chart, insight, logs, retry va export print/PDF.
- Query pipeline gom planner/router, deterministic SQL templates, fallback LLM SQL, SQL guardrails, schema validation, correction retry, timeout va cache.
- Metadata registry co entity graph va metric specs cho customer, project, contract, vendor, asset, work package, employee, business unit, service type.
- Conversation memory da co root/current scope, follow-up context, ambiguity clarification, Redis-backed store option.
- Observability co stage latency, token/cost estimate, query logs, trace store in-memory/jsonl.
- Test coverage kha rong: backend 13 test files, frontend 6 test files.
- Production checklist da co nhung con o muc toi thieu.

### Da kiem chung trong lan danh gia nay

- Frontend build: pass.
- Frontend tests: 19 passed.
- Backend tests: 322 passed, 16 skipped; 35 setup errors do moi truong Windows khong tao duoc `pytest` temp directory, khong phai loi assertion logic trong test.
- Vite build canh bao chunk `vendor-recharts` lon khoang 576 kB sau minify.

## 3. Rui ro va khoang trong lon

### 3.1 Bao mat va phan quyen

Hien chua thay co login, SSO/OIDC, JWT session, RBAC/ABAC, row-level security, tenant/business-unit scoping hay audit trail cap user. Rate limit hien co nhung mac dinh tat va chi theo session/IP.

Tac dong: khong du dieu kien dua vao du lieu tai chinh/ke toan that, du lieu du an nhay cam, hoac trien khai rong.

Bat buoc truoc pilot: SSO hoac login noi bo, role matrix, query permission policy, audit log theo user, va masking/denylist voi truong nhay cam.

### 3.2 Du lieu va KPI

Hien schema va seed data dang la demo. KPI da co cong thuc mau: revenue, cost, profit, margin, billing_gap, contract_progress, earned_value, SPI, procurement_value, manpower, asset utilization.

Rui ro: cong thuc KPI chua duoc owner nghiep vu ky duyet; mapping sang ERP/accounting/project systems that chua co data contract; SQLite khong phu hop production multi-user/large data.

Bat buoc truoc pilot: financial data mart toi thieu cho AR/AP/revenue/cost/project/contract/customer; data dictionary; reconciliation voi bao cao chuan; golden query suite duoc Tai chinh ke toan chap nhan.

### 3.3 Do tin cay cua SQL/LLM

Nen tang da co guardrails tot: chi SELECT/WITH, block DDL/DML, allowlist tables, validate columns, timeout, limit row, retry khi schema mismatch. Tuy nhien van can danh gia hallucination trong dieu kien du lieu that va cau hoi mo.

Bat buoc truoc pilot: eval suite theo golden questions, threshold pass rate, log false positive/false negative, approval policy cho insight/action recommendation.

### 3.4 Van hanh production

Production checklist hien yeu cau Redis, JSONL trace, persistent DB, CORS production va reverse proxy HTTPS. Chua thay health/readiness depth, metrics endpoint chuan, centralized log shipping, alerting, backup/restore, container/IaC, secret management, CI/CD gate hoan chinh.

Bat buoc truoc pilot: docker/container deployment, env separation, secret vault, logging/metrics, backup, CI pipeline build/test, release rollback.

### 3.5 UX demo va adoption

UI da du dung cho demo chat-to-data, nhung can polish cho lan trinh dien voi lanh dao: bo cau hoi mau theo persona, trang thai loading ro hon, ngon ngu Viet chuan tren moi man hinh, export bao cao dep, va dashboard KPI tai chinh mac dinh.

Bat buoc truoc demo: demo script 15-20 phut, dataset on dinh, 10-15 cau hoi mau da test, fallback plan khi LLM/API cham.

## 4. Roadmap theo phase

### Phase 0 - Dong goi demo dieu hanh (1-2 tuan)

Muc tieu: co ban demo on dinh, thuyet phuc, khong can du lieu that.

Cong viec:

- Chot narrative: "Hoi dap du lieu Tai chinh - Du an - Hop dong bang ngon ngu tu nhien".
- Chuan hoa 10-15 demo questions:
  - Top khach hang theo doanh thu.
  - Top du an theo loi nhuan.
  - Hop dong co billing gap cao.
  - Xu huong doanh thu theo thang/quy.
  - So sanh doanh thu, chi phi, loi nhuan theo business unit.
  - Follow-up: "cac du an nay thuoc khach hang nao", "nhom nay co rui ro cong no nao".
- Sua/kiem tra copy UI tieng Viet tren browser thuc te.
- Tao dashboard first-screen cho Tai chinh ke toan: revenue, cost, profit, margin, AR/billing gap.
- Chay smoke script truoc demo va luu ket qua.
- Chuan bi fallback data/static answers neu OpenAI/API bi cham.

Tieu chi hoan thanh:

- Frontend build va tests pass.
- Backend tests khong bi loi moi truong trong CI.
- Demo script chay 2 lan lien tiep khong loi.
- Moi cau hoi demo co expected SQL/expected insight.

### Phase 1 - Pilot Tai chinh ke toan (3-6 tuan)

Muc tieu: pilot voi nguoi dung F&A, du lieu that co gioi han, pham vi nghiep vu ro.

Pham vi nghiep vu de xuat:

- Revenue, cost, profit, margin theo project/customer/business unit.
- Billing progress, billing gap, invoice aging/cong no phai thu neu co du lieu.
- Drill-down customer -> contract -> project.
- Export/print bao cao cho ket qua truy van.

Cong viec ky thuat:

- Thay SQLite demo bang read-only finance data mart hoac replica.
- Dinh nghia data contract: bang, cot, KPI, grain, refresh SLA, owner.
- Them authentication/SSO toi thieu va user audit.
- Them RBAC theo role: Finance Viewer, Finance Analyst, Admin.
- Them policy kiem soat truy van: user nao duoc xem business unit/project/customer nao.
- Tang eval: toi thieu 50 golden questions F&A, pass rate muc tieu >= 90% voi deterministic/approved SQL.
- Tao feedback loop trong UI: dung/sai, ly do sai, yeu cau them KPI.
- Cai dat monitoring: latency, error rate, LLM cost, query failure, correction attempts.

Tieu chi pilot:

- 10-20 nguoi dung F&A.
- 4-6 tuan su dung.
- >= 80% cau hoi trong pham vi pilot duoc tra loi dung/chap nhan.
- Khong co leakage du lieu ngoai phan quyen.
- Bao cao reconciliation sai lech trong nguong da ky voi F&A.

### Phase 2 - Mo rong sang cac ban du an (6-10 tuan sau pilot)

Muc tieu: bo sung domain du an/PMO/Procurement/Assets tren cung nen tang.

Pham vi mo rong:

- PMO/Project Controls: progress, delay, EV, SPI, planned vs actual.
- Procurement: PO value, vendor, contract, delivery/status.
- Asset/Marine/Ops: utilization, downtime, operating cost.
- Manpower: man-days, role, allocation theo project.

Cong viec:

- Bo sung data mart theo domain va owner tung dataset.
- Mo rong metadata registry bang domain ontology chinh thuc.
- Golden questions rieng cho tung phong ban, toi thieu 30-50 cau/domain.
- Them role va row-level scopes theo don vi/du an.
- Them dashboard templates theo persona: CFO, PMO, Procurement, Asset Manager.
- Training champions tai tung ban.

Tieu chi:

- Moi domain co data owner, KPI owner, va UAT sign-off.
- Pass rate eval tung domain >= 85-90%.
- Dashboard va chat flow dap ung 5-7 workflow lap lai hang tuan.

### Phase 3 - Trien khai toan Tong cong ty PTSC (3-6 thang)

Muc tieu: enterprise rollout co quan tri, bao mat, van hanh va support.

Cong viec kien truc:

- Chuyen sang deployment enterprise: container, CI/CD, blue-green/rollback.
- Ket noi identity PTSC: SSO/OIDC/AD, group-to-role mapping.
- Data governance: catalog, lineage, data quality checks, retention, masking.
- Multi-environment: dev, test, staging, production.
- Centralized observability: logs, traces, metrics, alerts, cost dashboards.
- Model governance: prompt/version registry, eval gate, approval workflow cho thay doi KPI.
- DR/backup: RPO/RTO, restore drill.

Cong viec adoption:

- Operating model: product owner, technical owner, data owners, support L1/L2.
- Training theo persona va video huong dan.
- Change management: danh sach use cases uu tien, KPI adoption, survey.
- Quy trinh tiep nhan yeu cau KPI/bang moi/cau hoi moi.

Tieu chi production enterprise:

- Security sign-off.
- Data owner sign-off cho tung domain.
- Uptime/SLA duoc thong nhat.
- Audit log day du theo user/session/query/result.
- Chi phi LLM va ha tang nam trong budget.

## 5. Backlog uu tien

### P0 - Truoc demo

- Sua moi truong pytest temp/cache tren Windows/CI de backend suite chay sach.
- Chuan bi demo questions, expected outputs, va smoke checklist.
- Polish UI text/loading/error/export cho demo.
- Chot dataset demo khong thay doi trong ngay demo.

### P1 - Truoc pilot F&A

- Authentication va audit trail.
- RBAC/row-level policy.
- Read-only connector toi data mart F&A.
- KPI dictionary va reconciliation.
- Golden eval F&A va dashboard pilot.
- Log shipping/monitoring/cost tracking.

### P2 - Sau pilot, truoc mo rong domain

- Domain data contracts cho PMO, Procurement, Asset, Manpower.
- Ontology/metadata governance.
- Feedback workflow va admin screen quan ly KPI/questions.
- ManualChunks/code splitting cho frontend Recharts.
- Hardening Redis/trace/log retention.

### P3 - Toan PTSC

- SSO enterprise, DLP/masking nang cao.
- CI/CD va IaC day du.
- DR/backup/restore drill.
- Model/prompt governance va release approval.
- Support process va adoption reporting.

## 6. Ghi chu nghiep vu cho pilot Tai chinh ke toan

Nen bat dau voi pham vi hep nhung co gia tri cao:

- Cong no/billing gap theo khach hang, hop dong, du an.
- Doanh thu/chi phi/loi nhuan/margin theo thang/quy.
- Drill-down tu tong quan den du an/hop dong.
- Giai thich SQL va nguon du lieu de F&A tin tuong.

Khong nen bat dau bang:

- Forecast tai chinh tu do neu chua co model validation.
- Action recommendation co tinh quyet dinh neu chua co approval workflow.
- Truy van tren du lieu nhay cam ca nhan/luong/nhan su neu chua co masking va RBAC.

Can co 3 vai tro tham gia pilot:

- Business owner F&A: ky KPI va nghiem thu cau tra loi.
- Data owner: dam bao mapping nguon, refresh, chat luong du lieu.
- Product/technical owner: xu ly loi, eval, release va support.

## 7. Ghi chu ky thuat

- Giu deterministic SQL la duong mac dinh cho KPI chuan; chi dung LLM cho cau hoi hard reasoning hoac ngoai template.
- Moi KPI production phai co owner, cong thuc, grain, source table, reconciliation report va golden tests.
- Tat ca truy van production nen chay read-only, co timeout, row limit, audit, va explain/debug trace.
- Khong log prompt/result co PII hoac du lieu nhay cam neu chua co masking/retention policy.
- Redis nen la bat buoc cho pilot neu can memory nhieu instance.
- SQLite chi nen dung demo/local; pilot/production can database/data warehouse/read replica.

## 8. Quyet dinh can chot voi PTSC

- He thong nguon F&A pilot la gi: ERP, accounting DB, DWH, Excel controlled export, hay read replica.
- KPI nao la source of truth cho F&A pilot.
- Ai duoc xem du lieu theo customer/project/business unit.
- Lich refresh du lieu: near real-time, hang ngay, hay hang tuan.
- Co cho phep LLM sinh SQL truc tiep tren du lieu production khong, hay chi cho template/approved SQL.
- Quy trinh phe duyet insight/action recommendation.
- SLA ho tro pilot va nguong thanh cong de mo rong.
