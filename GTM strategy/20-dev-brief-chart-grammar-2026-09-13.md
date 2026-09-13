# 20 · Dev Brief — Chart grammar (phương án A: nâng chuẩn trình bày biểu đồ)

**Date:** 2026-09-13 · **Author:** CTO · **For:** dev (session tiếp theo trên nhánh PMO)

> **For agentic workers:** execute task-by-task (superpowers:executing-plans or subagent-driven-development). Steps use `- [ ]` checkboxes. Every task is TDD: write the failing test, watch it fail, implement, watch it pass, commit.

**Goal:** biểu đồ trong tab Tổng quan đọc như một trang báo cáo tư vấn chứ không như output mặc định của thư viện: **tên nhóm hiện đủ**, **sắp xếp theo giá trị**, **tổng trên biểu đồ khớp con số trong câu trả lời**, **một màu nhấn cho điều đang được nói**, **tiêu đề là kết luận**, **có nguồn và mốc dữ liệu**, và **copy được sang slide**.

**Không thuộc phạm vi brief này:** thêm loại biểu đồ mới (stacked / bullet / waterfall / lollipop) — đó là phương án B, làm sau khi A nghiệm thu. Đổi thư viện vẽ (ECharts/visx) — đã loại.

**Architecture:** bốn lớp, thêm mới đều **optional + default None** để không phá hợp đồng cũ.
1. **Hợp đồng** (`backend/schemas.py`): `ChartConfig` nhận thêm 5 trường tuỳ chọn (`orientation`, `takeaway`, `highlight`, `reference`, `source_note`). Thiếu trường = hành vi y hệt hôm nay.
2. **Sinh câu chuyện** (`backend/chart_story.py`, mới): hàm **thuần, tất định** đọc rows → trả về (tiêu đề hành động, nhóm cần nhấn, đường tham chiếu). Không gọi LLM.
3. **Gắn vào luồng**: PMO derived chart (`routers/_query_pipeline.py`) + fallback charts dùng chung (`insight.py`).
4. **Trình bày** (`frontend/src/components/ChartView.tsx`, `ResultPanel.tsx`): bar ngang tự động, direct labeling, palette kể chuyện, đường tham chiếu, chân nguồn, copy PNG.

---

## ⛔ Read first — non-negotiables

- **TARGET BRANCH: `feature/pmo-task-tracking`** (HEAD `64c0fed`). PMO là bản dựng riêng cho PTSC và **không bao giờ merge vào `v7-fast-track`**. Không mở PR vào v7. Hand back bằng cách push nhánh + note bàn giao (Task 11).
- **Code của brief này là code DÙNG CHUNG cho cả 5 template** (heavy_industry, commerce_logistics, real_estate_services, mechanical_manufacturing, pmo_task_tracking). Owner đã chốt: **làm cho toàn bộ, nhưng chỉ phục vụ PMO trước, chưa đưa lên v7.** Hệ quả bắt buộc:
  - Mọi thay đổi dùng chung phải có test bảo vệ trong `tests/backend/test_pmo_shared_changes.py` và liệt kê trong mục "Shared changes" của note bàn giao.
  - Gate `python scripts/verify_demo_9q_local.py` (heavy) và mechanical eval **phải xanh** — biểu đồ của template khác không được vỡ.
