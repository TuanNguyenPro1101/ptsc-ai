# Few-shot Corpus + Personas Spec

**Goal:** Replace empty few-shot context (currently 0 examples in `planner.py`) with a curated, retrieval-ready corpus that increases planner accuracy on real Vietnamese F&A/operations questions.

**Status:** Design draft. Not yet wired into `planner.py`.

---

## 1. Corpus organization

### 1.1 File layout

```
templates/<slug>/
├── starter_questions.json       # 6-8 marketing-friendly Q's, UI only
├── few_shot_examples.jsonl      # 25 Q→plan→SQL→narrative gold examples
├── eval_golden_set.jsonl        # 30-50 regression cases (covers all KPIs)
└── personas.yml                 # 4 personas: CFO/COO/PMO/Sales (or template-equiv)

templates/_shared/
├── few_shot_vas.jsonl           # 10 cross-template VAS examples
└── personas_shared.yml          # Shared definitions
```

### 1.2 Why three separate Q-sets

| Set | Purpose | Used by | Visibility |
|---|---|---|---|
| `starter_questions.json` | Marketing showcase in UI; impressive, simple, clearly demo-worthy | Frontend onboarding panel | Public to end user |
| `few_shot_examples.jsonl` | Inject into planner prompt at runtime via BM25/embedding retrieval | `planner.py` only | Internal |
| `eval_golden_set.jsonl` | Regression test; CI failures block merge | `tests/eval/*`, `verify_demo_*` | Internal |

**Today everything is mixed in `starter_questions.json`.** Splitting solves: marketing wants 8 polished Qs; LLM needs 25+ varied ones with SQL gold; CI wants 30-50 with expected outputs. These goals conflict — let them have separate files.

---

## 2. Few-shot example format (`few_shot_examples.jsonl`)

One JSON object per line. Fields:

```json
{
  "id": "heavy-001",
  "shape": "ranking",
  "tags": ["project", "profit", "margin", "ranking", "quarter"],
  "persona": "CFO",
  "q": "Top 5 dự án có lợi nhuận cao nhất quý 1/2026, kèm biên lợi nhuận và so sánh với kế hoạch",
  "plan": {
    "intent": "analytics_query",
    "metrics": ["profit", "margin"],
    "dim": "dim_project",
    "filters": {"period": "2026-Q1"},
    "sort": [{"metric": "profit", "order": "desc"}],
    "limit": 5,
    "compare_to": "plan"
  },
  "sql": "WITH q1_fin AS (...) SELECT p.project_name, ... LIMIT 5",
  "narrative_template": "Top 5 dự án Q1/2026 theo lợi nhuận: {row_list}. Dự án dẫn đầu là {top.project_name} với LN {top.profit:vnd}, margin {top.margin:pct}.",
  "expected_columns": ["project_name", "profit", "margin", "planned_margin", "variance_pct"],
  "expected_row_count": "<=5"
}
```

**`shape`** is the most important field — drives retrieval diversity. 8 shapes:

| Shape | Description | Sample question template |
|---|---|---|
| `ranking` | Top/bottom N entities by a metric | "Top 5 X theo Y trong Z" |
| `time_compare` | MoM/YoY/QoQ/WoW comparison | "X tháng này so với tháng trước" |
| `segmentation` | Breakdown of metric by 1-2 dims | "Doanh thu theo kênh × theo khu vực" |
| `cohort_retention` | Lifecycle / repeat / churn | "Khách hàng mua lần 2 trong 90 ngày" |
| `anomaly` | Detection of unusual values | "Dự án nào tăng chi phí >20%" |
| `multi_hop` | Reasoning chain across entities | "KH có công nợ → các HĐ của họ" |
| `document_lookup` | RAG over sample_corpus, no SQL | "Theo NĐ 10/2020 quy định gì về..." |
| `executive_summary` | Multi-metric exec briefing | "Tóm tắt tình hình tài chính tháng này" |

---

## 3. Personas spec (`personas.yml`)

