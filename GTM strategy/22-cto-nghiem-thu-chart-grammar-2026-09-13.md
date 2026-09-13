# 22 · CTO nghiệm thu — Chart grammar (brief 20)

**Ngày:** 2026-09-13 · **Nhánh:** `feature/pmo-task-tracking` · **Dev HEAD:** `53f3cdc` · **Sau khi CTO sửa:** xem commit cuối

**Kết luận: NHẬN, sau 7 sửa inline của CTO.** Kiến trúc của dev đúng brief (hợp đồng additive, story tất định, không thêm bề mặt LLM), nhưng có **2 lỗi làm sai nội dung hiển thị** và **1 lỗi làm hỏng hẳn tính năng copy PNG** — cả ba chỉ lộ ra khi chạy trên dữ liệu thật/trình duyệt thật, không lộ qua unit test.

## Việc dev báo NOT_RUN, CTO đã chạy

| Gate | Dev | CTO |
|---|---|---|
| PMO golden live `--strict-all` | NOT_RUN | **P0 37/37 · P1 33/33 (70/70)** trên backend :8010 + Postgres local |
| UAT trình duyệt + bản in | NOT_RUN | Đã chạy trên `localhost:5173`, có ảnh trong phần dưới |
| Bản xuất giao ban | unit test | Đã xuất thật: **1 SVG**, 6 thanh = 27/11/9/6/9/28, **không asset ngoài** |

Handback trung thực về giới hạn bằng chứng — đó là cách báo cáo đúng, ghi nhận.

## Lỗi CTO sửa inline

### 1. Thanh "còn lại" bị đọc thành nhóm dẫn đầu (SAI NỘI DUNG)
Chart PMO cắt top-8 rồi gộp phần đuôi. Dev truyền **cả dòng gộp** vào `build_story`, nên trên dữ liệu thật câu kết luận là:

> "19 ban chủ trì còn lại và Ban 1 chiếm 63% Số hạng mục (264+28/461)."

và thanh "còn lại" được **tô màu nhấn**. Đó là mô tả *chỗ cắt biểu đồ*, không phải phát hiện về nghiệp vụ.
**Sửa:** thêm tham số `aggregate_labels` — dòng gộp vẫn tính vào **tổng** (phần trăm phải lấy trên toàn bộ dân số) nhưng không bao giờ được xếp hạng, được nhấn, hay kéo đường trung bình. `pmo_analysis` xuất `is_aggregate_label()` để nơi viết nhãn và nơi đọc nhãn dùng chung một định nghĩa.

### 2. Đường "Trung bình" trên biểu đồ đã cắt là trung bình của nhóm dẫn đầu (SAI SỐ)
Trung bình 8 thanh vẽ ra ≠ trung bình 27 ban, trong khi nhãn ghi "Trung bình".
**Sửa:** biểu đồ có dòng gộp thì **không vẽ đường trung bình**. Thà không có đường còn hơn một đường tâng bốc.

### 3. Ngưỡng "tập trung" quá chặt → tính năng gần như không bao giờ chạy
Luật R3 yêu cầu top-2 ≥ 40% tổng. Với 19–27 ban, điều đó gần như không xảy ra, nên **mọi biểu đồ PMO đều không có tiêu đề hành động** — đúng thứ chủ đầu tư đã hình dung lại rơi mất ("Ban NCPT và QTNL chiếm 26%" bị ngưỡng 40% loại).
**Sửa:** so với **phần chia đều**, không chỉ so với 40%: hai nhóm giữ ≥ 2× phần đều của chúng là tập trung thật. 19 ban → phần đều của một cặp là 21%, nên 26% là tin tức; 6 nhóm chia đều 33% thì vẫn im lặng. `group_count` (số nhóm biểu đồ **bao phủ**, không phải số thanh vẽ ra) được truyền từ cả hai nơi gọi.
**Kết quả trên dữ liệu thật:** *"Ban Nghiên cứu Phát triển và Chuyển đổi số và Ban Quản trị Nguồn nhân lực chiếm 26% số nhiệm vụ quá hạn (7+7 trong tổng 54)."*

### 4. Copy PNG cho ra biểu đồ ĐEN TUYỀN (hỏng tính năng)
Recharts tô bằng biến CSS (`fill="var(--color-viz-1)"`). SVG tách ra khỏi trang được rasterize trong document riêng, nơi biến đó không tồn tại → mọi thanh thành đen. Đo trực tiếp trên trình duyệt, lấy pixel giữa thanh đầu tiên:

| | pixel | |
|---|---|---|
| bản dev | `rgb(0,0,0)` | đen tuyền |
| sau sửa | `rgb(12,30,51)` | khớp màu thật trên màn hình |