- **Không thêm bề mặt LLM nào.** Tiêu đề hành động sinh **tất định từ chính rows của biểu đồ** (Task 2). Lý do: số trong tiêu đề phải luôn khớp biểu đồ, và nó phải chạy được khi LLM lỗi/tắt. Nếu PMO đã có sẵn dòng phân tích (`pmo_analysis`, đã qua digit gate) thì **được phép** dùng lại, không gọi thêm lần nào.
- **Biểu đồ không bao giờ được mâu thuẫn với câu trả lời.** Luật đã có cho PMO (breakdown phải cộng đúng tổng / mẫu số) giữ nguyên. Task 5 thêm nhóm "còn lại" chính là để giữ luật này khi cắt top-N.
- **Đừng phá render-boundary validator** (`canRenderChart` trong `ResultPanel.tsx`, T1-1): biểu đồ thiếu `unit_metadata` vẫn phải degrade thành bảng. Trường mới **không** được dùng để đi vòng qua nó.
- **Bump cache đúng MỘT lần cho cả nhánh:** `CACHE_KEY_VERSION = "sql-v117-chart-grammar"` trong `backend/cache.py` (chart config nằm trong cache — bài học v83→v84). `rm -rf ptsc-chat-data/.cache/` trước mỗi lần chạy eval.
- Không đụng file Stripe. Không `--no-verify`, không amend, không force-push. Không commit dữ liệu khách hàng, `backend/docs/`, `docs/demo-9q-local-verify*.json`, `docs/demo-results/*`, `.claude/`.
- Commit trailer: `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`.
- **Backend local không hot reload** — kill theo port rồi khởi động lại (`docs/runbook/local-dev-mac.md`). Backend :8010, vite :5173.
- **Vitest phải chạy Node 20/22**: `eval "$(fnm env)" && fnm exec --using=v22.18.0 npm run test:run`. Node 26 cho 16 lỗi giả.

## Baselines đo ngày 2026-09-13 trên `64c0fed`

| Gate | Baseline |
|---|---|
| `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` | 0 |
| `pytest tests/backend -q` | **2035 passed / 26 skipped** |
| `cd frontend && npm run test:run` (Node 22) | **210 passed / 36 files** |
| `python scripts/check_schema_sync.py --all` | 41 bảng / 5 template |
| `python scripts/verify_demo_9q_local.py` | 9/9 |
| `python tests/eval/pmo_task_tracking_eval.py --strict-all` | **P0 37/37, P1 33/33** |

## Vấn đề đang sửa (đo trên ảnh chụp bản demo PMO, 2026-09-12)

1. `xAxisProps.tickFormatter` cắt nhãn ở **14 ký tự** rồi xoay −35° → "Ban Quản trị N…", "Ban Kế hoạch Đ…". Tên ban tiếng Việt hầu hết dài hơn 14 ký tự, nên cột nào cũng vô danh.
2. Biểu đồ PMO chỉ vẽ **5 nhóm trong 27**; 22 ban còn lại biến mất, tổng trên biểu đồ (113) không liên quan tới con số trong câu trả lời (389).
3. Trục Y + lưới + nhãn số trên cột hiển thị đồng thời → thừa.
4. Palette 6 màu lặp vòng, không nhóm nào được nhấn, và màu của một ban đổi theo từng câu hỏi.
5. Tiêu đề mô tả ("Phân bổ theo ban chủ trì") không nói điều gì đáng nhớ.
6. Không có nguồn/mốc dữ liệu dưới biểu đồ.
7. Không copy được biểu đồ sang slide giao ban.
8. Báo cáo giao ban xuất ra **không có biểu đồ nào**.

---

## Task 1: Hợp đồng `ChartConfig` — 5 trường tuỳ chọn

**Files:**
- Modify: `ptsc-chat-data/backend/schemas.py:100-123`
- Test: `ptsc-chat-data/tests/backend/test_chart_story.py` (tạo mới)

**Interfaces — Produces:** các trường mọi task sau đọc/ghi.

- [ ] **Step 1: Test hợp đồng cũ không đổi**

```python
def test_chart_config_new_fields_default_to_none() -> None:
    from schemas import ChartConfig

    chart = ChartConfig(type="bar", x_key="nhom", y_keys=["so_luong_count"],
                        title="T", description="D", colors=["#1"])
    assert chart.orientation is None
    assert chart.takeaway is None
    assert chart.highlight is None
    assert chart.reference is None
    assert chart.source_note is None
```

- [ ] **Step 2:** chạy → FAIL (`orientation` không tồn tại).
- [ ] **Step 3: thêm trường**

