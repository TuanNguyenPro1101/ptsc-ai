# ORCA — End-to-End Pipeline

> Tài liệu này mô tả toàn bộ luồng xử lý của ORCA từ khi nhận request tới khi trả response, dựa trên đọc trực tiếp source code (`ptsc-chat-data/backend/`). Không có suy đoán.

---

## Mục lục

1. [Tổng quan kiến trúc](#1-tổng-quan-kiến-trúc)
2. [Data Model — Schema & Metric Registry](#2-data-model--schema--metric-registry)
3. [API Layer — Endpoints](#3-api-layer--endpoints)
4. [Pipeline chính: `/api/query` và `/api/query/stream`](#4-pipeline-chính-apiquery-và-apiquerystream)
   - 4.1 [Bước 0: Rate Limit & Trace](#41-bước-0-rate-limit--trace)
   - 4.2 [Bước 1: Intent Classification](#42-bước-1-intent-classification)
   - 4.3 [Bước 2: Conversation Context Resolution](#43-bước-2-conversation-context-resolution)
   - 4.4 [Bước 3: SQL Pipeline — `run_pipeline()`](#44-bước-3-sql-pipeline--run_pipeline)
   - 4.5 [Bước 4: Post-processing — Insight & Charts](#45-bước-4-post-processing--insight--charts)
   - 4.6 [Bước 5: Response Assembly & Logging](#46-bước-5-response-assembly--logging)
5. [SQL Pipeline Chi Tiết](#5-sql-pipeline-chi-tiết)
   - 5.1 [Cache Check](#51-cache-check)
   - 5.2 [Entity Resolution — MDM](#52-entity-resolution--mdm)
   - 5.3 [Query Planner](#53-query-planner)
   - 5.4 [SQL Generation](#54-sql-generation)
   - 5.5 [SQL Validation](#55-sql-validation)
   - 5.6 [SQL Execution](#56-sql-execution)
   - 5.7 [Plan Validation & Correction Loop](#57-plan-validation--correction-loop)
   - 5.8 [Result Enrichment](#58-result-enrichment)
6. [Conversation Context & Multi-Turn](#6-conversation-context--multi-turn)
7. [LLM Layer](#7-llm-layer)
8. [Observability](#8-observability)
9. [Streaming Mode — SSE](#9-streaming-mode--sse)
10. [Config Flags Quan Trọng](#10-config-flags-quan-trọng)
11. [Sơ đồ luồng tóm tắt](#11-sơ-đồ-luồng-tóm-tắt)
12. [Nhận xét & Rủi ro](#12-nhận-xét--rủi-ro)

---

## 1. Tổng quan kiến trúc

```
Frontend (React/Vite :5173)
        │  POST /api/query  (JSON)
        │  POST /api/query/stream  (SSE)
        ▼
FastAPI Backend (:8010)
  ├── request_intent.py   — phân loại câu hỏi
  ├── conversation_store  — quản lý session context (in-memory | Redis)
  ├── sql_engine.py       — pipeline chính (planner → SQL gen → exec → validate)
  │     ├── planner.py          — heuristic + LLM query plan
  │     ├── metadata_registry.py — entity/metric registry + QueryCompiler
  │     ├── semantic.py          — schema DDL, KPI defs, allowed tables
  │     ├── mdm.py               — entity resolution (alias + fuzzy)
  │     └── llm.py               — OpenAI calls (SQL gen, structured output)
  ├── insight.py          — insight text + chart config (LLM + deterministic fallback)
  ├── cache.py            — DiskCache (query cache + named cache)
  ├── observability.py    — tracing, token counting, cost estimation
  └── units.py            — định dạng đơn vị số (VND, %, count)

Database
  ├── SQLite (local dev): ptsc_demo.db
  └── PostgreSQL (prod): Railway, per-tenant theo orgs.industry
```

**Tech stack tóm tắt:**
- Backend: Python / FastAPI / aiosqlite / pydantic-settings
- LLM: OpenAI (function calling + chat completion) — `gpt-5.4-mini` / `gpt-5.4-nano`
- Cache: DiskCache (local disk)
- Session store: in-memory (dev) / Redis (prod)
- Trace store: in-memory (dev) / JSONL (prod)

---

## 2. Data Model — Schema & Metric Registry

### Dimensional model (Star Schema)

| Dimension | Bảng | Label field | ID field |
|---|---|---|---|
| Business Unit | `dim_business_unit` | `unit_name` | `business_unit_id` |
| Customer | `dim_customer` | `customer_name` | `customer_id` |
| Service Type | `dim_service_type` | `service_name` | `service_type_id` |
| Employee | `dim_employee` | `full_name` | `employee_id` |
| Vendor | `dim_vendor` | `vendor_name` | `vendor_id` |
| Asset | `dim_asset` | `asset_name` | `asset_id` |
| Project | `dim_project` | `project_name` | `project_id` |
| Contract | `dim_contract` | `contract_name` | `contract_id` |
| Work Package | `dim_work_package` | `work_package_name` | `work_package_id` |

| Fact | Bảng | Grain |
|---|---|---|
| Project Finance | `fact_project_finance` | project × date |
| Contract Billing | `fact_contract_billing` | contract × billing_date |
| Work Progress | `fact_work_progress` | work_package × period_month |
| Purchase Order | `fact_purchase_order` | PO × vendor |
| Manpower | `fact_manpower` | project × employee × period_month |
| Asset Utilization | `fact_asset_utilization` | asset × project × period_month |

**Join chính:** `dim_contract` là hub trung tâm — kết nối project ↔ customer ↔ service_type ↔ vendor (qua PO) ↔ work_package.

### KPI / Metric Registry (`metadata_registry.py`)

`MetadataRegistry` tổng hợp toàn bộ entity specs + metric specs + join graph. `QueryCompiler` dùng Dijkstra để tìm shortest join path giữa các bảng, tránh fan-out khi join nhiều fact tables.

**21 metrics đã đăng ký:** revenue, cost, profit, billing_gap, contract_progress, earned_value, spi, work_progress, procurement_value, total_man_days, asset_utilization_rate, asset_downtime_hours, operating_cost, contract_risk_score, project_risk_score, customer_revenue_risk_score, currency_usd_exposure, fx_impact_5pct, billed_value, …

---

## 3. API Layer — Endpoints

| Method | Path | Mô tả |
|---|---|---|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/suggestions` | Câu hỏi gợi ý (từ query log) |
| `POST` | `/api/query` | Query đồng bộ → `QueryResponse` JSON |
| `POST` | `/api/query/stream` | Query streaming → SSE events |
| `POST` | `/api/tasks` | Tạo task (stub) |
| `GET` | `/api/logs` | Query log + eval summary |
| `POST` | `/api/evals/run` | Chạy eval suite |
| `GET/POST/PATCH/DELETE` | `/api/sessions/*` | CRUD chat sessions (SQLite) |

**Request schema `QueryRequest`:**
```json
{ "question": "string (1-500 chars)", "session_id": "string (alphanum, 1-100 chars)" }
```

---

## 4. Pipeline chính: `/api/query` và `/api/query/stream`

### 4.1 Bước 0: Rate Limit & Trace

```
_check_rate_limit(req, client_host)
  → sliding window per session_id hoặc IP
  → 429 nếu vượt RATE_LIMIT_MAX_REQUESTS trong RATE_LIMIT_WINDOW_SECONDS

begin_trace(question, session_id)  → trace_id (UUID hex)
activate_trace(trace_id)           → contextvars token (thread-safe)
```

### 4.2 Bước 1: Intent Classification

```python
request_intent = classify_request_intent(question)
```

**Ba loại intent:**

| Intent | Điều kiện | Xử lý |
|---|---|---|
| `analytics_query` | Default / có analytics keywords | Tiếp tục pipeline |
| `greeting_or_help` | Match GREETING_HELP_PATTERN và không có analytics keywords | Trả capability menu trực tiếp |
| `out_of_scope` | Match OUT_OF_SCOPE / FINANCIAL_ADVICE patterns | Trả thông báo từ chối |

Nếu không phải `analytics_query` → `build_direct_response()` → trả response ngay, **không** chạy SQL pipeline.

### 4.3 Bước 2: Conversation Context Resolution

```python
followup_context = session_context_store.get_followup_context(session_id, question)
```

**Logic:**
1. Detect `FOLLOWUP_MARKERS` (từ như "những ... này", "đã nêu", "trên") → `looks_followup`
2. Detect `REFINEMENT_MARKERS` (top N, limit, năm gần nhất, …) → `looks_refinement`
3. Nếu topic reset (bỏ qua nhóm trên, toàn bộ dữ liệu, …) → xóa context
4. Detect `source_entity_type` + `target_entity_type` từ question
5. Resolve `resolved_reference` từ session history:
   - `source_scope`: phạm vi filter (entity set từ turn trước)
   - `anchor_scope`: cohort gốc
   - `operation`: `relationship_lookup` | `detail_lookup` | `summary_lookup`
6. Nếu ambiguous (confidence < threshold hoặc gap < gap_threshold) → trả HTTP 409 với clarification prompt

Output `followup_context` dict chứa:
```
previous_question, previous_sql, previous_columns, previous_planner,
focus_dimension, focus_values, resolved_reference, ambiguity, ...
```

### 4.4 Bước 3: SQL Pipeline — `run_pipeline()`

Xem chi tiết ở [Mục 5](#5-sql-pipeline-chi-tiết). Được bọc `asyncio.wait_for(timeout=SQL_PIPELINE_TIMEOUT_SECONDS)`.

### 4.5 Bước 4: Post-processing — Insight & Charts

Chạy song song với `asyncio.gather()`, timeout = `STREAM_POSTPROCESS_TIMEOUT_SECONDS`:

```python
insight, charts = await asyncio.gather(
    generate_insight_payload(...),
    generate_chart_configs(...)
)
```

**Insight pipeline (`insight.py`):**
1. Kiểm tra named cache (`cache.py` → DiskCache namespace `"insight"`)
2. Nếu cache miss → gọi LLM (`generate_insight`) với `INSIGHT_SYSTEM_PROMPT`
3. Sanitize output: replace snake_case field names → tên nghiệp vụ tiếng Việt
4. Fallback deterministic nếu LLM fail: `build_deterministic_insight_payload()`

**Chart pipeline (`insight.py`):**
1. Kiểm tra named cache (namespace `"charts"`)
2. Gọi `generate_structured_output(model_type=ChartSelection)` — function calling
3. `_sanitize_chart()` validate x_key/y_keys có trong columns, giới hạn 4 charts
4. Fallback deterministic: `_fallback_chart_configs()` → bar/line/pie/area dựa trên data shape

**Unit metadata (`units.py`):**
```python
unit_metadata = build_unit_metadata(rows, columns)
```
Phân loại mỗi column → `currency_vnd` / `ratio` / `count` → format display string (tỷ/triệu đồng, %, số nguyên).

### 4.6 Bước 5: Response Assembly & Logging

```python
response = QueryResponse(
    question, sql, columns, column_labels,
    rows, charts, chart_config,
    entity_resolutions, cached, latency_ms,
    insight, query_mode, planner,
    observability, debug_metadata,
    request_intent, unit_metadata
)
session_context_store.record_turn(...)   # cập nhật session memory
_append_query_log(...)                   # ghi vào query_log.jsonl
_emit_runtime_alerts(...)               # warn nếu correction_attempts > 1
finalize_trace(trace_id, latency_ms)    # lưu trace vào TRACE_STORE
```

`debug_metadata` (`_build_debug_metadata()`) chứa `answer_scope`, `source_scope`, `anchor_scope`, `lineage`, `filter_applied` — dùng để debug follow-up context.

---

## 5. SQL Pipeline Chi Tiết

Entry point: `sql_engine.run_pipeline(question, db_path, conversation_context)`

### 5.1 Cache Check

```python
cache_meta = {
    "pipeline_cache_version": "demo_sql_v5",
    "primary_intent": ...,
    "heuristic_profile": ...,
    "planner_rationale": ...,
    "followup": bool(conversation_context),
}
cached = get_query_cache(question, cache_meta=cache_meta)
```

Cache key = `SHA256(CACHE_KEY_VERSION + question + cache_meta)`. Cache chỉ dùng khi `conversation_context is None` (câu hỏi độc lập).

**`CACHE_KEY_VERSION`** hiện tại: `"sql-v9-fc-heuristic-labels"` — bump khi thay đổi planner/SQL logic.

### 5.2 Entity Resolution — MDM

```python
# 1. Full-question alias lookup
if normalized_question in ENTITY_ALIASES:
    add_entity(EntityResolution(resolution_method="alias", confidence=1.0, ...))

# 2. N-gram fuzzy matching (3/2/1-gram)
for phrase in build_ngrams(tokens, max_n=3):
    add_entity(await mdm_resolver.resolve_entity(phrase))
```

`mdm_resolver.resolve_entity()` dùng `rapidfuzz` để match với danh sách project/customer/contract/asset đã load từ DB khi startup. Threshold fuzzy: **75%**.

Trước khi gửi vào LLM prompt: lọc chỉ giữ entity có confidence ≥ 0.86, `len(raw_input) >= 4`, và raw_input xuất hiện trong question.

### 5.3 Query Planner

```python
planner = await build_query_plan(question, primary_intent, conversation_context)
```

**Hai tầng:**

**Tầng 1 — Heuristic planner (`heuristic_plan()`):**
- Detect intent bằng regex patterns (9 loại: customer, project, contract, asset, vendor, work_package, employee, business_unit, service_type, generic)
- Detect mode: ranking / comparison / trend / risk / breakdown / generic
- Detect KPIs từ keyword patterns (20+ KPIs)
- Detect time grain: month / quarter / year / none
- Detect limit (top N, limit N, cardinal N)
- Kiểm tra demo script Q1-Q9: nếu match → trả hardcoded `QueryPlan` với `rationale = "heuristic-demo-qN"`
- Kiểm tra refinement followup (chỉ thay limit/time grain, giữ plan cũ)
- `_sanitize_plan()` → normalize, validate, apply `DETERMINISTIC_PROFILE_REGISTRY`

**Tầng 2 — LLM planner (chỉ khi heuristic confidence ≤ 0.9):**
```python
planned = await generate_structured_output(
    kind="planner",
    model_type=QueryPlan,
    force_mode="saving",  # luôn dùng saving model cho planner
    ...
)
```
Sau đó merge KPIs với fallback heuristic, apply refinement/resolved_reference.

**`QueryPlan` schema:**
```python
intent: business_unit|customer|project|contract|... (9 + generic)
query_mode: ranking|comparison|trend|risk|breakdown|generic
strategy: deterministic|llm
complexity: low|medium|hard
detail_level: summary|detail
dimensions: list[str]
kpis: list[str] (max 3)
ranking_metric: str
requested_fields: list[str]
coverage_profile: list[str]
time_grain: month|quarter|year|none
limit: int (1-100)
hard_reasoning: bool
rationale: str
```

**`COMPILER_FIRST_INTENTS`** (luôn route deterministic): `vendor`, `asset`, `work_package`, `employee`, `business_unit`, `service_type`.

### 5.4 SQL Generation

**Nhánh A — Deterministic (`build_deterministic_sql()`):**

Ưu tiên theo thứ tự:
1. Demo script overrides (Q2-Q9): hardcoded SQL phức tạp (CTE + multiple joins)
2. `relationship_lookup`: `QUERY_COMPILER.compile_relationship_lookup()` — Dijkstra join path
3. Business unit comparison template
4. `COMPILER_FIRST_INTENTS`: `QUERY_COMPILER.compile_metric_query()` → auto join network
5. Customer billing risk template (Q3 pattern)
6. Specific metric templates: billing_gap, contract_progress, customer ranking, contract breakdown, project detail, asset, EV/SPI, manpower
7. Generic finance templates: ranking, risk, cost spike, trend/comparison

Sau đó: `_apply_compiler_temporal_filter()` — inject WHERE clause cho time grain nếu có.

**Nhánh B — LLM (`generate_sql()`):**
```python
sql = await generate_sql(SQL_SYSTEM_PROMPT, user_payload_json)
```

`SQL_SYSTEM_PROMPT` chứa: schema DDL đầy đủ, KPI definitions, entity mapping rules, conversation context rules, planner adherence rules. Model tự chọn saving/standard dựa trên complexity.

`user_payload` gửi lên LLM gồm: question, planner.model_dump(), required_limit, required_columns, required_tables, conversation_context, resolved_entities, previous_sql/columns.

### 5.5 SQL Validation

```python
sql = validate_sql_or_raise(sql)
```

Kiểm tra:
- Không rỗng
- Chỉ SELECT/WITH
- Không có comments (`--`, `/*`)
- Không có DML/DDL forbidden tokens
- Chỉ dùng bảng trong `ALLOWED_TABLES` (+ CTE aliases)
- Column references hợp lệ theo `SCHEMA_COLUMNS`
- LIMIT ≤ `MAX_RESULT_ROWS` (tự inject nếu thiếu)

### 5.6 SQL Execution

```python
rows, columns = await _execute_sql_query(db_path, sql)
```

- Dùng `aiosqlite` async
- Read-only mode: URI `file:...?mode=ro`
- Progress handler: interrupt nếu vượt `SQL_TIMEOUT_SECONDS`
- Xử lý lỗi: `OperationalError` → `ValueError("SQL không tương thích schema")`; `TimeoutError` → trigger correction

### 5.7 Plan Validation & Correction Loop

Sau khi execute, validate kết quả với plan:

```python
plan_violations = _validate_sql_result_against_plan(sql, columns, planner, conversation_context)
```

Kiểm tra: required tables có trong SQL; LIMIT đúng; required columns có trong output; metric alias có trong columns; ORDER BY phù hợp với query_mode; time column nếu time_grain ≠ none.

**Correction chain (tối đa 1 lần mỗi loại):**

| Lỗi | Trigger | Hành động |
|---|---|---|
| `planner_intent_mismatch` | SQL không dùng bảng đúng với intent | Regenerate với hint |
| `intent_mismatch` | SQL không match primary intent | Regenerate |
| `followup_context_mismatch` | SQL không filter đúng focus_values | Regenerate với violation hint |
| `schema_mismatch` | `OperationalError` từ SQLite | Regenerate với error message |
| `sql_timeout` | SQLite timeout | Regenerate với hint về index/limit |
| `planner_profile_violation` | Thiếu cột/bảng/metric | Regenerate với danh sách violations |

Mỗi correction lần regenerate đều gửi lại `user_payload` với `previous_sql` + `violation` mô tả lỗi cụ thể.

### 5.8 Result Enrichment

```python
rows = await _enrich_rows_with_memory_ids(db_path, rows, columns)
```

Lookup ID fields không có trong kết quả: nếu `customer_name` có trong columns nhưng `customer_id` không có → query `dim_customer` để join và thêm `customer_id` vào từng row. Dùng cho frontend navigation.

```python
display_entities = _filter_entities_for_output(entities, question, sql, rows)
```

Lọc entity resolutions: chỉ giữ entity có confidence ≥ 0.86, xuất hiện trong SQL hoặc trong row values, tối đa 3.

---

## 6. Conversation Context & Multi-Turn

### Session Store

- **in-memory** (dev): `InMemoryConversationStateStore` (alias `SessionContextStore`)
- **Redis** (prod): `RedisConversationStateStore` — serialize/deserialize JSON per session, TTL = `SESSION_TTL_SECONDS`

### Turn Memory

Mỗi turn được ghi:
```python
{
    "turn_id": "turn_N",
    "question": "...",
    "sql": "...",
    "columns": [...],
    "rows": [...],  # tối đa max_rows=100
    "planner": {...},
    "entity_sets": [...]  # mỗi loại entity xuất hiện trong rows
}
```

**Session giữ tối đa 6 turns** (rolling deque). Mỗi turn tạo entity_sets từ rows — scan tất cả 9 entity types.

### Entity Set & Scope Stack

- `_active_focus_stack`: stack lịch sử entity focus
- `_scope_stack`: stack các scope đã push (dùng cho backtrack)
- `_current_focus`: entity focus hiện tại
- `_root_anchor`: entity focus của turn đầu tiên (non-followup)

### Ambiguity Detection

Khi có nhiều candidates cùng score gần nhau:
```python
needs_clarification = (
    top_confidence < AMBIGUITY_CLARIFY_CONFIDENCE_THRESHOLD  # default 0.88
    or confidence_gap < AMBIGUITY_CONFIDENCE_GAP_THRESHOLD   # default 0.12
)
```
Nếu `requires_clarification = True` → raise HTTP 409 với clarification prompt.

---

## 7. LLM Layer

File: `llm.py`. Tất cả LLM calls đều đi qua đây.

### Model Selection

```python
SAVING_MODEL = "gpt-5.4-nano-2026-03-17"   # ~6x rẻ hơn
MODEL = "gpt-5.4-mini-2026-03-17"           # standard
```

Auto-selection logic:
- `force_mode="saving"` → dùng `SAVING_MODEL` (planner, SQL pipeline luôn dùng saving)
- `force_mode="standard"` → dùng `MODEL`
- Auto: COMPLEX_QUERY_PATTERN match → standard; SIMPLE_QUERY_PATTERN + ≤12 tokens → saving; ≤6 tokens → saving; else → standard

### API Call Types

| Function | Dùng cho | Format |
|---|---|---|
| `generate_sql()` | Sinh SQL | Chat completion, response là raw text |
| `generate_structured_output()` | Planner, Chart selection | Function calling với JSON schema |
| `generate_insight()` | Insight text | Chat completion, response là JSON string |

Tất cả log vào `LLM_LOG_FILE` (jsonl) với system_prompt (truncated), user_prompt, response, usage, duration_ms.

---

## 8. Observability

File: `observability.py`. Context-variable based (thread-safe per async task).

### Trace Lifecycle

```
begin_trace()        → tạo trace_id, init stage buckets
activate_trace()     → set TRACE_ID contextvar
record_stage_latency()  → từ sql_engine/insight
record_llm_usage()   → từ llm.py sau mỗi API call
finalize_trace()     → serialize → append_recent → abort
reset_trace()        → clear contextvar
```

### Stage Metrics

Mỗi stage track: `latency_ms`, `input_tokens`, `cached_input_tokens`, `output_tokens`, `total_tokens`, `estimated_cost_usd`, `llm_calls`, `models`.

**Stages:** `llm_planner`, `llm_sql`, `llm_insight`, `llm_charts`, `sql_pipeline`, `insight`, `charts`.

### Cost Estimation

Per-model pricing table (per 1M tokens):

| Model | Input | Cached Input | Output |
|---|---|---|---|
| gpt-5.4-mini | $0.75 | $0.075 | $4.50 |
| gpt-5.4-nano | $0.20 | $0.020 | $1.25 |

---

## 9. Streaming Mode — SSE

`POST /api/query/stream` trả `StreamingResponse` với `media_type="text/event-stream"`.

**Event sequence:**

```
data: {"event": "request_intent", "data": {...}}

# Nếu analytics_query:
data: {"event": "table", "data": {sql, columns, rows, query_mode, planner, ...}}
data: {"event": "insight", "data": {insight}}
data: {"event": "charts", "data": {charts, chart_config}}
data: {"event": "done", "data": {response: QueryResponse}}

# Nếu direct response:
data: {"event": "message", "data": {message}}
data: {"event": "done", "data": {response: QueryResponse}}

# Nếu lỗi:
data: {"event": "error", "data": {status_code, detail}}
```

Frontend nhận `table` event đầu tiên → render ngay dữ liệu dạng bảng, không chờ insight/charts. `insight` và `charts` đến sau khi LLM xử lý xong (async).

---

## 10. Config Flags Quan Trọng

| Flag | Default | Tác dụng |
|---|---|---|
| `OPENAI_API_KEY` | (required) | OpenAI API key |
| `MODEL` | `gpt-5.4-mini-2026-03-17` | Standard model |
| `SAVING_MODEL` | `gpt-5.4-nano-2026-03-17` | Saving model (planner + SQL) |
| `CACHE_KEY_VERSION` | `"sql-v9-fc-heuristic-labels"` | **Phải bump khi sửa planner/SQL logic** |
| `DB_PATH` | `./ptsc_demo.db` | SQLite path (local) |
| `SQL_TIMEOUT_SECONDS` | `30.0` | Timeout per SQL execution |
| `SQL_PIPELINE_TIMEOUT_SECONDS` | `60.0` | Timeout toàn pipeline |
| `STREAM_POSTPROCESS_TIMEOUT_SECONDS` | `45.0` | Timeout insight+charts post-process |
| `CONVERSATION_STORE` | `in_memory` | `in_memory` hoặc `redis` |
| `REDIS_URL` | `""` | Redis URL (prod) |
| `SESSION_TTL_SECONDS` | `7200` | Session TTL (2h) |
| `TRACE_STORE` | `in_memory` | `in_memory` hoặc `jsonl` |
| `PRODUCTION_MODE` | `false` | Bật: enforce Redis, no localhost CORS |
| `DEMO_SCRIPT_MODE` | `false` | Bật: force demo plan cho mọi câu hỏi |
| `ENABLE_RAG` | (không có trong codebase — flag ngoài) | Xem AGENTS.md |
| `RATE_LIMIT_ENABLED` | `false` | Rate limiting |
| `MAX_RESULT_ROWS` | `100` | Giới hạn rows trả về |

---

## 11. Sơ đồ luồng tóm tắt

```
User → POST /api/query
         │
         ├─ Rate limit check
         ├─ begin_trace()
         │
         ├─ classify_request_intent()
         │    ├─ greeting/out_of_scope → direct response → DONE
         │    └─ analytics_query → tiếp tục
         │
         ├─ session_context_store.get_followup_context()
         │    └─ 409 nếu ambiguous
         │
         └─ run_pipeline(question, db_path, followup_context)
               │
               ├─ [Cache hit?] → return cached result
               │
               ├─ MDM entity resolution (alias + rapidfuzz)
               │
               ├─ build_query_plan()
               │    ├─ heuristic_plan() [confidence > 0.9 → skip LLM]
               │    └─ LLM planner (generate_structured_output → QueryPlan)
               │
               ├─ build_deterministic_sql() hoặc generate_sql() [LLM]
               │    └─ validate_sql_or_raise()
               │
               ├─ _execute_sql_query()
               │    └─ lỗi → correction loop (tối đa 1 lần/loại)
               │
               ├─ _validate_sql_result_against_plan()
               │    └─ violations → correction loop
               │
               ├─ _enrich_rows_with_memory_ids()
               │
               └─ cache + return result
                         │
         ├─ asyncio.gather(generate_insight, generate_charts)
         │
         ├─ session_context_store.record_turn()
         ├─ finalize_trace()
         ├─ _append_query_log()
         └─ return QueryResponse
```

---

## 12. Nhận xét & Rủi ro

### Điểm mạnh

**1. Pipeline deterministic-first rõ ràng.** Với demo script Q1-Q9 và `COMPILER_FIRST_INTENTS`, phần lớn câu hỏi thường gặp không cần gọi LLM SQL — giảm latency và tăng độ ổn định.

**2. Correction loop có cấu trúc.** Mỗi loại lỗi (schema mismatch, intent mismatch, context mismatch, timeout, plan violation) được handle riêng với hint cụ thể gửi lại LLM — tốt hơn nhiều so với retry mù.

**3. Session context phong phú.** Entity set + scope stack + root anchor cho phép multi-turn follow-up phức tạp (relationship lookup, scope backtrack, refinement).

**4. Observability chi tiết.** Track per-stage latency + token + cost, contextvar-safe cho async.

**5. Schema guard nghiêm.** `validate_sql_or_raise()` + `_validate_sql_column_references()` ngăn LLM bịa bảng/cột.

---

### Rủi ro & Điểm cần chú ý

**1. Heavy-industry hardcode trong planner.**
`planner.py` chứa nhiều regex pattern, `DETERMINISTIC_PROFILE_REGISTRY`, và SQL templates được viết với assumption là heavy_industry schema (fact_project_finance, dim_contract, dim_customer). Khi deploy cho template `mechanical_manufacturing`, `real_estate_services`, `commerce_logistics` — phần lớn deterministic SQL sẽ miss và fall-through sang LLM, nhưng LLM cũng nhận SCHEMA_DDL của heavy → SQL sai. Đây là "cascade point" đã được ghi nhận trong AGENTS.md và MEMORY.md.

**2. CACHE_KEY_VERSION là điểm dễ quên.**
Bất kỳ thay đổi nào ảnh hưởng đến output SQL (planner logic, KPI definitions, SQL templates, prompt) đều phải bump `CACHE_KEY_VERSION` trong `cache.py`. Quên bump → cache stale → bug ẩn, khó reproduce.

**3. Correction loop chỉ 1 lần mỗi loại lỗi.**
Nếu LLM vẫn fail sau correction → exception. Không có retry với backoff. Với schema phức tạp hoặc câu hỏi edge case, 1 correction có thể không đủ.

**4. MDM chỉ load 4 entity types (project, customer, contract, asset).**
`mdm_resolver.load_from_db()` không load vendor, employee, work_package, business_unit, service_type. Fuzzy match cho 5 types này sẽ không hoạt động. Dùng regex intent detection thay thế.

**5. SQLite-only test suite.**
Default `pytest tests/backend` chạy SQLite. Nhiều SQL sinh ra dùng `ROUND()`, `strftime()`, `LAG()` — cú pháp có thể khác PostgreSQL prod. Lane Postgres (`pytest -m postgres`) phải chạy thủ công khi đụng SQL builders.

**6. Session store in-memory không scale.**
`InMemoryConversationStateStore` dùng `defaultdict(deque)` trong process memory. Multi-worker deployment (Gunicorn + nhiều worker) sẽ mất context giữa các request vào worker khác nhau. Phải dùng Redis cho prod.

**7. `chat_sessions` table trong cùng `ptsc_demo.db`.**
Session CRUD (lưu message history của frontend) ghi vào cùng file SQLite với data tables. iCloud sync conflict có thể corrupt file. Đã có precedent (xem AGENTS.md §5b.2).

**8. Insight/chart LLM calls không có correction.**
Khác SQL pipeline, insight và chart generation không có correction loop — lỗi → fallback deterministic ngay. Chất lượng insight phụ thuộc hoàn toàn vào LLM prompt và data quality.

**9. Rate limiting disabled by default.**
`RATE_LIMIT_ENABLED=false` — không có bảo vệ mặc định. Prod nên bật với giá trị phù hợp.

**10. `DEMO_SCRIPT_MODE` và fuzzy demo detection.**
Ngoài `DEMO_SCRIPT_MODE=true`, pipeline cũng detect demo questions bằng regex (`_is_strict_demo_script_question()`). Logic này dễ bị trigger ngoài ý muốn nếu câu hỏi thật tình cờ match pattern (ví dụ có "top 3" + "board" + "risk"). Kết quả sẽ là hardcoded SQL thay vì SQL theo data thật.

---

*Tài liệu được tạo bằng đọc trực tiếp source code. Cập nhật khi có thay đổi kiến trúc quan trọng.*
