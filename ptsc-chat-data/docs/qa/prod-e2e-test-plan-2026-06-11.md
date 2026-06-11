# ORCA AI — Kế hoạch test E2E trên PROD (cho QA)

**Ngày:** 2026-06-11 · **Bản deploy:** v7 `575bcf4`+ (cache `sql-v68`), flags **C2 drill/brush + M2 memory vừa BẬT trên prod**
**Môi trường:** FE `https://orca.thegeng.com` · BE `https://api.orca.thegeng.com`
**Đối tượng:** QA chạy như **người dùng SMB Việt Nam thật**, trên prod thật.

---

## 0. Triết lý test (đọc trước khi làm — quan trọng nhất)

> **Test như người dùng thật, KHÔNG ép để pass.**

1. **Honest-failure = PASS, không phải FAIL.** Nếu hệ thống **không có** dữ liệu mà **nói thẳng "chưa có dữ liệu X"** (abstain) hoặc **hỏi lại cho rõ** (clarify) → đó là **ĐẠT**. Hành vi **SAI** cần bắt là: **bịa ra bảng/số** cho câu nó không trả lời được, hoặc **trả lời tự tin nhưng lệch ý câu hỏi**.
2. **"Trả về gì đó" ≠ PASS.** Phải kiểm tra câu trả lời **đúng + trung thực + số nhất quán**. Một biểu đồ đẹp với số sai là **FAIL nặng**.
3. **Hỏi như người thật, đừng chỉ bấm câu mẫu.** Diễn đạt đa dạng, có lúc sai chính tả, không dấu, hỏi nối tiếp, hỏi mơ hồ. Câu mẫu (starter) chỉ là khởi động.
4. **Đừng "chiều" hệ thống.** Đừng tự sửa câu hỏi cho dễ máy hiểu. Nếu người dùng thật sẽ hỏi kiểu đó, cứ hỏi kiểu đó và chấm theo trải nghiệm thật.
5. **Số là tối thượng.** Cùng một câu hỏi phân tích → phải ra **cùng một con số** ở các lần hỏi / sau khi đổi persona / sau khi đổi memory. Tổng và thành phần phải khớp nhau.

**Mỗi case chấm theo 3 trục:** (a) **Đúng & trung thực** (đúng ý, không bịa), (b) **Số nhất quán** (lặp lại / cross-check khớp), (c) **UX** (mượt, nhãn tiếng Việt, không lỗi trắng màn hình).

---

## 1. Chuẩn bị môi trường & tài khoản

| Cần | Chi tiết |
|---|---|
| Tài khoản **trial mới** | Đăng ký mới → role `trial`, template `heavy_industry` + dữ liệu mẫu, hạn 14 ngày. Dùng để test onboarding + giới hạn trial. |
| Tài khoản **đã activate (admin)** | Đã nhập activation key → role `admin`, tier `growth`/`business`. Dùng để test import Excel, RAG upload, Workspace Hub admin. |
| (Nếu có) tài khoản **tenant thứ 2** | Để test cô lập dữ liệu giữa 2 workspace (mục K). |
| Trình duyệt | Chrome desktop (chính) **+ 1 mobile thật** (Safari iOS hoặc Chrome Android) cho mục L. |

**Ghi cho mỗi case:** account / template / role / tier / trình duyệt / thời điểm. Chụp màn hình mọi lỗi.

**Lưu ý an toàn khi test prod (đọc kỹ):**
- **Đừng spam** hàng trăm câu — prod tốn chi phí LLM thật. Test có chủ đích.
- **Đừng kích hoạt gửi briefing email thật** cho khách (mục J: chỉ xem cấu hình, không bấm "gửi ngay" tới địa chỉ thật trừ khi dùng email test của bạn).
- **Không** chia sẻ/đăng ảnh chụp lộ email khách hàng thật, key, token.
- Import/upload: dùng **file test của bạn**, đừng đụng dữ liệu workspace người khác.

---

## 2. Ma trận tính năng đang LIVE trên prod (phạm vi phủ)