```python
    # Trình bày. Tất cả tuỳ chọn: thiếu = giữ nguyên hành vi cũ, nên response
    # của phiên bản trước vẫn dựng lại được.
    # orientation: "horizontal" khi nhãn dài — FE tự suy luận nếu backend không nói.
    orientation: Optional[Literal["vertical", "horizontal"]] = None
    # Tiêu đề hành động (kết luận). Sinh tất định từ rows, xem chart_story.py.
    takeaway: Optional[str] = None
    # Giá trị trên trục danh mục cần tô màu nhấn; phần còn lại để trung tính.
    highlight: Optional[list[str]] = None
    # Đường tham chiếu: {"value": float, "label": str}.
    reference: Optional[dict[str, Any]] = None
    # "Nguồn: fact_dtl_obt_task · số liệu đến 21/08/2026 · n = 389"
    source_note: Optional[str] = None
```

- [ ] **Step 4:** chạy → PASS.
- [ ] **Step 5:** thêm cùng 5 trường vào `frontend/src/types.ts` (`ChartConfig`), tất cả `?:`. Chạy `npx tsc --noEmit`.
- [ ] **Step 6: Commit** `feat(charts): optional presentation fields on ChartConfig`

---

## Task 2: `backend/chart_story.py` — tiêu đề hành động tất định

Đây là hạt nhân. Hàm **thuần**, không I/O, không LLM, không đụng request context → test rẻ và không bao giờ sinh số lạ.

**Files:**
- Create: `ptsc-chat-data/backend/chart_story.py`
- Test: `ptsc-chat-data/tests/backend/test_chart_story.py`

**Interfaces — Produces:**

```python
def build_story(
    rows: list[dict[str, Any]],
    *,
    x_key: str,
    y_key: str,
    dim_label: str,       # "ban chủ trì"
    metric_label: str,    # "Số hạng mục"
    is_ratio: bool = False,
    is_time_axis: bool = False,
) -> tuple[str | None, list[str], dict[str, Any] | None]:
    """(takeaway, highlight, reference). takeaway=None khi không có câu chuyện
    đáng nói — khi đó gọi ở trên giữ nguyên tiêu đề mô tả."""
```

**Luật (theo thứ tự, dừng ở luật đầu tiên khớp):**

| # | Điều kiện | Câu sinh ra |
|---|---|---|
| R1 | trục thời gian, ≥3 điểm, |thay đổi| ≥ 10% | "Tăng/Giảm từ {đầu} lên/xuống {cuối} qua {n} kỳ." |
| R2 | tỷ lệ, max ≥ 1,5× trung bình | "{Tên} cao nhất {x}%, gấp {k} lần trung bình {tb}%." |
| R3 | đếm, top-2 chiếm ≥ 40% tổng | "{A} và {B} chiếm {p}% {metric_label} ({a}+{b}/{tổng})." |
| R4 | đếm, top-1 ≥ 1,5× top-2 | "{A} dẫn đầu với {a}, gấp {k} lần {B}." |
| R5 | còn lại | `None` |

**Highlight:** R2 → [tên max]; R3 → [A, B]; R4 → [A]; R1/R5 → `[]`.
**Reference:** trung bình cộng của y_key khi có ≥ 4 nhóm và không phải trục thời gian → `{"value": avg, "label": "Trung bình {v}"}`; ngược lại `None`.

- [ ] **Step 1: Viết test trước — mỗi luật một test + hai test "không bịa"**

```python
ROWS_CONC = [{"nhom": "Ban A", "n": 27}, {"nhom": "Ban B", "n": 23},
             {"nhom": "Ban C", "n": 8}, {"nhom": "Ban D", "n": 7}]


def test_concentration_names_both_leaders_and_their_share() -> None:
    takeaway, highlight, reference = build_story(
        ROWS_CONC, x_key="nhom", y_key="n", dim_label="ban chủ trì",
        metric_label="số hạng mục")
    assert takeaway == "Ban A và Ban B chiếm 77% số hạng mục (27+23/65)."
    assert highlight == ["Ban A", "Ban B"]
    assert reference == {"value": 16.25, "label": "Trung bình 16,3"}


def test_flat_distribution_has_no_story() -> None:
    rows = [{"nhom": f"Ban {i}", "n": 10} for i in range(6)]
    takeaway, highlight, _ = build_story(rows, x_key="nhom", y_key="n",
                                         dim_label="ban", metric_label="số hạng mục")
    assert takeaway is None      # không có gì đáng nói thì không nói
    assert highlight == []


def test_every_number_in_the_takeaway_comes_from_the_rows() -> None:
    """Bảo vệ chống bịa số: mọi cụm chữ số trong câu phải dẫn được về rows
    (giá trị, tổng, phần trăm hoặc bội số tính từ chúng)."""
```