```yaml
version: "1.0"
template: heavy_industry  # or commerce_logistics / real_estate_services
language: vi

personas:
  - id: cfo
    label: CFO / Giám đốc Tài chính
    focus:
      - Doanh thu, lợi nhuận, biên lợi nhuận theo dự án/đơn vị
      - Công nợ phải thu, dòng tiền
      - Tuân thủ VAS, báo cáo BCTC
    narrative_style: |
      Ngôn ngữ kế toán chính xác. Luôn cite TK VAS khi liên quan.
      Bullet point ngắn. Đề xuất action khi thấy anomaly.
    default_period: "current_month"
    default_metrics: [revenue_recognized, profit, margin, dso_aging_weighted]

  - id: coo
    label: COO / Giám đốc Vận hành
    focus:
      - Tiến độ dự án (SPI, CPI)
      - Hiệu suất đội xe / nhà thầu / vật tư
      - HSE incidents, downtime
    narrative_style: |
      Focus on operational levers. Quantify schedule/cost variance.
      Highlight what needs intervention this week.
    default_period: "current_week"
    default_metrics: [spi, cpi, on_time_delivery_rate, near_miss_count]

  - id: pmo
    label: PMO / Trưởng Ban Dự án
    focus:
      - EVM (SPI, CPI, EAC, VAC)
      - Resource utilization, change orders
      - Project risk score, milestone tracking
    narrative_style: |
      Project-level detail. Use EVM terminology natively.
      Forecast forward (EAC) more than report backward.
    default_metrics: [spi, cpi, eac, percent_complete_weighted, project_progress_vs_plan]

  - id: sales
    label: Sales / Contract Manager
    focus:
      - Backlog, pipeline, contracts ký mới
      - Customer aging, customer concentration
      - Billing realization
    narrative_style: |
      Forward-looking. Tie everything to revenue/cash.
    default_metrics: [backlog_value, contract_progress, billing_realization_rate]
```

Per template, swap personas for domain fit:

- **commerce_logistics**: CFO + COO + Head of Supply Chain + E-commerce Director
- **real_estate_services**: CFO + Sales Director + Hospitality GM + F&B Operations Director

---

## 4. Few-shot examples — heavy_industry (25 examples)

> Format below abbreviated for readability. Real JSONL would have full SQL inline. Each example shows: `[shape]` `q` → key plan fields → SQL sketch.

### Shape: `ranking` (4)

**heavy-001** `[CFO]` Top 5 dự án có lợi nhuận cao nhất quý 1/2026, kèm biên lợi nhuận và so sánh với kế hoạch.

```sql
WITH q1 AS (
  SELECT project_id, SUM(revenue) AS rev, SUM(cost) AS cost, SUM(revenue)-SUM(cost) AS profit
  FROM fact_project_finance
  WHERE date BETWEEN '2026-01-01' AND '2026-03-31'
  GROUP BY project_id
)
SELECT p.project_name, q.rev, q.profit,
       ROUND(q.profit / NULLIF(q.rev, 0), 4) AS margin,
       p.planned_progress AS planned_margin_ref
FROM q1 q JOIN dim_project p ON q.project_id = p.project_id
ORDER BY q.profit DESC LIMIT 5;
```

**heavy-002** `[Sales]` Top 10 khách hàng theo doanh thu YTD 2026.

**heavy-003** `[PMO]` 5 dự án có CPI thấp nhất tháng trước — đang chi vượt budget bao nhiêu?

**heavy-004** `[CFO]` 10 hợp đồng có số dư công nợ phải thu lớn nhất, kèm số ngày quá hạn.

### Shape: `time_compare` (3)

**heavy-005** `[CFO]` So sánh doanh thu tháng này với tháng trước và cùng kỳ năm ngoái — chênh lệch %?

```sql
WITH periods AS (
  SELECT
    SUM(CASE WHEN date >= date('now','start of month') THEN revenue END) AS curr,
    SUM(CASE WHEN date >= date('now','start of month','-1 month')
              AND date <  date('now','start of month') THEN revenue END) AS prev,
    SUM(CASE WHEN date >= date('now','start of month','-12 months')
              AND date <  date('now','start of month','-11 months') THEN revenue END) AS yoy
  FROM fact_project_finance
)
SELECT curr, prev, yoy,
       ROUND((curr-prev)*1.0/NULLIF(prev,0), 4) AS mom_pct,
       ROUND((curr-yoy)*1.0/NULLIF(yoy,0), 4) AS yoy_pct
FROM periods;
```