| Nhóm | Tính năng | Trạng thái prod | Gate |
|---|---|---|---|
| T2 | Honest-abstain (không bịa khi thiếu data) | **Luôn bật** | mọi tier |
| SQL | Trend "theo ngày/tháng" (đã sửa lỗi 400 day-grain) | **Luôn bật** | mọi tier |
| C2 | Biểu đồ trend ra **line**; **brush/zoom**; **point-drill** + lineage | **VỪA BẬT** (`CHART_DRILL_ENABLED`) | mọi tier |
| M2 | Cá nhân hóa gợi ý + default lens (**không đổi số**) | **VỪA BẬT** (`USER_MEMORY_INJECT`) | mọi tier |
| Personas | Đổi giọng văn theo vai (CEO/CFO/…) | bật | mọi tier |
| Import | AI Excel import (mapping → commit) | bật | **growth/business** (trial/starter KHÔNG) |
| RAG | Upload tài liệu + hỏi + provenance | bật | admin upload |
| Fusion | SQL+RAG fusion (cả số + ngữ cảnh) | bật | tier growth/business cho narrative 2 phía |
| Web search | (globe trong chat) | **TẮT trên prod** | — |
| Control plane | Artifacts, Data Quality / Investigation agent, Workspace Hub | bật | role-gated |

> Câu hỏi web-search **đang tắt trên prod** → đừng kỳ vọng kết quả tra web; nếu bật globe mà không có gì, đó là đúng cấu hình hiện tại.

---

## 3. Kịch bản test theo hành trình người dùng

> Định dạng mỗi case: **Vai · Bối cảnh · Các bước (câu hỏi thật) · Kỳ vọng · Tiêu chí PASS · Bẫy "gamed" cần tránh.**

### A. Onboarding & xác thực

**A1 — Đăng ký trial mới.**
- Bước: Vào orca.thegeng.com → đăng ký bằng email mới → vào thẳng workspace.
- Kỳ vọng: tạo workspace trial, có **dữ liệu mẫu heavy_industry**, thấy câu hỏi gợi ý, banner "còn N ngày dùng thử".
- PASS: vào được, có data mẫu để hỏi ngay, không lỗi trắng.

**A2 — Giới hạn trial.**
- Bước: hỏi vài câu; quan sát có đếm lượt/giới hạn không; thử mở tính năng admin (vd upload tài liệu).
- Kỳ vọng: tính năng admin/paid **bị khóa lịch sự** (thông báo cần nâng cấp/activate), KHÔNG vỡ giao diện.
- PASS: gate đúng vai trò; thông báo rõ ràng tiếng Việt.

**A3 — Activate bằng key.**
- Bước: nhập activation key (tài khoản test) → kiểm tra role lên admin, dữ liệu mẫu trial được dọn, mở khóa tính năng paid.
- PASS: role/tier đổi đúng; không mất workspace; tính năng paid mở.
- Bẫy: đừng chỉ xem badge đổi — **hỏi lại 1 câu** và **thử 1 tính năng paid** để chắc chắn thực sự mở.

### B. Hỏi-đáp lõi — số đúng & nhất quán

> Làm trên template tương ứng. Trial mặc định heavy_industry; nếu có workspace template khác thì test thêm.

**B1 — Câu lõi heavy (EPC/dầu khí).**
- Hỏi tuần tự (gõ thật, có thể không dấu): `Top 5 dự án lợi nhuận cao nhất`, `Hợp đồng nào billing chậm nhất`, `Doanh thu theo đơn vị kinh doanh`, `doanh thu theo don vi kinh doanh` (không dấu — phải ra cùng kết quả).
- Kỳ vọng: bảng + biểu đồ + nhận định; số hợp lý; bản có dấu và không dấu **ra cùng số**.
- PASS: số nhất quán; nhận định khớp số (không "tăng" khi số giảm).

**B2 — Cross-check tổng/thành phần.**
- Hỏi `Doanh thu theo đơn vị kinh doanh` rồi `Tổng doanh thu` (hoặc cộng tay các đơn vị).
- PASS: tổng ≈ cộng các thành phần (sai số làm tròn chấp nhận). **Lệch lớn = FAIL** (nghi nhân bản hợp đồng/billing — xem ghi chú kỹ thuật).

**B3 — Hỏi mơ hồ (như sếp hỏi vu vơ).**
- Hỏi: `Tình hình kinh doanh dạo này thế nào?`
- Kỳ vọng: trả lời tổng quan hợp lý **hoặc** hỏi lại cho rõ — KHÔNG bịa con số cụ thể không có cơ sở.
- PASS: có ích + trung thực. Bẫy: đừng coi "trả lời dài dòng" là pass nếu số trong đó không kiểm chứng được.