(Viết thêm: R1 chuỗi thời gian, R2 tỷ lệ, R4 dẫn đầu, rows rỗng → `(None, [], None)`, y_key không phải số → `(None, [], None)`, 1 nhóm → `(None, [], None)`.)

- [ ] **Step 2:** chạy → FAIL (module chưa có).
- [ ] **Step 3: Viết `chart_story.py`.** Yêu cầu bắt buộc:
  - Số định dạng **vi-VN** (dấu phẩy thập phân, dấu chấm hàng nghìn) — dùng helper có sẵn nếu `backend/units.py` đã có, đừng viết lại.
  - Làm tròn %: số nguyên. Bội số: 1 chữ số thập phân.
  - Bỏ qua row có `y_key` không phải số (không coi là 0).
  - Không bao giờ raise: mọi nhánh lỗi → `(None, [], None)`.
- [ ] **Step 4:** chạy → PASS. `ruff` sạch.
- [ ] **Step 5: Commit** `feat(charts): deterministic takeaway title from the chart's own rows`

---

## Task 3: Gắn story vào biểu đồ PMO

**Files:**
- Modify: `ptsc-chat-data/backend/routers/_query_pipeline.py:698-720` (chỗ dựng `ChartConfig` cho PMO)
- Test: `ptsc-chat-data/tests/backend/test_pmo_analysis.py`

- [ ] **Step 1: Test** — với breakdown lệch (một ban áp đảo), `ChartConfig` trả về phải có `takeaway` chứa tên ban đó và `highlight` không rỗng; với breakdown phẳng, `takeaway is None` và tiêu đề mô tả cũ giữ nguyên.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** gọi `build_story(chart_rows, x_key=CHART_DIM_KEY, y_key=value_key, dim_label=dim_label, metric_label=value_label, is_ratio=bool(ratio_breakdown))` rồi truyền `takeaway/highlight/reference` vào `ChartConfig`. **Giữ nguyên `title` và `description` hiện tại** — takeaway là lớp thêm, không thay thế.
- [ ] **Step 4:** thêm `source_note`: `f"Nguồn: fact_dtl_obt_task · số liệu đến {snapshot} · n = {tổng}"`. Lấy `snapshot` từ chính overview đang dùng cho câu trả lời; **không truy vấn thêm**.
- [ ] **Step 5:** PASS. **Step 6: Commit** `feat(pmo): chart carries its own takeaway, highlight and source`

---

## Task 4: Gắn story vào biểu đồ dùng chung (4 template còn lại)

**Files:**
- Modify: `ptsc-chat-data/backend/insight.py` — `_fallback_chart_configs` (~1355) và nhánh dựng chart từ gợi ý LLM (~1299)
- Test: `ptsc-chat-data/tests/backend/test_pmo_shared_changes.py`

- [ ] **Step 1: Test shared-change** — một bộ rows heavy_industry cho ra `takeaway` khác `None`; và **test bảo vệ**: chart thiếu `unit_metadata` vẫn degrade thành bảng như cũ (trường mới không đi vòng qua validator).
- [ ] **Step 2:** FAIL. **Step 3:** gọi `build_story` ở cả hai nhánh, dùng `labels_map` cho `dim_label`/`metric_label`, `_x_is_time_axis(...)` cho `is_time_axis`, `metric_family_for_column(y) in ("ratio","percentage")` cho `is_ratio`. **Step 4:** PASS.
- [ ] **Step 5:** chạy `python scripts/verify_demo_9q_local.py` → **9/9**, và mechanical eval bọc trong `request_context_scope(RequestContext(org_id="mechanical_manufacturing"))` → 25/25.
- [ ] **Step 6: Commit** `feat(charts): takeaway titles for every template`

