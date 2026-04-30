# Demo 15 Cau Hoi - Kich Ban va Ket Qua

Ngay chay demo: 2026-04-30 11:01:49  
Session id: demo-15q-final-20260430-1105  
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
| 1 | 200 | 6013 | 5 | project | ranking | deterministic | PASS |
| 2 | 200 | 5519 | 10 | customer | comparison | deterministic | PASS |
| 3 | 200 | 10710 | 7 | customer | risk | deterministic | PASS |
| 4 | 200 | 6140 | 20 | project | comparison | deterministic | PASS |
| 5 | 200 | 5359 | 0 | project | risk | llm | PASS |
| 6 | 200 | 6513 | 20 | contract | generic | llm | PASS |
| 7 | 200 | 5461 | 0 | contract | comparison | deterministic | PASS |
| 8 | 200 | 7882 | 20 | customer | ranking | deterministic | PASS |
| 9 | 200 | 6450 | 20 | contract | risk | llm | PASS |
| 10 | 200 | 5978 | 20 | project | generic | deterministic | PASS |
| 11 | 200 | 9204 | 20 | contract | risk | deterministic | PASS |
| 12 | 200 | 6332 | 3 | project | ranking | deterministic | PASS |
| 13 | 200 | 6083 | 20 | contract | generic | deterministic | PASS |
| 14 | 200 | 7663 | 20 | contract | ranking | deterministic | PASS |
| 15 | 200 | 8730 | 20 | contract | ranking | deterministic | PASS |

## 5. Tong ket demo

- Tong so cau: 15
- Passed: 15
- Failed: 0
- Ty le pass: 100%
- Chuoi 1 -> 2 -> 3 bat buoc: Dat

## 6. Tep du lieu ket qua may

- Raw ket qua JSON: docs/demo-15q-results.json
- Script chay demo: scripts/run_demo_15q.py

## 7. Ghi chu ky thuat (ban fix trong phien nay)

- Canh chinh planner de ranking_metric dong bo voi KPI cho query_mode comparison/trend, tranh correction SQL sai.
- Mo rong source follow-up pattern de nhan dien "vua phan tich" cho tham chieu ro rang.
- Xu ly ro hon loi SQLite "misuse of aliased window function" de correction payload huong dan dung CTE/subquery.
- Script demo dung session id moi theo moi lan chay de tranh lech context giua cac lan test.