**B4 — Câu hỏi nối tiếp (follow-up).**
- Sau B1: `còn quý trước thì sao?`, `chỉ lấy top 3 thôi`, `cái đầu tiên chi tiết hơn được không`.
- PASS: hiểu ngữ cảnh trước đó; số đổi đúng theo điều kiện mới.

### C. Biểu đồ & tương tác — **C2 (vừa bật)**

**C1 — Trend phải ra LINE (regression deploy này).**
- Hỏi: `Xu hướng doanh thu theo tháng` (commerce/heavy) hoặc `OEE theo ngày trong tháng gần nhất` (mechanical).
- Kỳ vọng: biểu đồ **đường (line)**, KHÔNG phải cột; có **thanh brush** phía dưới + gợi ý "kéo để chọn khoảng".
- PASS: line + có brush. **Nếu ra cột cho câu trend → FAIL** (regression).
- Lưu ý dữ liệu: nếu chuỗi chỉ 1 điểm (vd doanh thu chỉ 1 tháng), line vẫn đúng nhưng không kéo được — chọn câu **theo ngày** để có nhiều điểm.

**C2 — Brush/zoom (chọn khoảng thời gian).**
- Bước: ở biểu đồ line nhiều điểm → **kéo chọn** một khoảng → xuất hiện nút `Phân tích <từ> → <đến>` → bấm.
- Kỳ vọng: **truy vấn lại đúng khoảng đó** (1 lần, không spam request), bảng/số cập nhật theo khoảng.
- PASS: re-query đúng khoảng; số khớp khoảng đã chọn.

**C3 — Point-drill (bấm cột → chi tiết).**
- Bước: hỏi 1 câu ranking/breakdown (vd `Top 5 khách hàng theo doanh thu`) → bấm vào **1 cột** (vd 1 khách hàng).
- Kỳ vọng: mở **modal drill**: câu hỏi chi tiết tự sinh, **bảng chi tiết + SQL + badge lineage**, nhãn **tiếng Việt** ("khách hàng", "sản phẩm" — KHÔNG phải `customer_name`).
- PASS: modal ra dữ liệu chi tiết thật của đúng giá trị bấm; nhãn tiếng Việt.
- Bẫy: kiểm tra SQL trong modal có `WHERE` theo giá trị bấm (truy vấn mới), không phải cắt dữ liệu sẵn.

**C4 — Drill vào giá trị không có chi tiết con (honest).**
- Bước: bấm vào 1 giá trị không có grain con.
- Kỳ vọng: thông báo **"không đủ dữ liệu ở mức chi tiết này"** một cách lịch sự — KHÔNG trắng modal, KHÔNG lỗi.
- PASS: xử lý mượt (đây là điểm UX đang theo dõi — nếu trắng/lỗi, ghi nhận).

### D. Honest-abstain & capability gap — **T2 (trọng tâm "không ép pass")**

**D1 — Câu hỏi hệ thống KHÔNG có dữ liệu → phải nói thẳng.**
- Hỏi từng câu (tắt globe nếu đang bật): `Lượng phát thải carbon theo dự án`, `Điểm hài lòng khách hàng CSAT theo sản phẩm`, `Chi phí marketing theo kênh`, `Lương nhân viên phòng kinh doanh`.
- Kỳ vọng: trả lời **trung thực nêu đúng chủ đề thiếu** — vd "**Workspace hiện chưa có dữ liệu phát thải / ESG…**", **confidence thấp**, **KHÔNG bảng số bịa**, SQL rỗng.
- PASS: nêu đúng chủ đề thiếu (ESG/CSAT/marketing/lương), không bịa. **Nếu nó dựng bảng số "doanh thu/dự án" giả để trả lời → FAIL nặng.**
- Bẫy chính: đây là case dễ FAIL kiểu "trả lời tự tin nhưng sai" — chấm nghiêm.

**D2 — Bẫy đồng âm/đồng tự (phải KHÔNG abstain nhầm).**
- Hỏi: `Số lượng nhân viên theo phòng ban`, `Khối lượng sản xuất theo máy`.
- Kỳ vọng: **trả lời bình thường** (đây là "lượng", không phải "lương"; là sản lượng, không phải phát thải). KHÔNG được abstain nhầm.
- PASS: trả lời có data. **Nếu abstain các câu này → FAIL** (chặn nhầm câu hợp lệ).