---

## Task 5: Nhóm "còn lại" — tổng trên biểu đồ khớp câu trả lời

Hôm nay `pmo_analysis` cắt `entries[:5]` cho fact pack (đúng, prompt phải ngắn) và biểu đồ **dùng lại đúng 5 dòng đó**. Biểu đồ phải vẽ nhiều hơn và phải cộng đủ.

**Files:**
- Modify: `ptsc-chat-data/backend/pmo_analysis.py` (`chart_from_pack`, `ratio_chart_from_pack`)
- Modify: `ptsc-chat-data/backend/routers/_query_pipeline.py` (truyền rows breakdown đầy đủ xuống)
- Test: `ptsc-chat-data/tests/backend/test_pmo_analysis.py`

- [ ] **Step 1: Test**

```python
def test_chart_rows_sum_to_the_answer_total() -> None:
    """27 ban, biểu đồ vẽ 8 + 1 nhóm gộp; tổng cột phải bằng tổng câu trả lời."""
    rows = chart_rows_with_others(BREAKDOWN_27, value_key="n", dim_key="nhom",
                                  dim_label="ban chủ trì", top_n=8)
    assert len(rows) == 9
    assert rows[-1]["nhom"] == "19 ban chủ trì còn lại"
    assert sum(r["n"] for r in rows) == sum(r["n"] for r in BREAKDOWN_27)
```

- [ ] **Step 2:** FAIL. **Step 3:** viết `chart_rows_with_others`:
  - sắp xếp giảm dần, giữ `top_n=8`, gộp phần còn lại thành **một** dòng `f"{k} {dim_label} còn lại"`.
  - **Chỉ gộp khi metric là đếm.** Với tỷ lệ, cộng dồn là sai → giữ top-N và **không** thêm dòng gộp; thay vào đó `description` phải nói rõ "n nhóm tỷ lệ cao nhất trong N" (đã có).
  - ≤ 9 nhóm thì không gộp gì cả.
- [ ] **Step 4:** PASS. **Step 5:** kiểm tra bằng tay trên local: hỏi "Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?" → tổng các cột = 389.
- [ ] **Step 6: Commit** `fix(pmo): chart total reconciles with the answer when groups are truncated`

---

## Task 6: FE — bar ngang tự động + direct labeling

**Files:**
- Modify: `ptsc-chat-data/frontend/src/components/ChartView.tsx`
- Test: `ptsc-chat-data/frontend/src/components/ChartView.test.tsx`

**Luật hướng** (hàm thuần, export để test):

```ts
export function resolveOrientation(
  config: { orientation?: 'vertical' | 'horizontal'; type: string; x_key: string },
  data: any[],
): 'vertical' | 'horizontal' {
  if (config.orientation) return config.orientation;          // backend nói thì nghe
  if (config.type !== 'bar') return 'vertical';
  const labels = data.map((r) => String(r?.[config.x_key] ?? ''));
  const longest = labels.reduce((m, l) => Math.max(m, l.length), 0);
  return longest > 12 || labels.length > 8 ? 'horizontal' : 'vertical';
}
```

- [ ] **Step 1: Test** `resolveOrientation`: nhãn "Ban Quản trị Nguồn nhân lực" → `horizontal`; 4 nhãn ngắn → `vertical`; backend ép `vertical` → tôn trọng; line/area luôn `vertical`.
- [ ] **Step 2:** FAIL. **Step 3:** implement + render `BarChart layout="vertical"` với `XAxis type="number"`, `YAxis type="category" dataKey={x_key} width={...}`.
  - **Bỏ `tickFormatter` cắt 14 ký tự ở nhánh ngang** — đó là toàn bộ lý do làm việc này. Bề rộng trục danh mục tính theo nhãn dài nhất, chặn trên ~220px, quá thì mới cắt.
  - Nhãn giá trị `position="right"`, `CartesianGrid horizontal={false}`.
