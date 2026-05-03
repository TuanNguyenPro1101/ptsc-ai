# Demo 15 Cau Hoi - Kich Ban va Ket Qua

Ngay chay demo: 2026-04-30 16:12:28  
Session id: demo-15q-fix-20260430d  
Endpoint: http://127.0.0.1:8001/api/query

## 1. Muc tieu

Xac nhan chuoi 15 cau hoi demo da chay on dinh theo dung thu tu, bao gom chuoi bat buoc 1 -> 2 -> 3 va cac cau hoi hard reasoning/follow-up o cuoi.

## 2. Tieu chi pass

- HTTP status = 200
- Co SQL hop le
- Pipeline tra du payload (rows + insight)
- Khong co loi 409 ambiguity hoac 500 runtime

## 3. Kich ban 15 cau hoi

1. Top 5 du an co loi nhuan cao nhat quy 1 nam 2024, kem bien loi nhuan va so sanh voi ke hoach
2. Cac du an nay dang phuc vu khach hang nao? Khach hang nao dang chiem ty trong doanh thu lon nhat?
3. Trong so cac khach hang vua neu, ai dang co cong no billing cham hoac chua thanh toan tren 30%?
4. Du an nao co chi phi tang dot bien tren 20% so voi thang truoc trong 6 thang qua?
5. Du an nao dang tre tien do tren 15% nhung van duoc billing binh thuong - tuc la dang billing khong tuong xung voi thuc te thi cong?
6. Tai sao doanh thu thang 3 thap hon thang 2 trong khi so luong hop dong active khong giam?
7. So sanh hieu qua tai chinh cua 3 don vi Offshore, Onshore va Marine theo bien loi nhuan va toc do thu hoi cong no trong 2024
8. Khach hang nao dang mang lai loi nhuan cao nhat nhung co rui ro mat doanh thu cao nhat - tuc la vua quan trong vua de ton thuong?
9. Dua tren toc do billing hien tai, hop dong nao se khong hoan thanh thanh toan truoc khi het han hop dong?
10. Trong toan bo portfolio du an hien tai, bao nhieu % dang co lai, bao nhieu % hoa von, bao nhieu % dang lo - phan theo don vi kinh doanh?
11. Hop dong EPC nao co ty le chi phi truc tiep tren doanh thu tot nhat trong 12 thang qua va dac diem chung cua nhom nay la gi?
12. Tao bao cao tom tat tinh hinh tai chinh thang nay de toi gui len ban giam doc - bao gom doanh thu, chi phi, loi nhuan, top 3 du an noi bat va 3 rui ro can chu y
13. Neu ty gia USD tang 5%, anh huong the nao den loi nhuan cua cac hop dong thanh toan bang ngoai te hien tai?
14. Nhung hop dong co rui ro cao nhat vua phan tich - tao danh sach task kiem tra va giao cho bo phan tai chinh theo doi tuan toi
15. Neu hom nay la ngay hop giao ban cuoi thang, cau hoi nao ban giam doc thuong hoi ban tai chinh nhat - va cau tra loi hien tai la gi?

## 4. Ket qua chi tiet

| # | Status | Latency (ms) | Rows | Intent | Mode | Strategy | Pass |
|---|---|---:|---:|---|---|---|---|
| 1 | 200 | 10301 | 5 | project | ranking | deterministic | PASS |
| 2 | 200 | 10763 | 16 | customer | comparison | deterministic | PASS |
| 3 | 200 | 8704 | 13 | customer | risk | deterministic | PASS |
| 4 | 200 | 5949 | 20 | project | comparison | deterministic | PASS |
| 5 | 200 | 11573 | 5 | project | risk | llm | PASS |
| 6 | 200 | 9784 | 20 | contract | generic | llm | PASS |
| 7 | 200 | 11956 | 3 | business_unit | comparison | deterministic | PASS |
| 8 | 200 | 9928 | 20 | customer | ranking | deterministic | PASS |
| 9 | 200 | 14761 | 20 | contract | risk | llm | PASS |
| 10 | 200 | 10284 | 3 | business_unit | breakdown | deterministic | PASS |
| 11 | 200 | 13149 | 20 | contract | risk | deterministic | PASS |
| 12 | 200 | 11066 | 3 | project | ranking | deterministic | PASS |
| 13 | 200 | 9663 | 20 | contract | generic | deterministic | PASS |
| 14 | 200 | 6805 | 20 | contract | ranking | deterministic | PASS |
| 15 | 200 | 14065 | 20 | contract | ranking | deterministic | PASS |

## 5. Tong ket demo

- Tong so cau: 15
- Passed: 15
- Failed: 0
- Ty le pass: 100%
- Chuoi 1 -> 2 -> 3 bat buoc: Dat

## 6. Tep du lieu ket qua may

- Raw ket qua JSON: docs/demo-results/demo-15q-results.json
- Script chay demo: scripts/run_demo_15q.py

## 7. Ghi chu ky thuat (ban fix trong phien nay)

- Tang cuong guardrail intent trong SQL pipeline cho customer/project/contract de giam drift ve bang cong no khong dung context.
- Uu tien nhan dien business_unit intent khi cau hoi co tu khoa Offshore/Onshore/Marine (cau 7, 10).
- Bo sung metric tinh san trong insight payload (top_item_share_percent) de tra loi ro cau hoi ty trong doanh thu (cau 2).
- Bo sung cot thoi gian cho truy van co time_grain va siet validate period/date trong planner validator.
- Xu ly bao loi SQLite runtime thanh correction loop co the retry (bao gom misuse window alias) thay vi tra 500 som.
- Enrich schema + mock data cho risk/FX (customer/project/contract/billing) de ho tro cau 8/13/14.
- Bump cache key version de tranh dung stale SQL sau khi thay doi planner/routing semantics.
