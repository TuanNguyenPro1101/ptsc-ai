# Quy Chế Quản Lý Kho Vận

**doc_type:** policy
**department:** Supply Chain / Warehouse Operations
**tags:** warehouse, inventory, operations, policy, WMS
**version:** 2.0
**effective_date:** 2025-01-01

---

## 1. Mục Đích

Quy định quy trình nhập, xuất, bảo quản hàng hóa và kiểm soát tồn kho nhằm đảm bảo độ chính xác tồn kho ≥ 99.8% và giảm thiểu thất thoát hàng hóa.

## 2. Cơ Cấu Tổ Chức Kho

- **Trưởng kho:** Chịu trách nhiệm toàn bộ hoạt động kho, báo cáo lên Giám đốc Chuỗi Cung Ứng
- **Nhân viên nhập kho (Receiving):** Kiểm đếm, xác nhận hàng vào, nhập WMS
- **Nhân viên xuất kho (Picking/Packing):** Lấy hàng theo lệnh, đóng gói, dán nhãn
- **Nhân viên kiểm kê:** Kiểm kê định kỳ, đối chiếu WMS với thực tế

## 3. Quy Trình Nhập Kho

### Bước 1 — Tiếp Nhận
- Kiểm tra vận đơn (số lượng, SKU, PO number) trước khi dỡ hàng
- Chụp ảnh hàng nguyên kiện và tình trạng niêm phong trước khi mở

### Bước 2 — Kiểm Đếm và Kiểm Tra Chất Lượng
- Đếm 100% cho đơn ≤ 100 thùng
- Đếm mẫu ngẫu nhiên 10% cho đơn > 100 thùng
- Kiểm tra ngày hết hạn (nếu có), tình trạng bao bì, nhãn SKU

### Bước 3 — Nhập WMS
- Quét mã barcode/QR vào hệ thống WMS trong vòng 2 giờ sau khi nhận
- Hàng sai lệch số lượng: tạo phiếu biên bản và thông báo Bộ phận Mua hàng
- Vị trí lưu kho (bin location) được WMS phân công tự động theo quy tắc ABC

### Bước 4 — Hóa Đơn Nhập Kho
- Xuất Phiếu Nhập Kho (GRN) có xác nhận Trưởng kho và Kế toán kho
- Lưu bản gốc trong file kho, scan lên hệ thống trong ngày

## 4. Quy Trình Xuất Kho (Picking Order)

- Nguyên tắc: **FEFO** (First Expired First Out) cho hàng có hạn sử dụng; **FIFO** cho hàng còn lại
- Lệnh xuất kho (Pick List) được WMS tạo tự động theo batch, tối ưu đường đi
- Sau khi pick: nhân viên Packing kiểm tra lại trước khi đóng gói
- Sai sót pick (missing/wrong item): ghi nhận vào hệ thống, xử lý trước ca kế tiếp

## 5. Kiểm Kê

| Loại Kiểm Kê | Tần Suất | Phạm Vi |
|---|---|---|
| Kiểm kê tuần hoàn (Cycle Count) | Hàng tuần | 20% SKU/tuần theo lịch xoay vòng |
| Kiểm kê toàn kho | Cuối quý | 100% SKU |
| Kiểm kê đột xuất | Khi có nghi ngờ sai lệch | Khu vực liên quan |

**Mục tiêu độ chính xác:**
- Số lượng: sai lệch ≤ 0.2% theo giá trị
- Vị trí: 100% hàng ở đúng bin location đã ghi trong WMS

## 6. Phân Loại Tồn Kho (ABC Analysis)

- **Nhóm A** (20% SKU, 80% giá trị): ưu tiên vị trí gần khu xuất, kiểm kê hàng tuần
- **Nhóm B** (30% SKU, 15% giá trị): vị trí trung gian, kiểm kê 2 tuần/lần
- **Nhóm C** (50% SKU, 5% giá trị): vị trí xa, kiểm kê hàng tháng

## 7. Hàng Chậm Lưu (Slow-Moving / Dead Stock)

- Hàng không có giao dịch xuất kho trong 90 ngày: báo cáo Slow-Moving lên Bộ phận Mua hàng và Kinh doanh
- Hàng tồn > 180 ngày: đề xuất phương án xử lý (khuyến mãi, thanh lý, trả nhà cung cấp)
- Mục tiêu slow-moving stock: ≤ 5% tổng giá trị tồn kho

## 8. An Toàn và Vệ Sinh Kho

- Khu lưu kho: nhiệt độ ≤ 30°C (kho thường), 2–8°C (kho lạnh), ẩm độ ≤ 70%
- Diệt côn trùng, chuột: hàng tháng do đơn vị diệt dịch được cấp phép
- PCCC: kiểm tra bình chữa cháy 6 tháng/lần; diễn tập sơ tán 1 lần/năm
- Thiết bị nâng (forklift, xe đẩy): kiểm định kỹ thuật 12 tháng/lần