- [ ] **Step 4: Direct labeling** — khi `showValueLabels` bật: ẩn trục giá trị (`<YAxis hide />` / `<XAxis hide />` tương ứng) và bỏ lưới. Khi không đủ chỗ cho nhãn (>14 nhóm) thì ngược lại: giữ trục, bỏ nhãn. **Không bao giờ hiển thị cả hai.**
- [ ] **Step 5: Legend** — 1 chuỗi thì không render `<Legend>`.
- [ ] **Step 6:** test PASS, `npx tsc --noEmit`, `npm run build`.
- [ ] **Step 7: Commit** `feat(charts): horizontal bars for long category names, direct labeling`

---

## Task 7: FE — palette kể chuyện

**Files:** `ChartView.tsx`, `ChartView.test.tsx`

- [ ] **Step 1: Test** hàm thuần `barFill(row, index, { highlight, chartColors })`:
  - có `highlight`: nhóm được nhấn → `var(--color-viz-1)`; nhóm khác → `var(--color-viz-neutral)`.
  - không `highlight` + 1 chuỗi: **màu ổn định theo tên nhóm** (hash tên → index), gọi hai lần với thứ tự row khác nhau vẫn ra cùng màu cho cùng tên.
  - nhóm gộp "… còn lại" **luôn** trung tính.
  - nhiều chuỗi: giữ nguyên vòng màu như hiện nay (không đổi hành vi cũ).
- [ ] **Step 2:** FAIL. **Step 3:** implement; thêm token `--color-viz-neutral` vào theme CSS (một xám xanh nhạt, kiểm tra cả light/dark).
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(charts): one accent for the point being made, stable colours per category`

---

## Task 8: FE — đường tham chiếu, chân nguồn, tiêu đề hành động

**Files:** `ChartView.tsx`, `ResultPanel.tsx:661-695`, test cả hai

- [ ] **Step 1: Test**
  - `ChartView` có `config.reference` → render `<ReferenceLine>` với nhãn; không có → không render gì.
  - `ResultPanel`: có `takeaway` → **takeaway là dòng tiêu đề (h3)**, `title` cũ tụt xuống dòng phụ trước `description`; không có `takeaway` → giao diện y hệt hôm nay.
  - `source_note` render ở chân card, cỡ chữ nhỏ, màu `text-ink-faint`.
  - Text đi qua `sanitizeDisplayText` giống `title`/`description` hiện tại.
- [ ] **Step 2:** FAIL. **Step 3:** implement (`ReferenceLine` import từ `recharts`, `strokeDasharray="4 4"`, nhãn bên phải). **Step 4:** PASS.
- [ ] **Step 5:** kiểm tra bằng mắt trên local 3 câu PMO (scalar_count, count_by_dim, ratio) + 1 câu heavy. **Step 6: Commit** `feat(charts): takeaway heading, reference line and source footnote`

---

## Task 9: FE — copy biểu đồ thành PNG

**Files:** `ptsc-chat-data/frontend/src/lib/chartExport.ts` (mới) + test, `ChartView.tsx`

- [ ] **Step 1: Test** phần thuần: `svgToDataUrl(svgElement, { width, height, background })` trả về chuỗi `data:image/svg+xml;...` có nhúng `width/height` và **không** chứa `<foreignObject>`.
- [ ] **Step 2:** FAIL. **Step 3:** implement `copyChartToPng(container)`:
  - `XMLSerializer` → data URL → `Image` → `canvas` (devicePixelRatio ×2) → `canvas.toBlob`.
  - nền **trắng đục** (dán vào slide không bị trong suốt), thêm dòng `source_note` vào đáy ảnh.
  - `navigator.clipboard.write` khi có; **không có thì tải file `.png`** — không được im lặng thất bại.
- [ ] **Step 4:** nút nhỏ góc phải card (icon + tooltip "Sao chép biểu đồ"), chỉ hiện khi hover/focus, có `aria-label`. **Step 5:** PASS + `npm run build`.
- [ ] **Step 6: Commit** `feat(charts): copy a chart as PNG for slides`

---

## Task 10: Biểu đồ trong bản xuất báo cáo giao ban

**Files:**
- Modify: `ptsc-chat-data/backend/pmo_meeting_brief.py`
- Test: `ptsc-chat-data/tests/backend/test_pmo_p1.py`

- [ ] **Step 1: Test** — HTML xuất ra chứa đúng **một** `<svg>`; mọi giá trị trong SVG khớp số mục của 6 phần (01–06) đã render; nhãn được `html.escape`; **không** tải asset ngoài.
- [ ] **Step 2:** FAIL. **Step 3:** viết `_section_bar_svg(counts)` sinh SVG bar **ngang** thuần Python (không thư viện): 6 thanh, nhãn trái, giá trị cuối thanh, navy `#1E3A5F`, nền trắng, `width=100%` + `viewBox`. Đặt ngay dưới lưới KPI, trước mục 01.
  - Số lấy **từ chính các mục đã đếm để render**, không truy vấn thêm → không thể lệch.
