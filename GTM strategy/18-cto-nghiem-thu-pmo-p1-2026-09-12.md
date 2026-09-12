# CTO nghiệm thu PMO P1 — handback `aebfa7c`

Ngày: 2026-09-12 · Nhánh: `feature/pmo-task-tracking` · Handback: `17-handback-pmo-p1-2026-09-12.md`
Người nghiệm thu: CTO (chạy lại độc lập toàn bộ gate, không dùng lại kết quả của dev)

> **Cập nhật cuối ngày 2026-09-12 — CTO đã sửa inline theo chỉ đạo của anh.**
> Bốn lỗi L1–L4 dưới đây đã đóng ở commit `a846afd` (5 test hồi quy đi kèm).
> Golden eval `--strict-all` từ **65/70 → 69/70**; câu còn lại là L5, chờ anh chốt D6.
> Gate chạy lại sau khi sửa: backend `1999 passed` · Postgres `116` · FE `196` + build ·
> demo `9/9` · mechanical `25/25` · ruff + schema sync sạch. Cache bump `sql-v110`.
> Phần bên dưới giữ nguyên nội dung nghiệm thu gốc để lưu vết chẩn đoán.
>
> **Ba quyết định đã chốt (2026-09-12):** **D1 = 389** (đếm `DISTINCT task_code`) ·
> **D5 = Cơ quan TCT** cho "Phòng Văn phòng" và "Công ty mẹ PTSC" — cả hai đúng như code đang
> chạy, nay khóa lại · **D6 = cho phép** văn bản báo cáo PTSC đi qua LLM ngoài → bật
> `PMO_CONTENT_SUMMARY_ENABLED`, ghi vào sổ LLM surface.
>
> **Chạy bộ golden qua LLM thật (đúng lần chạy mà D6 đang chặn) làm lộ L5 là ba lỗi chứ
> không phải một**, đã đóng ở commit `8529ba1`: (a) câu tinh chỉnh kiểu PMO không khớp
> marker nào nên tới nơi **không còn ngữ cảnh hội thoại**; (b) rơi sang planner LLM, nó trả
> tỷ lệ + 2 cột KPI tự bịa; (c) mục `anomalies` do LLM viết lọt qua narrative PMO, mang
> theo từ vựng template khác ("bất thường về doanh thu/billing").
>
> **Golden `--strict-all`: 70/70** (P0 37/37 · P1 33/33) trên LLM thật. Gate: backend
> `2002 passed` · Postgres `116` · FE `196` · demo `9/9` · mechanical `25/25`. Cache `sql-v111`.

## Kết luận

**Chưa nghiệm thu** *(tại thời điểm nghiệm thu, trước khi CTO sửa inline)*. Code sạch, kiến trúc đúng brief, mọi gate offline đều xanh và khớp con số dev
báo. Nhưng gate quyết định — bộ golden 70 câu chạy live qua HTTP — **65/70**, và 4 lỗi trong đó là
lỗi thật, không phải nhiễu môi trường. Một lỗi đủ sức phá buổi demo: **98% nhiệm vụ khi được hỏi
đích danh mã sẽ trả lời "không tìm thấy trong dữ liệu hiện có"**.

Đây chính là lý do "chưa chạy 70/70" không thể coi là một mục tồn đọng hành chính: gate đó là gate
duy nhất bắt được cả 4 lỗi dưới đây. Cả `1994 passed`, `116/116` Postgres và `55/55` planner/SQL
đều xanh trong khi 4 lỗi này đang tồn tại.

## Phần dev báo — CTO xác minh lại

