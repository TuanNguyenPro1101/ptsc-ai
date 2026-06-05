# Brief: Fusion enablement (SQL+RAG hybrid) cho tier growth/business

> **Loại:** Brief thực thi cho dev. Founder duyệt biến **hybrid SQL+RAG fusion** thành moat premium cho tier trả phí. CTO đã **đọc kỹ code hiện trạng** trước khi viết — và phát hiện điều quan trọng: **fusion KHÔNG phải greenfield. Nó đã được build + đang CHẠY trên prod** (ADR-009, ship C5.1→C5.4). Đây là sprint **enable + tune + tier-gate**, KHÔNG phải "xây fusion từ đầu". Dev đọc §0 trước tiên — nếu hiểu nhầm là "build mới" sẽ tốn nhiều ngày làm lại thứ đã có.
> **Nhánh đích:** `sprint/fusion-enablement-2026-06-05` (base off `v7-fast-track` HEAD). **KHÔNG push thẳng `v7-fast-track`** — CTO giữ quyền merge (AGENTS.md §5b.0). Commit theo cluster (§5b.1), không uncommitted qua đêm (§5b.2).
> **Phụ thuộc:** **F5 phụ thuộc P0-2** (grain fan-out) của `sprint/import-fusion-hardening-2026-06-05` — SQL side của fusion dùng chung pipeline builder, nên grain sai sẽ làm số trong câu trả lời fusion cũng sai. F1–F4, F6 chạy song song được; F5 chờ P0-2 land (hoặc cherry-pick).
> **Cascade point:** intent routing (`request_intent.py`) + query pipeline 2 endpoint (`routers/query.py`, `routers/_query_pipeline.py`) + fusion narrative (`fusion.py`) + tier gating (`feature_settings_store.py`) + **bump `CACHE_KEY_VERSION`** (đổi routing/intent semantics) + ADR-009 amend.
> **Constraints:** KHÔNG đụng Stripe; branding generic **ORCA** (xoá sạch ví dụ PVN/heavy hardcode khỏi đường non-heavy); **không** `--no-verify`/amend/force-push; **heavy_industry không hồi quy** (hybrid_eval heavy giữ xanh, demo 9q 9/9); **không** bật multi-hop decomposition (xem §1 "out of scope"). Co-author `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
> **Ngày:** 2026-06-05 · **Reviewer:** CTO

---

## 0. Hiện trạng (ĐỌC TRƯỚC — fusion đã có sẵn)

**Đã build + đang live trên prod, KHÔNG có flag tắt:**
- `backend/fusion.py` (256 LOC): `run_hybrid_pipelines` (chạy SQL + RAG **song song** qua `asyncio.gather`), `fuse_responses` (LLM narrative ghép 2 nguồn), `FusionResult`.
- `backend/routers/_query_pipeline.py:1012` `_handle_hybrid_query` → gọi `run_hybrid_pipelines` (`:1054`) → `fuse_responses` (`:1062`). Degrade an toàn nếu 1 pipeline lỗi (`:1070`).
- `backend/routers/query.py:456` **và** `:735`: **cả hai** endpoint (`/api/query` + `/api/query/stream`) route sang `_handle_hybrid_query` khi `request_intent.hybrid_mode and request_intent ∈ {analytics_query, document_lookup}`.
- ADR-009 (Accepted): hybrid là "the moat", đã codify.

**Vì sao smoke 6.x vẫn fail — 3 nguyên nhân RIÊNG BIỆT (đã trace chính xác trong code):**

| Smoke | Hành vi | Nguyên nhân (locus đã verify) |
|---|---|---|
| **6.2** BLOCKED | "Phase 2 chưa ghép… PVN" | `request_intent.py:359-373` nhánh `mixed_sql_rag_unsupported` — **relic TIỀN-C5** — bắt query có doc-keyword hẹp (`điều khoản`, match `MIXED_SQL_RAG_DOCUMENT_PATTERN:90`) **+** analytics mạnh (`top/doanh thu`, match `OVERRIDE:80`) → **chặn cứng**, che mất hybrid đã ship. Copy hardcode PVN ở `build_direct_response:420-426`. |
| **6.3** SQL-only, RAG bỏ | OEE/table, không trích SOP | `DOCUMENT_LOOKUP_PATTERN:62-74` **thiếu vocab SMB**: "SOP", "bảo trì", "bảo dưỡng", "kiểm định"… không có → `has_doc_signal=False` (`:385`) → `hybrid_mode=False` (`:387`) → RAG **không bao giờ chạy**. |
| **6.1** RAG-dominated | Có báo giá, thiếu margin SQL | "báo giá" match `DOCUMENT_LOOKUP_PATTERN:69` → hybrid **CÓ** chạy, nhưng (a) SQL side trả số grain-sai/nghèo (P0-2) và (b) fuse prompt `:132-152` thiên RAG + ví dụ heavy ("HĐ Bình Minh §3.2"). |

**Tier:** hiện hybrid chạy cho **mọi tier** (ungated). Founder muốn nó là **moat trả phí** → cần **thêm tier-gate growth/business** (productization — xem F4 + §3).

**Một bẫy:** `fusion.py:31 detect_hybrid_intent` trông như "knob" nhưng **không được gọi ở đường chính** (quyết định thật là `request_intent.hybrid_mode` set ở `classify_request_intent`). **Đừng tune `detect_hybrid_intent`** — red herring; xác nhận dead/legacy rồi để yên hoặc xoá có chủ đích.

---

## 1. Scope

**TRONG sprint này:** F1 gỡ nhánh chặn relic + route sang hybrid · F2 mở vocab doc-detection cho SMB · F3 fuse narrative template-aware + cân bằng 2 nguồn · F4 tier-gate growth/business · F5 đảm bảo SQL side đúng số (phụ thuộc P0-2) · F6 eval 4 template + test 2 endpoint.

**NGOÀI scope (đừng đụng):**
- **Multi-hop query decomposition** (`decomposer.py`, `composition_engine.py`, `ENABLE_QUERY_DECOMPOSITION=False`) — đây là năng lực **khác** (chuỗi SQL phụ thuộc nhiều bước), smoke test KHÔNG chạm tới. Để dành ADR/phase riêng. Fusion ≠ decomposition.
- Web-search/Firecrawl fusion (deferred, flag-off).
- Stripe.

---

## 2. Workstreams (locus + repro + DoD)

### F1 — Gỡ nhánh `mixed_sql_rag_unsupported` (relic tiền-C5), route sang hybrid
**Locus:** `backend/request_intent.py:359-373` (nhánh blocked) + `:90-94` (`MIXED_SQL_RAG_DOCUMENT_PATTERN`) + `backend/request_intent.py:420-426` (`build_direct_response` copy PVN).
**Repro:** 6.2 "Kết hợp top khách hàng theo doanh thu với điều khoản thanh toán trong báo giá…" → trả "Ở Phase 2… PVN".
**Root cause:** nhánh này có TRƯỚC khi C5 hybrid ra đời; sau khi `_handle_hybrid_query` ship, nó thành **dead-end che mất fusion**. Query "vừa có điều khoản vừa có doanh thu" đúng ra là ca hybrid kinh điển.
**Fix:** **xoá** nhánh `mixed_sql_rag_unsupported` (359-373) + case tương ứng trong `build_direct_response` (420-426). Để các query đó rơi xuống `document_lookup` (340) hoặc `analytics_query` (384) với `hybrid_mode=True`. Gỡ luôn `MIXED_SQL_RAG_DOCUMENT_PATTERN` nếu không còn ai dùng (grep xác nhận). Cập nhật `RequestIntentDecision` enum/test nếu `mixed_sql_rag_unsupported` được tham chiếu nơi khác.
**DoD:** `grep -rn "mixed_sql_rag_unsupported\|Phase 2\|PVN" backend/request_intent.py` = rỗng; 6.2 trên mechanical → đi vào hybrid (hoặc message tier-gate F4), KHÔNG còn "Phase 2"; unit test cho `classify_request_intent` với đúng câu 6.2 → `hybrid_mode=True`, `blocked=False`.

### F2 — Mở rộng vocab doc-detection cho SMB (để RAG chịu chạy)
**Locus:** `backend/request_intent.py:62-74` `DOCUMENT_LOOKUP_PATTERN` (+ cân nhắc `OVERRIDE:80`, `STRONG_ANALYTICS_SIGNAL_PATTERN:96`).
**Repro:** 6.3 "Dựa trên dữ liệu doanh thu SKU và **SOP bảo trì CNC**…" → SQL-only, không trích SOP (RAG không chạy vì doc-signal=False).
**Root cause:** pattern doc tuned heavy-first (hợp đồng/thông tư/kiểm toán). Thiếu vocab tài liệu vận hành SMB: **SOP, bảo trì, bảo dưỡng, kiểm định, hiệu chuẩn, datasheet, thông số kỹ thuật, spec, catalog, sổ tay, hướng dẫn vận hành, biên bản**. ("báo giá", "quy trình" đã có.)
**Fix:** thêm các token SMB vào `DOCUMENT_LOOKUP_PATTERN` (diacritic-safe — pattern chạy trên chuỗi đã normalize NFKD; thêm cả dạng không dấu). Cân nhắc tách pattern theo template hoặc giữ union an toàn cho 4 template. Đảm bảo không over-fire (vd "bảo" trong "bảo hiểm doanh thu" không nên kích RAG sai) — viết test cả ca âm.
**DoD:** 6.3 → `has_doc_signal=True` → hybrid chạy → câu trả lời **có trích SOP + citation**; regression cho các câu doc-grounded của **cả 4 template** (heavy hợp đồng, mechanical SOP/báo giá, commerce chính sách, real_estate hợp đồng thuê) → đúng `hybrid_mode`; ca âm (analytics thuần) vẫn KHÔNG kích RAG.

### F3 — Fuse narrative template-aware + cân bằng 2 nguồn + citation
**Locus:** `backend/fusion.py:132-152` `_FUSION_PROMPT_TEMPLATE` (ví dụ heavy "HĐ Bình Minh §3.2", "doanh thu Q1 4,2 tỷ") + `:213-243` `_summarise_sql`/`_summarise_rag` + `_query_pipeline.py:1060-1146` (ghép + citation).
**Repro:** 6.1 "Kết hợp SKU hiện có với báo giá… lead time, MOQ, biên lợi nhuận" → trả lời thiên RAG (quote), **không** đưa biên lợi nhuận từ SQL dù data có.
**Root cause:** (a) prompt ví dụ heavy-flavored, không trung lập template; (b) khi cả 2 nguồn có, narrative không bắt buộc surface số SQL; (c) phụ thuộc SQL side trả đúng (F5).
**Fix:** prompt trung lập template (bỏ tên hợp đồng heavy cụ thể; dùng placeholder chung); yêu cầu rõ "nếu có cả SQL lẫn tài liệu, PHẢI nêu số định lượng từ SQL **và** điều khoản/thông số từ tài liệu, không bỏ một bên"; gom citation table+text cùng file (đồng bộ P2-3 brief import). Bump prompt version nếu prompt có `*_PROMPT_VERSION` (ADR-011).
**DoD:** 6.1 → câu trả lời chứa **cả** biên lợi nhuận/доanh thu SKU (SQL) **và** MOQ/lead time/đơn giá (báo giá, RAG) + citation 2 nguồn; eval hybrid chấm "both-sides-present".

### F4 — Tier-gate **chỉ câu trả lời ghép** về growth/business (mô hình §3 đã chốt — phương án 2)
**Mô hình (CTO+founder chốt 2026-06-05):** moat = **"câu trả lời ghép số + tài liệu trong MỘT lượt"** (`fuse_responses`). Routing 1 phía (SQL **hoặc** RAG theo intent chính) **vẫn free cho starter/trial** — KHÔNG cắt tính năng đang có.
**Locus:** điểm vào hybrid `routers/query.py:456` + `:735`; điểm fuse `_query_pipeline.py:1060-1062` (`if fusion.sql_answer and fusion.rag_answer: fuse_responses(...)`); tier helper `feature_settings_store._effective_org_tier`; mẫu gate xem AI-import (`AI_EXCEL_IMPORT_TIERS`).
**Fix — gate Ở ĐIỂM VÀO hybrid (cách sạch nhất để hiện thực phương án 2):** thêm điều kiện tier vào cả 2 route `query.py:456`+`:735`:
```
request_intent.hybrid_mode and intent in {analytics_query, document_lookup} and _org_tier_allows_fusion(access_context)
```
- **growth/business** → vào `_handle_hybrid_query` → chạy 2 pipeline + `fuse_responses` (câu ghép đầy đủ).
- **starter/trial** → KHÔNG vào hybrid → rơi xuống **đường primary sẵn có** (analytics→SQL pipeline; document_lookup→`_handle_document_lookup` RAG-only). Tự nhiên ra "routing 1 phía", **không** chạy thừa pipeline thứ 2, **không** block PVN, **không** câm. Khi đáng lẽ là ca hybrid (đã detect `hybrid_mode=True` nhưng bị gate) → **append 1 dòng** "Phân tích kết hợp dữ liệu + tài liệu là tính năng gói Growth/Business" (set cờ ở decision để biết đây là hybrid-candidate bị gate).
- **Flag:** `ENABLE_SQL_RAG_FUSION` (master, Railway env, code-default theo hiện trạng) + `SQL_RAG_FUSION_TIERS` (default `growth,business`). `_org_tier_allows_fusion` = `ENABLE_SQL_RAG_FUSION and org_tier ∈ SQL_RAG_FUSION_TIERS`.
**DoD:** growth/business → câu ghép đầy đủ (SQL số + RAG điều khoản, 1 lượt); starter/trial → đúng đường primary 1 phía + hint nâng cấp khi là hybrid-candidate (test **từng tier**); `ENABLE_SQL_RAG_FUSION=false` → mọi tier về single-modality an toàn; tài liệu hoá 2 flag trong `docs/runbook/prod-deploy.md` (bảng feature-flag). Verify gate ở **cả 2 endpoint** (bài học web-search §F6).

### F5 — Đúng số ở SQL side của fusion (**PHỤ THUỘC import P0-2**)
**Locus:** `_query_pipeline.py:1028-1034` `sql_runner` → `_run_pipeline_with_access` → planner builders (`planner_sql_nonheavy.py`). Cùng pipeline với chat thường.
**Repro:** trong fusion 6.3, nếu SQL side join qua `fact_production_run` → doanh thu thổi phồng (giống P0-2 chat). Số sai sẽ vào thẳng narrative fusion.
**Root cause:** fusion **không** có đường SQL riêng — dùng chung builder. Nên grain fan-out (P0-2) = bug chung.
**Fix:** **không sửa riêng ở đây** — chờ P0-2 (import-hardening) land, rồi verify fusion thừa hưởng. Nếu sprint này chạy trước P0-2, cherry-pick commit grain-guard.
**DoD:** sau P0-2, mọi số trong câu trả lời fusion == số SQL chat trực tiếp (không double-count); eval fusion assert tổng doanh thu == `SUM(fact_sales_order.revenue)`. Chạy Postgres lane (fusion SQL chạy prod).

### F6 — Eval 4 template + test 2 endpoint
**Locus:** `tests/eval/hybrid_eval.py` (heavy-first, đã trong CI) + test intent `tests/backend/test_request_intent*.py`.
**Fix:** mở hybrid_eval phủ mechanical/commerce/real_estate (câu mixed thực tế mỗi template); unit cho `classify_request_intent` các câu reclassified (F1/F2); test tier-gate (F4) từng tier. **⚠️ Bài học web-search (commit `175021b`): 2 endpoint từng phân kỳ** — viết regression cho reclassified intent trên **CẢ** `/api/query` **và** `/api/query/stream`.
**DoD:** hybrid_eval xanh cho 4 template; test 2 endpoint cho 6.1/6.2/6.3 (đúng câu VN); heavy hybrid không hồi quy.

---

## 3. Quyết định sản phẩm — ✅ ĐÃ CHỐT (2026-06-05)

**Mô hình tier-gate: phương án 2 (founder + CTO chốt).** Moat = **"câu trả lời ghép số + tài liệu trong MỘT lượt"** (`fuse_responses`) → khoá cho **growth/business**. Routing 1 phía (SQL **hoặc** RAG theo intent chính) **vẫn free cho starter/trial** — không cắt tính năng đang có, ít regression. Phương án 1 (gate toàn bộ hybrid) **bị loại** vì sẽ thu hẹp trải nghiệm starter hiện tại.

→ Hiện thực ở **F4** (gate ở điểm vào `_handle_hybrid_query`; non-paid rơi xuống đường primary sẵn có + hint nâng cấp).

---

## 4. Gate + workflow

Như §5 của brief import (FULL gate, không partial — §5b.4):
```bash
.venv/bin/python -m pytest tests/backend -q
docker compose up -d postgres && DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \
  .venv/bin/python -m pytest tests/backend -m postgres -q        # F5 (fusion SQL chạy prod)