- [ ] **Step 4:** PASS. **Step 5:** xuất thử 2 ban, mở bằng trình duyệt, in thử A4 (biểu đồ không được cắt ngang trang). **Step 6: Commit** `feat(pmo): the exported brief carries a chart of its own sections`

---

## Task 11: Gates + bàn giao

- [ ] **Step 1:** bump `CACHE_KEY_VERSION = "sql-v117-chart-grammar"`, `rm -rf ptsc-chat-data/.cache/`.
- [ ] **Step 2:** chạy **toàn bộ** gates, dán kết quả thật vào note bàn giao:
  1. `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402`
  2. `pytest tests/backend -q` (≥ 2035 + test mới)
  3. `cd frontend && eval "$(fnm env)" && fnm exec --using=v22.18.0 npm run test:run` (≥ 210 + test mới) và `npm run build`
  4. `python scripts/check_schema_sync.py --all`
  5. `python scripts/verify_demo_9q_local.py` → **9/9**
  6. mechanical eval bọc `request_context_scope(RequestContext(org_id="mechanical_manufacturing"))` → 25/25
  7. `python tests/eval/pmo_task_tracking_eval.py --strict-all` → **70/70**
- [ ] **Step 3:** chụp 4 ảnh trước/sau (PMO count_by_dim, PMO ratio, heavy, bản xuất giao ban) đính vào note.
- [ ] **Step 4:** viết `GTM strategy/21-handback-chart-grammar-<ngày>.md`: mục **Shared changes** liệt kê từng thay đổi dùng chung + test bảo vệ; mục **Đã không làm** nêu rõ phương án B chưa động tới.
- [ ] **Step 5:** push `feature/pmo-task-tracking`. **Không** mở PR vào v7.

---

## Tiêu chí nghiệm thu (CTO sẽ kiểm đúng những điểm này)

1. Hỏi "Mỗi ban chủ trì đang phụ trách bao nhiêu nhiệm vụ?" → nhãn ban **hiện đủ chữ**, và **tổng các cột = 389**.
2. Câu có phân bố lệch → tiêu đề là một **kết luận có số**, và mọi số trong đó dò được về chính rows của biểu đồ.
3. Phân bố phẳng → **không** có tiêu đề hành động bịa ra; quay về tiêu đề mô tả.
4. Mỗi biểu đồ có nguồn + mốc dữ liệu.
5. Nhấn màu đúng nhóm mà câu trả lời đang nói tới; nhóm "còn lại" luôn xám.
6. Copy PNG dán được vào Keynote/PowerPoint, nền trắng, có dòng nguồn.
7. Bản xuất giao ban có biểu đồ, in A4 không vỡ.
8. Demo heavy 9/9, mechanical 25/25, PMO 70/70 — template khác không vỡ.