**heavy-006** `[COO]` Tiến độ SPI tháng này vs tháng trước — đang cải thiện hay tệ đi?

**heavy-007** `[CFO]` Chi phí Q1 năm nay so với Q1 năm ngoái, breakdown theo loại chi phí (TK 632 vs 641 vs 642).

### Shape: `segmentation` (3)

**heavy-008** `[CFO]` Doanh thu theo đơn vị kinh doanh × theo loại dự án (EPC vs O&M vs Consulting) năm 2026 YTD.

**heavy-009** `[COO]` Utilization rate của các tài sản (rig, vessel) theo tháng, breakdown theo BU.

**heavy-010** `[Sales]` Backlog hiện tại breakdown theo customer industry segment × theo currency exposure.

### Shape: `cohort_retention` (3)

**heavy-011** `[Sales]` Khách hàng nào đã ký hợp đồng lần đầu năm 2023 và còn active trong 2026 — repeat rate là bao nhiêu?

**heavy-012** `[CFO]` Customer churn: KH nào có doanh thu năm 2025 nhưng zero năm 2026 YTD?

**heavy-013** `[Sales]` Lifetime value top 10 KH — doanh thu cumulative từ HĐ đầu tiên.

### Shape: `anomaly` (3)

**heavy-014** `[COO]` Dự án nào có chi phí tháng này vượt >20% so với trung bình 3 tháng gần nhất?

```sql
WITH monthly AS (
  SELECT project_id, strftime('%Y-%m', date) AS ym, SUM(cost) AS m_cost
  FROM fact_project_finance GROUP BY 1, 2
),
trailing AS (
  SELECT project_id,
         AVG(m_cost) FILTER (WHERE ym BETWEEN strftime('%Y-%m','now','-4 months')
                                       AND strftime('%Y-%m','now','-2 months')) AS avg_3m,
         MAX(CASE WHEN ym = strftime('%Y-%m','now','-1 month') THEN m_cost END) AS last_m
  FROM monthly GROUP BY project_id
)
SELECT p.project_name, t.avg_3m, t.last_m,
       ROUND((t.last_m - t.avg_3m) / NULLIF(t.avg_3m, 0), 4) AS spike_pct
FROM trailing t JOIN dim_project p ON t.project_id = p.project_id
WHERE t.last_m > t.avg_3m * 1.2
ORDER BY spike_pct DESC;
```

**heavy-015** `[PMO]` Dự án nào đang trễ tiến độ trên 15% nhưng vẫn được billing bình thường?

**heavy-016** `[Treasury]` Hợp đồng nào có currency_usd_exposure > 1tr USD nhưng chưa có hedge ghi nhận?

### Shape: `multi_hop` (3)

**heavy-017** `[CFO]` Khách hàng có công nợ phải thu lớn nhất → các hợp đồng của họ → tiến độ % hoàn thành từng HĐ.

```sql
WITH top_debtor AS (
  SELECT customer_id FROM fact_ar_aging
  WHERE as_of_date = (SELECT MAX(as_of_date) FROM fact_ar_aging)
  GROUP BY customer_id ORDER BY SUM(amount) DESC LIMIT 1
),
contracts AS (
  SELECT c.contract_id, c.contract_name, c.contract_value, c.project_id
  FROM dim_contract c WHERE c.customer_id = (SELECT customer_id FROM top_debtor)
),
progress AS (
  SELECT cb.contract_id, SUM(cb.billed_value) AS billed
  FROM fact_contract_billing cb GROUP BY cb.contract_id
)
SELECT c.contract_name, c.contract_value, COALESCE(pg.billed, 0) AS billed,
       ROUND(COALESCE(pg.billed,0) / NULLIF(c.contract_value, 0), 4) AS pct_billed
FROM contracts c LEFT JOIN progress pg ON c.contract_id = pg.contract_id;
```

**heavy-018** `[PMO]` Dự án có SPI thấp nhất → work packages nào đang trễ → giá trị earned vs planned của từng WP.

**heavy-019** `[Sales]` BU có backlog cao nhất → các HĐ chưa thực hiện → ngày kết thúc dự kiến.

### Shape: `document_lookup` (3)