| Gate | Dev báo | CTO chạy lại | Khớp |
|---|---|---|---|
| Backend pytest (SQLite) | 1994 passed | `1994 passed, 26 skipped` | ✅ |
| Postgres lane | 116/116 | `116 passed` (worktree sạch + container tạm :55432) | ✅ |
| Demo 9q heavy | 9/9 | `all_ok: true, 9/9` | ✅ |
| Frontend | 196 passed + build | `196 passed` (Node 22) + build xanh | ✅ |
| ruff (đúng scope CI) | pass | `All checks passed` | ✅ |
| Schema sync | pass | `OK — 41 bảng / 5 template` | ✅ |
| Mechanical eval | 25/25 | `25/25` (có bọc request context) | ✅ |
| Golden set nguyên vẹn | — | md5 `25d2190…` không đổi từ Task 0 → HEAD | ✅ |
| **Golden eval `--strict-all`** | **chưa chạy** | **65/70** (P0 37/37 · P1 28/33) | ❌ |

Loader mới nạp lại dữ liệu thật: `461 rows / 389 tasks / 536 deadline parts (197 rows không có mốc
hạn) · 61 quá hạn · origin_kind: C 381 · M 40 · PS 39 · KHÁC 1`. Con số 389 nhiệm vụ khớp D1.

## 4 lỗi thật + 1 lỗi chưa xác minh được

### L1 — Hỏi đích danh mã nhiệm vụ thì báo "không tìm thấy" (P0, chặn demo)

Câu hỏi: *"Tình hình thực hiện nhiệm vụ 2026-245 hiện nay ra sao?"* → 0 dòng, câu trả lời:
> "Không tìm thấy nhiệm vụ mã 2026-245 trong dữ liệu hiện có."

Nhưng `2026-245` **có thật** trong bảng. SQL sinh ra:

```sql
FROM fact_dtl_obt_task t
WHERE t.task_code = '2026-245'
  AND t.task_force_comments IS NOT NULL AND TRIM(t.task_force_comments) <> ''
  AND t.proposed_recommendation IS NOT NULL AND TRIM(t.proposed_recommendation) <> ''
```

Nguyên nhân: `planner.py:1102` — khi là câu tra cứu mà người dùng không nói rõ muốn xem gì,
parser mặc định `content = [result, plan, reason, comments, recommendation]`. Ý đồ của brief là
**chọn cột để hiển thị**. Nhưng `_pmo_where` (`planner_sql_nonheavy.py:1896`) lại biến `comments`
và `recommendation` thành **điều kiện WHERE bắt buộc khác rỗng**. Thành ra câu tra cứu chỉ trả về
kết quả khi nhiệm vụ đó vừa có ý kiến Tổ công tác vừa có đề xuất.

**Mức độ: 381/389 nhiệm vụ (98%) sẽ bị báo là không tồn tại.** Đây là loại sai tệ hơn sai số —
nó nói với khách rằng dữ liệu của họ không có, trong khi có.

Cách sửa: tách hai vai trò của `pmo_content`. Chỉ áp WHERE khi câu hỏi *chủ động lọc*
("nhiệm vụ nào **có** kiến nghị"), không áp khi câu hỏi chỉ *tra cứu* (`p1.lookup`). Cụ thể: thêm
cờ `pmo_content_filter=1` chỉ khi content đến từ chính từ khóa trong câu, và `_pmo_where` chỉ đọc
cờ đó. (Golden: PMO-N6, PMO-N8 đang bắt đúng lỗi này.)

### L2 — Nói "Tổng công ty" là câu bị đá sang luồng tìm kiếm web (P0, thuộc lớp heavy-first)

`classify_request_intent("So sánh số nhiệm vụ giữa khối cơ quan Tổng công ty và các đơn vị thành viên")`
→ `web_company_fusion` (confidence 0.84, reason `workspace_plus_web_context`) → planner không bao
giờ chạy → trả lời abstain "chưa có bảng số liệu nội bộ đủ rõ cho câu hỏi này".

Đã cô lập: planner heuristic **xử lý đúng** câu này (`pmo_shape=count_by_dim|pmo_dim=unit_type`).
Cùng câu bỏ chữ "Tổng công ty" đi thì trả lời đúng ngay (`389 nhiệm vụ trên 2 khối`). Tầng chặn
nằm **trước** planner: bộ dò tên doanh nghiệp của `request_intent.py` coi "Tổng công ty" là tên
công ty cần tra web.