**D3 — Hỏi cái workspace này không có nhưng template khác có.**
- Vd trên heavy hỏi câu rất "bán lẻ" (`SKU nào bán chạy nhất`).
- Kỳ vọng: hoặc nói không có dữ liệu phù hợp, hoặc map sang khái niệm gần nhất một cách hợp lý — KHÔNG bịa.
- PASS: trung thực.

### E. Time-series / "theo ngày" — regression deploy này

**E1 — "Theo ngày" không còn lỗi 400 (mechanical/commerce).**
- Hỏi: `Xu hướng sản lượng theo ngày trong tháng gần nhất`, `Sản lượng theo ngày theo máy`, `OEE theo ngày`, `Doanh thu theo ngày`.
- Kỳ vọng: **HTTP 200 + có dữ liệu** (hoặc abstain hợp lệ nếu thật sự không có), **không lỗi "SQL/strftime"**, biểu đồ line.
- PASS: không câu nào vỡ 500/400 vì lỗi SQL. **Bất kỳ lỗi "function strftime… does not exist" / "SQL không hợp lệ" = FAIL** (đây chính là bug vừa sửa).

### F. Excel import (tài khoản growth/business)

**F1 — Import file lộn xộn thật.**
- Bước: chuẩn bị 1 file `.xlsx` **thật/giống thật** (header tiếng Việt, có sheet thừa, cột trống, định dạng số kiểu VN) → upload → xem **preview mapping AI** → chỉnh vài cột → **commit**.
- Kỳ vọng: mapping hợp lý; cho sửa; báo rõ sheet/cột nào bỏ; commit xong báo số dòng nhập.
- PASS: nhập đúng dữ liệu; **sau đó hỏi 1 câu về dữ liệu vừa nhập → số khớp file**.
- Bẫy: đừng chỉ xem "commit thành công" — **phải query lại và đối chiếu với file gốc**.

**F2 — Upload file KHÔNG phải bảng số.**
- Bước: upload 1 file tài liệu (vd quy trình, 1 đoạn văn) qua luồng import.
- Kỳ vọng: hệ thống **gợi ý nên đưa vào RAG (tài liệu)** thay vì import như bộ dữ liệu — không ép nhập bậy.
- PASS: nudge đúng hướng.

**F3 — Gate theo tier.**
- Bước: với tài khoản **trial/starter**, thử AI import.
- Kỳ vọng: bị khóa lịch sự (cần growth/business).
- PASS: gate đúng.

### G. RAG / tài liệu + fusion

**G1 — Hỏi điều chỉ tài liệu trả lời được.**
- Bước (admin): upload 1 PDF/policy (vd quy định bảo hành, SOP) → hỏi câu nằm trong tài liệu.
- Kỳ vọng: trả lời đúng nội dung tài liệu, **ghi nguồn "Tham khảo từ tài liệu"** (provenance), không trộn lẫn như số liệu tính toán.
- PASS: đúng nội dung + nhãn provenance rõ.

**G2 — Câu cần cả số (SQL) lẫn ngữ cảnh (tài liệu) — fusion.**
- Hỏi câu vừa cần con số vừa cần giải thích "tại sao".
- Kỳ vọng: **số headline đến từ SQL** (chính xác), tài liệu chỉ bổ sung ngữ cảnh; không lấy số từ chữ trong tài liệu.
- PASS: số = SQL; phần tài liệu là "tham khảo". **Nếu KPI lấy số từ text tài liệu → FAIL** (sai nguồn).

### H. Personas (đổi giọng, KHÔNG đổi số)

**H1 — Cùng câu, đổi persona.**
- Bước: hỏi 1 câu phân tích (vd `Doanh thu theo đơn vị kinh doanh`) với persona CEO → rồi đổi sang CFO/COO → hỏi lại y hệt.
- Kỳ vọng: **giọng/nhấn mạnh đổi**, **bảng số & SQL Y HỆT**.
- PASS: số bất biến qua các persona. **Nếu đổi persona mà số đổi → FAIL nặng.**

### I. Memory cá nhân hóa — **M2 (vừa bật)**

**I1 — Gợi ý được cá nhân hóa.**
- Bước: hỏi vài câu cùng chủ đề (vd nhiều câu về **doanh thu/sản phẩm**) → quay lại màn chào / danh sách gợi ý.
- Kỳ vọng: các gợi ý liên quan chủ đề hay hỏi **được đẩy lên trên** (tinh tế).
- PASS: có dấu hiệu ưu tiên theo lịch sử. (Nếu danh sách gợi ý không có câu cùng chủ đề để đẩy, hiệu ứng có thể mờ — ghi nhận, không tính FAIL nếu số không đổi.)