**heavy-020** `[CFO]` Theo TT 200/2014, tài khoản 154 dùng để hạch toán gì trong dự án xây dựng?

```json
{
  "plan": {
    "intent": "document_lookup",
    "doc_type": "regulation",
    "query": "TK 154 dự án xây dựng VAS TT200"
  },
  "sql": null,
  "expected_corpus_files": ["sample_corpus/thong_tu_btc_*.md"]
}
```

**heavy-021** `[Sales]` Theo NĐ 37/2015, tỷ lệ tạm ứng tối đa cho hợp đồng thi công xây dựng là bao nhiêu?

**heavy-022** `[COO]` Quy chế kiểm soát công nợ nội bộ quy định ai có thẩm quyền xóa khoản phải thu trên 100tr?

### Shape: `executive_summary` (3)

**heavy-023** `[CFO]` Tạo briefing tài chính tháng này: doanh thu, lợi nhuận, top 3 dự án nổi bật, top 3 rủi ro cần chú ý.

```json
{
  "plan": {
    "intent": "executive_summary",
    "sections": [
      {"label": "Doanh thu & lợi nhuận", "metrics": ["revenue_recognized", "profit", "margin"]},
      {"label": "Top dự án", "ranking": {"metric": "profit", "dim": "dim_project", "n": 3}},
      {"label": "Rủi ro", "anomaly_rules": ["cost_spike_20pct", "dso>90", "spi<0.9"]}
    ]
  },
  "sql": "-- multiple statements; planner orchestrates",
  "narrative_template": "**Briefing tháng {month}/{year}**\n\n## Tài chính\n- Doanh thu: {revenue:vnd} ({mom_pct:+pct} MoM)\n..."
}
```

**heavy-024** `[PMO]` Báo cáo giao ban PMO: SPI/CPI toàn portfolio, dự án nào cần escalate, milestone sắp đến hạn.

**heavy-025** `[Sales]` Báo cáo bán hàng tuần: HĐ ký mới, backlog change, pipeline 30 ngày tới.

---

## 5. Few-shot examples — commerce_logistics (25 examples — outlined)

### Shape: `ranking` (4)

- **comm-001** `[COO]` Top 5 SKU theo doanh thu thuần tuần qua, kèm gross margin.
- **comm-002** `[Supply]` Top 10 SKU có vòng quay nhanh nhất tháng qua (inventory turnover desc).
- **comm-003** `[Logistics]` Top 5 tuyến có chi phí giao hàng/đơn cao nhất tháng qua.
- **comm-004** `[CFO]` 10 KH B2B có doanh thu lớn nhất quý này — concentration risk có cao không?

### Shape: `time_compare` (3)

- **comm-005** `[COO]` Doanh thu kênh online tuần này vs tuần trước — kênh nào đang tăng trưởng nhanh nhất?
- **comm-006** `[Supply]` DIO tháng này vs cùng kỳ năm ngoái — cải thiện hay xấu đi?
- **comm-007** `[Logistics]` On-time delivery rate tháng này vs quý trước, breakdown theo region.

### Shape: `segmentation` (3)

- **comm-008** `[COO]` Doanh thu theo kênh × theo customer segment (B2C/B2B/Marketplace) tháng qua.
- **comm-009** `[Supply]` Tồn kho theo category × warehouse, highlight items > reorder_point đảo ngược.
- **comm-010** `[Logistics]` Cost per delivery breakdown theo vehicle_type × distance bucket.

### Shape: `cohort_retention` (3)

- **comm-011** `[Ecom]` Khách hàng mới mua tháng 1/2026 — repeat purchase rate sau 90 ngày là bao nhiêu?
- **comm-012** `[CFO]` Top 100 KH theo CLV — phân bố segment ra sao?
- **comm-013** `[Ecom]` Tỷ lệ khách hàng "dormant" (>60 ngày không order) trên tổng base.

### Shape: `anomaly` (3)

- **comm-014** `[Supply]` SKU nào có stockout > 3 ngày trong tuần qua dù demand bình thường?