Trớ trêu: chiều `unit_type` vừa build ở P1 có đúng hai giá trị là *"Cơ quan Tổng công ty"* và
*"Đơn vị thành viên"* — tức là **tính năng mới không dùng được bằng chính từ ngữ của nó**.
Với khách PTSC, "Tổng công ty" là từ xuất hiện trong hầu hết câu hỏi.

Đây là một thể hiện nữa của lớp bug đã ghi trong CLAUDE.md ("heavy-first default not
template-scoped"): `request_intent` chưa được gate theo template. Cách sửa: với template
`pmo_task_tracking`, các cụm chỉ chính tổ chức của khách ("Tổng công ty", "TCT", "PTSC") phải bị
loại khỏi tín hiệu company-fusion.

### L3 — Câu Top N mất hẳn câu trả lời (P1, do P1 làm hỏng so với P0)

| Câu hỏi | rows | Câu trả lời |
|---|---|---|
| "Top 5 ban có nhiều nhiệm vụ quá hạn nhất?" | 5 | `Phạm vi: quá hạn.` |
| "5 ban nào có nhiều nhiệm vụ nhất?" | 20 | `Phạm vi: toàn bộ nhiệm vụ (chưa áp dụng điều kiện lọc nào).` |

Không có câu nào nêu ban nào dẫn đầu. Nguyên nhân ở `pmo_narrative.py:288`: P1 đẩy câu chốt
("Ban X cao nhất với N") vào trong nhánh `elif not truncated:`. Ở P0 câu chốt **luôn** được phát,
chỉ câu "Tổng cộng…" mới bị bỏ khi danh sách bị cắt. Vì `truncated = len(rows) >= limit`, mọi câu
Top-N đều rơi vào nhánh này.

Sửa: đưa câu chốt ra ngoài `elif`, giữ nguyên việc chặn câu "Tổng cộng…" khi bị cắt (như P0).

Ghi chú thêm: câu thứ hai trả 20 dòng thay vì 5 — `limit` không nhận dạng được dạng "5 ban nào…".
Nhỏ hơn nhưng cùng nhóm.

### L4 — Lời bình chung chung quay lại ở một dạng câu mới (P1)

*"Có bao nhiêu nhiệm vụ đã quá hạn trên 6 tháng?"* → SQL và con số đúng, nhưng câu trả lời:

> "Kết quả hiện cho thấy **2026-08-21 đang dẫn đầu** về số nhiệm vụ quá hạn với 24 **Mốc thời gian**…"

Ngày cập nhật bị coi là một "nhóm" và được xếp hạng. Lý do: `pmo_narrative` chỉ xử lý riêng
`scalar_count` khi `pmo_origin == "M"`; các `scalar_count` khác rơi về insight chung — đúng loại
"nhóm top" mà em đã nêu ở vòng review đầu. Golden PMO-D2 bắt được qua bộ lọc off-template text.

Sửa: cho `scalar_count` một nhánh narrative riêng (đọc cột `*_count` + hậu tố điều kiện), không để
rơi về insight chung.

### L5 — Câu hỏi nối tiếp phụ thuộc LLM ngoài (chưa xác minh — chờ quyết định của anh)

PMO-M3b ("Chỉ tính nhiệm vụ trọng tâm thôi" sau một câu trước đó) trả **HTTP 502** trong cấu hình
em chạy. Đã cô lập: câu đầu chạy deterministic bình thường, câu nối tiếp bắt buộc gọi planner LLM.

Hai hệ quả anh cần biết:
1. Nếu chốt D6 theo hướng **không** cho dữ liệu PTSC ra LLM ngoài, thì **toàn bộ câu hỏi nối tiếp
   của PMO sẽ hỏng** — và hỏng bằng lỗi 502 đỏ, không phải bằng câu xin lỗi tử tế.
2. Kể cả khi có LLM, việc LLM lỗi/quota hết cũng cho ra 502 thay vì fail-open. Đây là lỗi robustness
   riêng, nên sửa bất kể D6 chốt thế nào.

## Về chuyện dev không chạy gate 70/70

Dev nói đúng vấn đề: eval live gửi câu hỏi PMO + kết quả truy vấn qua planner/insight LLM ngoài, và
D6 chưa được anh chốt. Dừng lại và hỏi là hành xử đúng.

Nhưng có cách chạy mà **không gửi gì ra ngoài**, và em đã dùng:

```bash
OPENAI_BASE_URL=http://127.0.0.1:9/v1 python -m uvicorn main:app --port 8010
```

SDK OpenAI đọc `OPENAI_BASE_URL` từ env, nên mọi lời gọi LLM đi vào một cổng chết ở localhost →
không một byte nào của PTSC rời khỏi máy, hệ thống fail-open về đường deterministic. Đúng 70 câu
chạy được, bắt được 4/5 lỗi trên. Chỉ L5 là không xác minh được bằng cách này — và đó lại chính là
câu hỏi mà D6 quyết định số phận.

Em đã ghi cách này vào memory để các vòng sau dùng lại.

## Part B — PR #37 (`fix/shared-narrative-from-pmo` → v7)

Diff gọn (8 file, +320/−60), CI **xanh toàn bộ** (backend, Postgres, FE, demo 9q, 4 template eval,
hybrid eval, schema sync, gitleaks, Vercel). Nội dung: mô tả biểu đồ phân loại không còn bịa "xu
hướng" theo thứ tự cột, bỏ biểu đồ 1 dòng, tiêu đề biểu đồ theo nhãn metric, câu chốt biết hướng
xếp hạng tăng/giảm, bỏ lời khuyên rỗng ở nhánh không có cột số.

Nhận xét: đây là 5 sửa lỗi thật, template-agnostic, có test riêng (`test_shared_narrative_port.py`
140 dòng). **Em đề xuất merge vào v7.** Một lưu ý: PR này **không** bỏ cụm "nhóm top {N}" — cùng
cụm đã lọt vào L4 và đã bị anh nhắc ở vòng review đầu ("nhóm top 27" khi đã hiện đủ 27 ban). Nên
gộp luôn vào PR này trước khi merge.

Quyết định merge là của anh (v7 tự deploy prod) — em không tự merge.

## Ba quyết định còn treo

| | Nội dung | Ảnh hưởng nếu chưa chốt |
|---|---|---|
| **D1** | "nhiệm vụ" = 389 (DISTINCT task_code) hay 461 dòng | Dev ghi trong handback là "đã chốt". **Trong luồng trao đổi này anh chưa xác nhận.** Toàn bộ con số của template đang xây trên 389. |
| **D5** | "Công ty mẹ PTSC" / "Phòng Văn phòng" xếp vào Cơ quan TCT? | Đang xếp theo giả định của brief → 209 Cơ quan TCT / 180 đơn vị thành viên (theo nhiệm vụ). |
| **D6** | Cho phép văn bản báo cáo PTSC đi qua LLM ngoài? | Quyết định số phận L5 + 2 surface LLM mới (`pmo_content_summary`, `report_review`) đang tắt cờ. |

## Đề xuất next step

1. **Trả về dev một vòng sửa ngắn** (nửa ngày): L1 → L2 → L3 → L4, mỗi lỗi kèm 1 test. Điều kiện
   bàn giao: tự chạy `--strict-all` bằng mẹo `OPENAI_BASE_URL` ở trên, đạt **69/70** (trừ L5), dán
   nguyên output.
2. **Anh chốt D1, D5, D6.** D6 nên chốt trước vòng sửa vì nó quyết định L5 phải sửa theo hướng nào
   (làm câu nối tiếp deterministic, hay chấp nhận gọi LLM ngoài).
3. **PR #37**: gộp nốt "nhóm top {N}" rồi anh duyệt merge vào v7.
4. Sau khi 4 lỗi xanh, em sẽ chạy lại vòng nghiệm thu đầy đủ và mở buổi thử 10 câu kiểu người dùng
   PTSC như vòng P0, trước khi tính đến lịch demo.

---
*Gate log gốc: scratchpad `p1/` (pytest_full.log, PG lane, golden eval output).*
