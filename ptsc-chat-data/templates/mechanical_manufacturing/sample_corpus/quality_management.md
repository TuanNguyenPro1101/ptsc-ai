# Quy Trình Quản Lý Chất Lượng — Sản Xuất Cơ Khí

## 1. Phân Loại Lỗi Sản Phẩm

### 1.1 Phân Loại Theo Mức Độ

| Loại | Ký Hiệu | Định Nghĩa | Xử Lý |
|------|---------|-----------|-------|
| Critical | CR | Lỗi ảnh hưởng an toàn, pháp lý | Loại bỏ ngay, báo cáo khẩn |
| Major | MA | Lỗi ảnh hưởng chức năng, khách hàng từ chối | Giữ lại chờ disposition |
| Minor | MI | Lỗi thẩm mỹ, không ảnh hưởng chức năng | Có thể chấp nhận với deviation |

### 1.2 Phân Loại Theo Nguyên Nhân (Root Cause Categories)

**4M + 1E Framework:**
- **Machine**: Mòn dao cắt, lệch tâm trục, rung động máy
- **Material**: Phôi ngoài dung sai, thành phần vật liệu sai, độ cứng không đạt
- **Method**: Quy trình gia công sai, tốc độ cắt không phù hợp, thiếu coolant
- **Man**: Sai thao tác, đo lường sai, thiếu training
- **Environment**: Nhiệt độ phòng máy ảnh hưởng độ chính xác, rung động từ bên ngoài

## 2. Quy Trình CAPA (Corrective And Preventive Action)

### 2.1 Trigger CAPA

CAPA được khởi động khi:
- Defect rate > 3% trên bất kỳ SKU nào trong 7 ngày liên tiếp
- Customer complaint (NCR từ khách hàng)
- Internal audit finding — major nonconformance
- Defect rate tăng > 50% so với baseline 30 ngày trước

### 2.2 Các Bước CAPA

**Bước 1: Containment (trong 24h)**
- Stop shipment nếu nghi ngờ lô hàng bị ảnh hưởng
- 100% inspection trên tồn kho sản phẩm liên quan
- Ghi nhận số lượng defect, lô sản xuất, máy, shift

**Bước 2: Root Cause Analysis (trong 72h)**
- Fishbone diagram xác định nguyên nhân có thể
- 5-Why analysis cho top 2-3 nguyên nhân
- Kiểm tra MSA (Measurement System Analysis) nếu nghi ngờ hệ thống đo
- Xem xét fact_downtime, fact_production_run để tìm correlation

**Bước 3: Corrective Action (trong 1 tuần)**
- Xác định action cụ thể, người chịu trách nhiệm, deadline
- Điều chỉnh thông số gia công, quy trình, tooling nếu cần
- Training lại operator nếu nguyên nhân là Man

**Bước 4: Preventive Action (trong 2 tuần)**
- Update SOP, control plan, PFMEA
- Cập nhật PM schedule nếu liên quan machine wear
- Trigger inspection tăng cường tại control point liên quan

**Bước 5: Verification & Closure (trong 30 ngày)**
- Theo dõi defect rate 30 ngày sau corrective action
- Close CAPA khi defect rate về dưới target
- Document lesson learned

## 3. Control Plan Cho CNC Machining

### 3.1 Thông Số Kiểm Soát Quan Trọng

| Thông Số | Tần Suất Kiểm Tra | Phương Pháp | USL/LSL |
|----------|------------------|-------------|---------|
| Kích thước đường kính | Mỗi 25 pcs (sampling) | Panme điện tử | ±0.01mm |
| Độ nhám bề mặt Ra | Mỗi 50 pcs | Máy đo nhám | Ra ≤ 1.6 µm |
| Độ cứng HRC | Mỗi lô | Máy đo độ cứng | ±2 HRC |
| Độ đồng tâm | Mỗi 25 pcs | CMM / V-block + đồng hồ so | ≤ 0.02mm |
| Torque vặn bu-lông | 100% | Torque wrench | ±10% |

### 3.2 Statistical Process Control (SPC)

Các sản phẩm có volume > 100 pcs/ngày áp dụng SPC:
- X-bar R chart cho kích thước quan trọng
- p-chart cho tỷ lệ lỗi theo lô
- Control limit dựa trên 3-sigma (99.73% confidence)

**Trigger điều chỉnh máy:**
- Điểm nằm ngoài UCL/LCL → dừng máy, kiểm tra ngay
- 7 điểm liên tiếp cùng phía mean → cảnh báo process drift
- Trend tăng/giảm 6 điểm → kiểm tra tool wear

## 4. Incoming Quality Control (IQC) — Kiểm Tra Phôi Đầu Vào

### 4.1 Acceptance Sampling

Áp dụng AQL (Acceptable Quality Limit) theo ANSI/ASQ Z1.4:

| Lô Nhập | AQL Critical | AQL Major | AQL Minor |
|---------|-------------|-----------|-----------|
| Phôi gia công | 0.4% | 1.0% | 2.5% |
| Sub-assembly nhập | 0.65% | 1.0% | 4.0% |
| Raw material | 0.0% (100%) | 0.65% | 2.5% |

### 4.2 Quy Trình IQC

1. Nhận hàng → kiểm tra bao bì, nhãn, số lượng
2. Lấy mẫu theo bảng AQL
3. Đo kiểm thông số kỹ thuật theo bản vẽ
4. Accept → đưa vào kho nguyên liệu (RM stock)
5. Reject → trả hàng hoặc concession với supplier

## 5. Chỉ Số Chất Lượng Theo Dõi Hàng Ngày

| KPI | Công Thức | Target |
|-----|-----------|--------|
| Defect Rate (%) | defect_qty / actual_qty | < 2.5% |
| First Pass Yield | (actual_qty - defect_qty) / actual_qty | > 97.5% |
| Scrap Cost (VND) | defect_qty × unit_cost | Minimize |
| Rework Rate | rework_qty / actual_qty | < 1.5% |
| Customer Return Rate | return_qty / shipped_qty | < 0.5% |

## 6. Hệ Thống Báo Cáo Chất Lượng

### 6.1 Daily Quality Report
- Defect rate theo máy × shift
- Top 3 defect types trong ngày
- So sánh với target và baseline

### 6.2 Weekly QC Meeting
- Trend defect rate 4 tuần
- CAPA status update
- Closed NCRs từ khách hàng

### 6.3 Monthly Quality Review
- OEE Quality component phân tích
- Supplier quality scorecard
- Defect cost analysis (Cost of Poor Quality)