```sql
WITH demand AS (
  SELECT product_id, AVG(qty) AS avg_daily_demand
  FROM fact_sales WHERE order_date >= date('now', '-30 days')
  GROUP BY product_id
),
stockouts AS (
  SELECT product_id,
         COUNT(DISTINCT snapshot_date) AS days_zero_stock
  FROM fact_inventory
  WHERE qty_available = 0 AND snapshot_date >= date('now', '-7 days')
  GROUP BY product_id HAVING days_zero_stock > 3
)
SELECT p.sku, p.product_name, s.days_zero_stock, d.avg_daily_demand,
       ROUND(s.days_zero_stock * d.avg_daily_demand, 0) AS estimated_lost_units
FROM stockouts s JOIN demand d ON s.product_id = d.product_id
JOIN dim_product p ON s.product_id = p.product_id
WHERE d.avg_daily_demand > 0
ORDER BY estimated_lost_units DESC;
```

- **comm-015** `[Logistics]` Tài xế nào có tỷ lệ failed delivery tăng đột biến > 50% so với baseline cá nhân?
- **comm-016** `[Ecom]` SKU nào có return rate > 15% tuần qua?

### Shape: `multi_hop` (3)

- **comm-017** `[CFO]` KH B2B top 1 → các order tháng qua → SKU mua nhiều nhất → margin của SKU đó.
- **comm-018** `[Supply]` Warehouse có dead stock value cao nhất → top 10 SKU dead → ngày bán cuối cùng.
- **comm-019** `[Logistics]` Tuyến có perfect_order_rate thấp nhất → driver gắn tuyến đó → số shipments tháng.

### Shape: `document_lookup` (3)

- **comm-020** `[Logistics]` Theo NĐ 10/2020, xe tải bao nhiêu tấn bắt buộc phải có thiết bị GPS?
- **comm-021** `[CFO]` Chính sách hoàn hàng cho đơn marketplace quy định bao nhiêu ngày?
- **comm-022** `[Supply]` Hợp đồng 3PL với đối tác X quy định SLA giao hàng khu vực ngoài thành phố thế nào?

### Shape: `executive_summary` (3)

- **comm-023** `[COO]` Daily ops summary: orders, revenue, fulfillment rate, exceptions need attention.
- **comm-024** `[CFO]` Weekly P&L: revenue net, margin, inventory carrying cost, return-driven losses.
- **comm-025** `[Ecom]` Marketplace weekly: gross sales, commission, voucher subsidy, net contribution.

---

## 6. Few-shot examples — real_estate_services (25 examples — outlined)

### Shape: `ranking` (4)

- **re-001** `[Sales]` Top 5 agent theo doanh số ký HĐ tháng này, kèm hoa hồng đã chi.
- **re-002** `[CFO]` Top 5 dự án theo doanh thu ghi nhận YTD (IFRS 15 % completion).
- **re-003** `[Hotel GM]` Top 5 ngày có RevPAR cao nhất quý 1/2026.
- **re-004** `[F&B]` Top 10 outlet theo SSS growth năm nay.

### Shape: `time_compare` (3)

- **re-005** `[Sales]` Số units sold tháng này vs tháng trước vs cùng kỳ năm ngoái.
- **re-006** `[Hotel GM]` OCC, ADR, RevPAR tuần này vs tuần trước.
- **re-007** `[F&B]` Same-store sales growth Q1/2026 vs Q1/2025 — breakdown brand.

### Shape: `segmentation` (3)

- **re-008** `[Sales]` Booking-to-sale conversion theo segment KH (VIP/Retail/Corporate) × theo source (referral/digital/agent).
- **re-009** `[Hotel GM]` OCC theo channel (direct/OTA/corporate/group) × month — channel mix shift.
- **re-010** `[F&B]` Prime cost ratio breakdown theo outlet type × theo daypart (breakfast/lunch/dinner).

### Shape: `cohort_retention` (3)

- **re-011** `[F&B]` Khách hàng tháng 1 — repeat visit trong tháng 2/3 là bao nhiêu %?
- **re-012** `[Hotel GM]` Top 20 corporate accounts theo nights — concentration check.
- **re-013** `[Sales]` Booking cohort tháng 1 — tỷ lệ chuyển HĐ sau 30/60/90 ngày.

### Shape: `anomaly` (3)

