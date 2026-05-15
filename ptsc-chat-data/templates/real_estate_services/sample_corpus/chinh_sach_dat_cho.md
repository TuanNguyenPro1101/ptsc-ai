# Chính sách đặt chỗ và booking căn hộ

**Ban hành bởi:** Phòng Kinh doanh — Meridian Development Group  
**Phiên bản:** 2.1  
**Hiệu lực từ:** 01/01/2024

---

## 1. QUY TRÌNH ĐẶT CHỖ

### 1.1 Các bước thực hiện

1. Khách hàng điền **Phiếu đặt chỗ** (có thể điền online hoặc trực tiếp tại sàn giao dịch)
2. Nộp **tiền cọc đặt chỗ**: 50.000.000 VNĐ (không hoàn lại nếu khách từ chối ký HĐMB sau khi được xác nhận)
3. Bộ phận kinh doanh xác nhận tình trạng căn trong **1 giờ làm việc**
4. Khách hàng ký **Phiếu đặt chỗ** và được cấp mã booking (booking_id)
5. **Thời hạn giữ căn:** 7 ngày làm việc kể từ ngày xác nhận đặt chỗ
6. Ký **Hợp đồng mua bán** trong vòng 7 ngày, nộp 30% đợt 1

### 1.2 Tình trạng booking

| Status | Mô tả |
|--------|-------|
| `pending` | Đã đặt, chờ xác nhận từ kinh doanh |
| `confirmed` | Đã xác nhận, đang giữ căn trong 7 ngày |
| `cancelled` | Đã hủy (quá hạn hoặc khách từ chối) |

## 2. CHÍNH SÁCH PHÍ ĐẶT CHỖ

### 2.1 Mức tiền cọc theo loại sản phẩm

| Loại sản phẩm | Tiền cọc | Hoàn lại nếu dự án hủy |
|---------------|----------|------------------------|
| Căn hộ (studio–1BR) | 30.000.000 VNĐ | 100% trong 5 ngày |
| Căn hộ (2BR–3BR) | 50.000.000 VNĐ | 100% trong 5 ngày |
| Penthouse / Duplex | 100.000.000 VNĐ | 100% trong 5 ngày |
| Nhà phố / Shophouse | 200.000.000 VNĐ | 100% trong 5 ngày |

### 2.2 Điều kiện hoàn cọc

- **Hoàn 100%:** Dự án bị hủy, hoặc căn hộ không đúng với thông tin đã cam kết
- **Không hoàn:** Khách tự ý từ chối ký HĐMB sau khi booking được xác nhận
- **Khấu trừ 50%:** Khách từ chối do lý do cá nhân nhưng đã được gia hạn thêm 3 ngày

## 3. PHÂN CÔNG AGENT

### 3.1 Nguyên tắc phân công

- Mỗi booking được gắn với **1 agent duy nhất** (agent_code) tại thời điểm đặt chỗ
- Agent được hưởng hoa hồng theo **bậc thang** dựa trên commission_tier
- Không cho phép chia hoa hồng giữa các agent trừ trường hợp khách được giới thiệu nội bộ (split commission cần Trưởng phòng phê duyệt)

### 3.2 Bảng hoa hồng theo bậc agent

| Tier | Điều kiện đạt | Hoa hồng cơ bản |
|------|---------------|-----------------|
| Bronze | Mới tuyển / chưa đủ điều kiện | 1,0% giá bán |
| Silver | ≥5 căn bán trong 6 tháng | 1,5% giá bán |
| Gold | ≥15 căn bán trong 6 tháng | 2,0% giá bán |
| Platinum | ≥30 căn bán trong 6 tháng | 2,5% + bonus |

Hoa hồng được tính và thanh toán khi khách hoàn tất **đợt thanh toán thứ 2** (sau khi xong phần móng).

## 4. CHÍNH SÁCH ĐẶT CHỖ TRỰC TUYẾN

- Khách đặt qua app / website được giảm **0,5%** giá bán nếu ký HĐMB trong 3 ngày
- Giới hạn đặt online: tối đa **2 căn/khách** trong đợt mở bán
- Thanh toán tiền cọc online qua: VNPay, MoMo, chuyển khoản ngân hàng

## 5. BÁO CÁO VÀ ĐỐI SOÁT

- Báo cáo booking hàng ngày gửi Trưởng phòng lúc 18:00
- Đối soát hoa hồng: mỗi tháng một lần (ngày 15 tháng sau)
- Dữ liệu booking được đồng bộ vào hệ thống ORCA AI trong vòng 1 giờ sau xác nhận