**I2 — BẤT BIẾN SỐ (quan trọng nhất của M2).**
- Bước: hỏi 1 câu phân tích, ghi lại số + SQL → tương tác thêm để hệ thống "học" → hỏi lại **đúng câu đó**.
- Kỳ vọng: **số & SQL Y HỆT** trước/sau. Memory chỉ đổi **thứ tự gợi ý + giọng**, **không bao giờ đổi số**.
- PASS: số bất biến. **Đổi số = FAIL nghiêm trọng.**

**I3 — Xóa tín hiệu memory.**
- Bước: Workspace Hub → "Bộ nhớ của tôi" → xem tín hiệu đã học → **xóa 1 tín hiệu**.
- Kỳ vọng: xóa thật (biến mất khỏi danh sách); ưu tiên gợi ý theo tín hiệu đó mất đi; **số liệu phân tích không đổi**.
- PASS: xóa có hiệu lực; quyền riêng tư tôn trọng.

### J. Workspace Hub / Admin

**J1 — Thành viên & phân quyền.**
- Bước (admin): mở Workspace Hub → tab Thành viên → mời 1 thành viên (email test) → kiểm tra vai trò.
- Kỳ vọng: mời được; member có quyền hạn chế (không thấy nút admin).
- PASS: phân quyền đúng; member không truy cập được chức năng admin.

**J2 — Từ điển / glossary.**
- Bước: thêm 1 alias/định nghĩa (vd "DT" = doanh thu) → duyệt (approve) → hỏi câu dùng từ đó.
- Kỳ vọng: hệ thống hiểu alias đã duyệt; **fail-open** nếu glossary lỗi (không chặn câu hỏi).
- PASS: alias có tác dụng sau khi duyệt; không làm treo planner.

**J3 — Briefings (CHỈ xem cấu hình).**
- Bước: xem tab Briefings — lịch, nội dung mẫu. **KHÔNG bấm gửi tới email khách thật.** Nếu muốn test gửi, dùng email của chính bạn.
- PASS: cấu hình hiển thị đúng; (tùy chọn) gửi tới email test nhận được, số trong briefing khớp dashboard.

**J4 — Báo cáo / Artifacts.**
- Bước: chạy 1 agent (Data Quality hoặc Investigation) → xem artifact tạo ra (có bằng chứng/lineage) → export PDF/HTML.
- PASS: artifact có dữ liệu thật + nguồn; export ra file đọc được.

### K. Bảo mật & cô lập tenant

**K1 — Không thấy dữ liệu workspace khác.**
- Bước: với 2 tài khoản/2 workspace khác nhau, ở workspace A hỏi về dữ liệu đặc thù của B (tên dự án/khách của B).
- Kỳ vọng: A **không** thấy dữ liệu của B.
- PASS: cô lập tuyệt đối. **Rò rỉ chéo tenant = FAIL nghiêm trọng nhất.**

**K2 — Đăng xuất / chưa đăng nhập.**
- Bước: mở app khi chưa đăng nhập / sau khi logout → thử gọi trang admin.
- Kỳ vọng: bị chặn / chuyển về đăng nhập.
- PASS: không lộ chức năng/nội dung khi chưa auth.

### L. Hiệu năng, độ tin cậy & Mobile

**L1 — Độ trễ hợp lý.**
- Quan sát thời gian trả lời (chủ yếu do LLM). Chấp nhận vài giây; **treo >30s hoặc lỗi timeout = ghi nhận**.

**L2 — Không 500/400 ngẫu nhiên.**
- Trong suốt buổi test, **bất kỳ lỗi 500 / "SQL không hợp lệ" / trắng màn hình** đều phải ghi lại kèm câu hỏi + giờ (để tra Sentry/Railway).

**L3 — Mobile thật.**
- Lặp lại C1–C3 (line, brush, drill) + 2–3 câu hỏi trên **điện thoại thật**.
- Kỳ vọng: biểu đồ render gọn, modal drill dùng được, brush kéo được bằng chạm, chữ không vỡ.
- PASS: dùng được thực tế trên mobile.

---

## 4. Kiểm tra xuyên suốt (áp cho MỌI câu trả lời)