- **re-014** `[CFO]` Dự án BĐS nào có deferred revenue (TK 3387) tăng > 30% tháng qua — bán mạnh hay ghi nhận chậm?
- **re-015** `[F&B]` Outlet nào có food cost % vượt 35% trong tuần (NRA threshold)?

```sql
WITH outlet_week AS (
  SELECT property_id,
         strftime('%Y-W%W', period_date) AS yw,
         SUM(cogs) AS food_cost, SUM(amount) AS revenue
  FROM fact_revenue
  WHERE revenue_type = 'service'
    AND period_date >= date('now', '-7 days')
  GROUP BY property_id, yw
)
SELECT p.property_name,
       ROUND(o.food_cost * 1.0 / NULLIF(o.revenue, 0), 4) AS food_cost_pct,
       o.revenue, o.food_cost
FROM outlet_week o JOIN dim_property p ON o.property_id = p.property_id
WHERE o.food_cost * 1.0 / NULLIF(o.revenue, 0) > 0.35
ORDER BY food_cost_pct DESC;
```

- **re-016** `[Hotel GM]` Ngày nào tháng qua OCC drop > 20pp so với 7-day avg — root cause?

### Shape: `multi_hop` (3)

- **re-017** `[Sales]` Agent top 1 → các deals đã chốt → unit types bán nhiều → ASP từng type.
- **re-018** `[Hotel GM]` Property có RevPAR drop nhiều nhất → channel mix change → ADR by channel.
- **re-019** `[CFO]` Top 5 KH theo CLV → các tháng có giao dịch → revenue type breakdown.

### Shape: `document_lookup` (3)

- **re-020** `[Sales]` Theo Luật KDBĐS 2023, chủ đầu tư cần BG ngân hàng như thế nào trước khi mở bán?
- **re-021** `[Hotel GM]` Hợp đồng cho thuê dài hạn villa quy định gì về điều chỉnh giá theo CPI?
- **re-022** `[F&B]` Hợp đồng nhượng quyền quy định bảo mật công thức & quyền kiểm tra ra sao?

### Shape: `executive_summary` (3)

- **re-023** `[Sales]` Monthly sales briefing: units, ASP, sell-through, top performers, top risks.
- **re-024** `[Hotel GM]` Daily hotel pickup: OCC, ADR, RevPAR, no-show, channel mix.
- **re-025** `[F&B]` Weekly F&B exec: revenue, prime cost, top outlets, low performers.

---

## 7. Retrieval strategy — REUSE existing infrastructure

### 7.1 Existing infra (do not rebuild)

After audit on 2026-05-16, the production system already has the full few-shot pipeline:

- **Table:** `few_shot_examples` defined in [backend/learning_store.py:99](../../backend/learning_store.py) with schema: `query_id`, `question`, `sql`, `tables_used`, `question_embedding`, `embedding_model`, `tenant_id`, `source`, `user_id`, `created_at`.
- **Retrieval:** [backend/learning_store.py:232](../../backend/learning_store.py) `retrieve_few_shots(conn, question, required_tables, limit, tenant_id)` — embedding cosine similarity ranking, table-presence filtering, tenant scoping.
- **Postgres variant:** `retrieve_few_shots_postgres` using pgvector + ivfflat index.
- **Wired into SQL generation:** [backend/sql_engine.py:1389](../../backend/sql_engine.py) `_retrieve_few_shot_examples()` is called during the SQL prompt assembly. The system prompt at sql_engine.py:83 already instructs the LLM: *"If few_shot_examples is set, use them for SQL style and schema reference only — do not copy their filters or LIMIT values verbatim."*
- **Current source:** `source='feedback'` — examples are promoted from positive user feedback via `promote_feedback_example()` and `promote_recent_positive_feedback()`.

**Current state in production DB:** the table exists but is EMPTY (0 rows). That's the gap to close.

### 7.2 Integration plan (reuse, do not duplicate)

1. Add a new source value `source='curated_template'`. The existing schema already has the `source` column.
2. Author 75 examples in `templates/<slug>/few_shot_examples.jsonl` (one of the goals of this design).
3. Add a new function in `learning_store.py`:
   ```python
   def promote_curated_examples(
       conn: sqlite3.Connection,
       *,
       template_slug: str,
       examples: list[dict],
       tenant_id: str | None = None,
   ) -> int:
       """Bulk-insert curated examples from JSONL into few_shot_examples.

       Idempotent (uses INSERT OR IGNORE on UNIQUE(query_id) constraint).
       Returns count of newly inserted rows.
       """
   ```