**Sửa:** copy **computed paint** của từng node sống sang node clone trước khi serialize.

### 5. Nhãn hai dòng đè lên nhau khi nhiều nhóm
19 ban trong ~300px → mỗi dải ~10px, nhãn 2 dòng (22px) chồng lên nhau. **Sửa:** chỉ xuống dòng khi ≤ 9 nhóm; đông hơn thì một dòng. Mất chữ còn hơn chồng chữ.

### 6. Biểu đồ một chuỗi bị tô 6 màu cầu vồng
Đây là **lỗi trong brief của CTO** (Task 7 yêu cầu "màu ổn định theo tên nhóm"): màu khác nhau ngụ ý màu có nghĩa, mà ở bảng xếp hạng một chuỗi thì nó không có nghĩa gì. **Sửa:** một chuỗi = một màu, cho tới khi có `highlight`; "còn lại" luôn xám.

### 7. Nguồn dữ liệu ghi "kỳ dữ liệu hiện tại" (vô nghĩa)
Câu trả lời dạng đếm không có cột ngày, nên regex của dev luôn rơi vào chuỗi độn.
**Sửa:** một `MAX(updated_at)` cho mỗi org mỗi tiến trình (snapshot chỉ đổi khi nạp lại dữ liệu), in dd/mm/yyyy như bản xuất giao ban. Không xác định được ngày thì **bỏ hẳn vế ngày** — dòng nguồn không được nói điều người đọc không kiểm chứng được.
**Kết quả:** `Nguồn: fact_dtl_obt_task · số liệu đến 21/08/2026 · n = 54`.

### Thêm một lỗi tiềm ẩn đã chặn
`chart_from_pack` dùng rows của breakdown nhưng giữ nhãn chiều của fact pack. Hôm nay hai thứ luôn trùng (breakdown chỉ sinh cho `scalar_count`), nhưng khi chúng khác nhau thì biểu đồ sẽ mang nhãn một chiều và vẽ dữ liệu của chiều khác. Đã chặn bằng điều kiện `_PACK_KEYS[dim] == best`.

## Gate CTO tự chạy sau khi sửa

| Gate | Kết quả |
|---|---|
| ruff | PASS |
| `pytest tests/backend -q` | **2054 passed / 26 skipped** (baseline dev 2051 đã xác nhận lại trên máy CTO trước khi sửa) |
| Vitest Node 22 | **222 passed / 37 files** |
| `tsc --noEmit` + `npm run build` | PASS |
| `check_schema_sync.py --all` | 41 bảng / 5 template |
| `verify_demo_9q_local.py` | **9/9** |
| mechanical eval (scoped) | **25/25** |
| PMO golden `--strict-all` | **70/70** |

## Nghiệm thu theo 8 tiêu chí của brief 20

1. Tên ban hiện đủ — **đạt** (≤9 nhóm: 2 dòng đầy đủ; đông hơn: 1 dòng, tên dài nhất cắt cuối).
2. Tiêu đề là kết luận có số, mọi số dò được về rows — **đạt** (sau sửa #3).
3. Phân bố phẳng không bịa kết luận — **đạt** ("Mỗi ban chủ trì…" 27 nhóm → không có tiêu đề hành động, đúng, vì phân bố đó phẳng thật).
4. Nguồn + mốc dữ liệu — **đạt** (sau sửa #7).
5. Nhấn đúng nhóm, "còn lại" luôn xám — **đạt** (sau sửa #1, #6).
6. Copy PNG dán được vào slide — **đạt** (sau sửa #4, đo pixel).
7. Bản xuất giao ban có biểu đồ — **đạt**.
8. Template khác không vỡ — **đạt** (9/9 và 25/25).

## Chưa làm / còn nợ

- Phương án B (stacked / bullet / waterfall / lollipop) — chưa động, đúng phạm vi.
- Chart PNG chưa nhúng tiêu đề hành động vào ảnh (chỉ có dòng nguồn). Cân nhắc khi làm B.
- Biểu đồ tỷ lệ khi mọi nhóm đều 100% vẫn vẽ đường "Trung bình 100%" — đúng nhưng vô ích; không chặn.

## Ghi chú test bị sửa kỳ vọng

Hai test của dev chốt đúng chuỗi độn `"số liệu đến kỳ dữ liệu hiện tại"`. Sửa #7 bỏ chuỗi đó, nên kỳ vọng được viết lại thành hợp đồng mới: có snapshot → `21/08/2026` (định dạng như bản xuất giao ban); không xác định được → **bỏ hẳn vế ngày**. Không có test nào bị nới lỏng để chạy qua.