.venv/bin/python tests/eval/hybrid_eval.py --connector sqlite    # F6 — phủ 4 template
.venv/bin/python scripts/verify_demo_9q_local.py                 # heavy 9/9; rồi git restore '*.json'
.venv/bin/python -m ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402
.venv/bin/python scripts/check_mojibake.py
cd frontend && npm run test:run && npm run build                 # nếu đụng FE source-card/citation
```
**Bump `CACHE_KEY_VERSION`** (`backend/cache.py`) — đổi intent routing + fuse semantics.
**ADR:** amend **ADR-009** (hoặc ADR mới) ghi: gỡ nhánh `mixed_sql_rag_unsupported`, tier-gate fusion growth/business, flag `ENABLE_SQL_RAG_FUSION`/`SQL_RAG_FUSION_TIERS`. Cập nhật bảng flag trong `docs/runbook/prod-deploy.md`.
**Nhánh:** `sprint/fusion-enablement-2026-06-05` off v7 HEAD; CTO re-run gate + merge v7. Dev KHÔNG merge v7.
**Sequencing:** F1·F2·F3·F4·F6 song song được; **F5 sau P0-2** (import-hardening). Report kèm commit SHA (§5b.3) + honest test count (§5b.5).

---

## 5. Tóm tắt cho dev (1 đoạn)

Fusion đã có và đang chạy — đừng xây lại. Việc của sprint: (1) **xoá** nhánh chặn cũ `mixed_sql_rag_unsupported` đang che fusion (6.2), (2) **dạy** intent nhận vocab tài liệu SMB (SOP/bảo trì…) để RAG chịu chạy (6.3), (3) làm narrative ghép **cân bằng** số + tài liệu, template-trung-lập (6.1), (4) **khoá** fusion-narrative cho growth/business (moat), (5) thừa hưởng grain-fix P0-2 để số trong fusion đúng, (6) eval 4 template + test cả 2 endpoint. Multi-hop decomposition KHÔNG thuộc sprint này.