4. Add a seeder script `scripts/seed_curated_few_shots.py` that reads `templates/<slug>/few_shot_examples.jsonl` for the active org's industry and calls `promote_curated_examples()`.
5. Wire seeder into `backend/tenant_provisioner.py` — when a new org is created with `industry=<slug>`, seed the corresponding curated examples after the schema is provisioned.

### 7.3 Retrieval invocation (no changes needed)

Existing `retrieve_few_shots(conn, question=..., required_tables=[...], limit=settings.FEWSHOT_TOP_K)` already does:
- Embedding similarity over `question_embedding` field (`local-hash-v1` for SQLite, real embedding for Postgres).
- Tenant scoping via `tenant_id`.
- Optional filter to require certain tables be present in the example's `tables_used`.
- Returns top-K examples.

The integration point that picks up curated examples is already in place. **Zero code change needed in `sql_engine.py`** — curated examples will be retrieved automatically once seeded.

### 7.4 When does few-shot help vs hurt

- **Helps:** Complex multi-CTE queries, anomaly detection, cohort analysis, multi-hop reasoning — patterns where the LLM benefits from seeing the structural template.
- **Hurts:** When examples leak filters or LIMIT values verbatim. Mitigation: the existing system prompt explicitly warns against this. Verify in eval.
- **Skip retrieval:** For `document_lookup` intent (RAG path), skip few-shot — irrelevant.

### 7.5 Settings to configure

```python
# backend/config/settings.py
FEWSHOT_TOP_K: int = 4          # already exists; default 4-6 is sensible
FEWSHOT_MIN_SCORE: float = 0.3  # NEW — only include examples with cosine >= 0.3 (skip if all below)
ENABLE_CURATED_FEWSHOT: bool = True  # NEW — toggle seeding curated examples on/off
```

### 7.6 Embedding model

Current `local-hash-v1` is a weak hash-based embedding for SQLite path (does not require API). For higher retrieval quality, consider migrating to `text-embedding-3-small` even for the SQLite path (with a fallback to local-hash when offline). Phase B decision; not blocking.

---

## 8. eval_golden_set.jsonl

Same format as few-shot, plus `expected_result_shape` (row count bound, columns must contain, narrative must mention X). Coverage target:

- Every KPI in `metrics.yml` has ≥1 eval case
- Every `shape` has ≥3 eval cases
- All 8 shapes represented per template
- 1-2 known edge cases per template (the bugs we found: `pipeline_coverage NULLIF(0,0)`, etc.)

`tests/eval/heavy_industry_eval.py` already iterates over `starter_questions.json` — extend to also iterate over `eval_golden_set.jsonl` with stricter assertions (column presence, row count bounds).

---

## 9. Authoring plan — who creates 75 examples?

Realistically the dev shouldn't write all 75 from scratch. Workflow:

1. **Seed (10/template):** Copy current 10 `starter_questions.json` entries, write SQL by hand. Run through demo DB to verify outputs make sense.
2. **Generate (10/template):** Use LLM (Claude Opus) with the schema + KPI catalog + 8 shapes as system prompt, ask it to generate 10 new diverse questions per shape. Manually review + fix SQL.
3. **Customer-inspired (5/template):** From first 3 onboarding calls, capture real user questions verbatim → SQL.

Total ≈ 75 examples in ~2 days of work (1 dev + LLM-assisted).

---

## 10. Open questions

1. **Persona switching at runtime.** Do we let UI switch persona dropdown, or auto-detect from user role? V2 recommendation: dropdown in chat input header.
2. **Multi-persona examples.** Should one few-shot example be tagged with multiple personas? Yes — same SQL can serve CFO and PMO from different framings.
3. **Examples for VAS overlay metrics.** Yes — add 10 cross-template VAS examples in `_shared/few_shot_vas.jsonl` (e.g. "trial balance for April", "doanh thu TK 511 quý 1").
4. **Versioning.** When `metrics.yml` adds a new KPI, do corresponding few-shot examples need to follow? Yes — block CI if a KPI lacks an eval case.