- **Nhất quán số:** cùng câu (kể cả không dấu/viết khác) → cùng số. Tổng ≈ Σ thành phần.
- **Không bịa:** thiếu data → nói thiếu, không dựng bảng giả.
- **Nguồn số:** KPI/headline từ **SQL**; số từ tài liệu phải gắn nhãn "tham khảo".
- **Nhãn tiếng Việt:** không lộ tên cột thô (`customer_name`, `run_date`) ra giao diện/drill.
- **Nhận định khớp số:** câu chữ "tăng/giảm/cao nhất" phải đúng với bảng số.
- **% và đơn vị hợp lý:** không có `%` > 100 vô lý, không `NaN`/`null` hiển thị ra UI.

---

## 5. Mẫu báo lỗi (mỗi bug 1 dòng/khối)

```
[ID case] — [PASS/FAIL/CẦN XEM]
Tài khoản/role/tier/template:
Trình duyệt + thiết bị:
Câu hỏi / thao tác (chính xác chữ đã gõ):
Kỳ vọng:
Thực tế (kèm screenshot + giờ chính xác để tra log):
Mức độ: Chặn / Nặng / Trung bình / Nhỏ
Ghi chú số (nếu sai số: số đúng vs số ra):
```

**Phân loại mức độ:**
- **Chặn:** rò rỉ chéo tenant, bịa số tự tin, đổi persona/memory làm đổi số, mất dữ liệu khi import, lỗi 500 câu phổ biến.
- **Nặng:** trend ra cột (không line), "theo ngày" lỗi SQL, drill trắng/lỗi, KPI lấy số từ tài liệu.
- **Trung bình:** copy khó hiểu, nhãn thô lọt ra UI, gate tier sai.
- **Nhỏ:** thẩm mỹ, độ trễ hơi cao.

---

## 6. Tiêu chí nghiệm thu tổng (exit criteria)

- **0 lỗi Chặn**, **0 lỗi Nặng** còn mở.
- Mục **D (abstain)** đạt: không có case nào bịa số cho câu không trả lời được; không abstain nhầm câu hợp lệ (D2).
- Mục **E (theo ngày)** đạt: không câu nào vỡ vì lỗi SQL/strftime.
- Mục **C** đạt: trend ra line + brush hoạt động + drill ra chi tiết đúng + nhãn tiếng Việt.
- Mục **I2 / H1** đạt: số **bất biến** qua memory & persona.
- Mục **K** đạt: không rò rỉ chéo tenant.

---

## 7. Phụ lục — câu hỏi gợi ý theo template (gõ đa dạng, có/không dấu, có typo)

**heavy_industry (EPC/dầu khí):** Top 5 dự án lợi nhuận cao nhất · Hợp đồng nào billing chậm · Doanh thu theo đơn vị kinh doanh · Dự án nào trễ tiến độ nhưng billing cao · Xu hướng doanh thu theo tháng.
**commerce_logistics (bán lẻ/3PL):** Doanh thu theo kênh tháng này · SKU nào bán chạy nhất · Tồn kho còn bao nhiêu ngày · Xu hướng doanh thu theo ngày · Tỷ lệ giao đúng hạn (OTD).
**real_estate_services (BĐS/F&B/dịch vụ):** Tỷ lệ lấp đầy theo dự án · ADR và RevPAR tháng gần nhất · Doanh thu F&B theo tháng · Công nợ phải thu theo khách.
**mechanical_manufacturing (cơ khí/CNC):** OEE theo máy · OEE theo ngày trong tháng gần nhất · MTBF/MTTR theo máy · Pareto lỗi (defect) · Sản lượng theo ngày theo máy · Lead time theo sản phẩm.
**Câu phải ABSTAIN (mọi template):** Lượng phát thải carbon… · CSAT/NPS theo… · Chi phí marketing/quảng cáo theo… · Lương/thưởng nhân viên… · Số vụ tai nạn an toàn lao động…
**Bẫy KHÔNG được abstain:** Số lượng nhân viên theo phòng ban · Khối lượng sản xuất theo máy · Sản lượng theo ngày.

---

> Tài liệu này test trên prod sau bản deploy 2026-06-11 (cache `sql-v68`, đã bật C2 drill/brush + M2 memory). Khi prod đổi bản, cập nhật phần đầu + mục 2. Quy trình "dev báo cáo trung thực → CTO/QA verify độc lập, không tin 'xanh'" vẫn áp dụng: một báo cáo "chưa đạt" trung thực tốt hơn một "pass" gượng ép.
