# Chính sách khách hàng thân thiết — Meridian Privilege Program

**Phiên bản:** 3.0  
**Ban hành bởi:** Phòng Marketing & Customer Experience  
**Hiệu lực từ:** 01/01/2024  
**Áp dụng cho:** Tất cả khách hàng đã mua hoặc sử dụng dịch vụ của Meridian Group

---

## 1. CHƯƠNG TRÌNH ĐIỂM THƯỞNG

### 1.1 Quy tắc tích điểm

| Hành động | Điểm thưởng |
|-----------|-------------|
| Mua căn hộ / nhà phố | 1 điểm = 1.000.000 VNĐ giá trị giao dịch |
| Thuê văn phòng dịch vụ (hàng tháng) | 50 điểm/tháng cố định |
| Sử dụng F&B tại tòa nhà Meridian | 1 điểm = 100.000 VNĐ chi tiêu |
| Giới thiệu khách hàng mới ký HĐ | 500 điểm/lần giới thiệu thành công |
| Đánh giá 5 sao trên Google/Zalo | 20 điểm/lần (tối đa 2 lần/năm) |
| Sinh nhật khách hàng | 100 điểm tặng ngẫu nhiên |

### 1.2 Thời hạn điểm

- Điểm tích lũy có hiệu lực **24 tháng** kể từ ngày giao dịch
- Điểm tự động hết hạn nếu tài khoản không có giao dịch trong **18 tháng liên tiếp**
- Điểm không được chuyển nhượng cho người khác

## 2. PHÂN HẠNG KHÁCH HÀNG

### 2.1 Bảng hạng thẻ (liên quan đến segment trong dim_customer)

| Hạng | Điều kiện (điểm tích lũy năm) | Segment ORCA | Ưu đãi |
|------|-------------------------------|--------------|--------|
| Classic | 0 – 999 điểm | retail | Truy cập app cơ bản |
| Silver | 1.000 – 4.999 điểm | retail | Ưu tiên đặt lịch tham quan, giảm 2% phí dịch vụ |
| Gold | 5.000 – 19.999 điểm | vip | Phòng họp miễn phí 5 giờ/tháng, giảm 5% phí DV |
| Platinum | ≥20.000 điểm | vip | Dedicated relationship manager, phòng họp 20h/tháng |
| Corporate | Tổ chức ký HĐ năm ≥500 triệu | corporate | SLA riêng, hóa đơn hợp nhất, báo cáo chi tiêu |

### 2.2 Downgrade hạng

- Đánh giá lại vào **01/01 hàng năm** dựa trên điểm tích lũy trong 12 tháng qua
- Downgrade một bậc nếu điểm năm < 50% ngưỡng hạng hiện tại
- Không downgrade nếu có giao dịch BĐS mới trong năm

## 3. ĐỔI ĐIỂM VÀ ƯU ĐÃI

### 3.1 Bảng đổi điểm

| Đổi điểm | Giá trị |
|----------|---------|
| 1.000 điểm | 500.000 VNĐ voucher F&B tại Meridian |
| 2.000 điểm | 1 đêm lưu trú khách sạn Meridian (hạng Standard) |
| 5.000 điểm | Giảm 1.000.000 VNĐ vào phí dịch vụ tháng tiếp theo |
| 10.000 điểm | 1 tuần thuê văn phòng coworking miễn phí |
| 50.000 điểm | Giảm 50.000.000 VNĐ khi mua BĐS tiếp theo |

### 3.2 Ưu đãi không đổi điểm (theo hạng thẻ)

**Gold và Platinum:**
- Ưu tiên chọn căn trước khi mở bán công khai (pre-sales access, 48 giờ)
- Miễn phí dịch vụ phòng họp theo lịch đã nêu
- Bãi đỗ xe ưu tiên tầng hầm B1

**Corporate:**
- Dashboard báo cáo chi tiêu tích hợp ORCA AI
- Hóa đơn điện tử hợp nhất cuối tháng
- Dedicated account manager (phản hồi trong 2 giờ làm việc)

## 4. CLV VÀ PHÂN TÍCH KHÁCH HÀNG

### 4.1 Dữ liệu tích hợp vào ORCA

Hệ thống loyalty tự động đồng bộ vào fact_revenue với:
- `customer_code`: mã định danh khách hàng duy nhất
- `revenue_type`: phân loại theo loại giao dịch (rental / service / fnb)
- `amount`: giá trị giao dịch thực tế (sau discount)

CLV được tính tự động: `SUM(amount) WHERE customer_code = X` qua toàn bộ lịch sử.

### 4.2 Câu hỏi phân tích được hỗ trợ

Hệ thống ORCA có thể trả lời:
- "Khách hàng hạng Platinum có CLV trung bình bao nhiêu?"
- "Tháng này có bao nhiêu khách chuyển từ Silver lên Gold?"
- "Tỷ lệ giữ chân khách VIP (không giao dịch trong 12 tháng)?"
- "Top 10 khách hàng theo tổng chi tiêu từ đầu năm"

## 5. BẢO MẬT VÀ TUÂN THỦ

- Dữ liệu điểm thưởng và giao dịch được bảo mật theo **Nghị định 13/2023/NĐ-CP** về bảo vệ dữ liệu cá nhân
- Khách hàng có quyền yêu cầu xem, chỉnh sửa, hoặc xóa dữ liệu cá nhân
- PII (tên, SĐT, email) được mã hóa trong ORCA — chỉ lưu customer_code ở dạng plain text
- Dữ liệu không được chia sẻ với bên thứ ba ngoài phạm vi hợp đồng
