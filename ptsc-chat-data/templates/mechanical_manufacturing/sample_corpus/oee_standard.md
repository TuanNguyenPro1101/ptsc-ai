# Tiêu Chuẩn OEE — Hiệu Suất Tổng Thể Thiết Bị

## 1. Định Nghĩa OEE

OEE (Overall Equipment Effectiveness) là chỉ số đo lường hiệu suất tổng thể của thiết bị sản xuất, được tính bằng tích của ba thành phần:

**OEE = Availability × Performance × Quality**

### 1.1 Availability (Mức Sẵn Sàng)

Đo lường thời gian thiết bị thực sự hoạt động so với thời gian được lên kế hoạch.

```
Availability = (Thời gian chạy thực tế) / (Thời gian kế hoạch sản xuất)
             = (Scheduled Time - Unplanned Downtime) / Scheduled Time
```

Ví dụ: Ca máy 8 giờ, dừng máy ngoài kế hoạch 45 phút → Availability = (480 - 45) / 480 = 90.6%

### 1.2 Performance (Hiệu Suất Tốc Độ)

Đo lường tốc độ sản xuất thực tế so với tốc độ thiết kế.

```
Performance = (Actual Output) / (Theoretical Output)
            = actual_qty / (capacity_per_hour × run_time_hours)
```

Ví dụ: Máy có capacity 12 unit/h, chạy 7.25h, sản xuất được 78 unit → Performance = 78 / (12 × 7.25) = 89.7%

### 1.3 Quality (Chất Lượng)

Tỷ lệ sản phẩm đạt tiêu chuẩn trong tổng sản lượng sản xuất.

```
Quality = (Good Units) / (Total Units Produced)
        = (actual_qty - defect_qty) / actual_qty
```

Ví dụ: Sản xuất 78 unit, 4 unit lỗi → Quality = 74 / 78 = 94.9%

### 1.4 Tính OEE Tổng Hợp

```
OEE = 90.6% × 89.7% × 94.9% = 77.1%
```

## 2. Benchmark OEE Theo Ngành

| Mức OEE | Đánh Giá | Ghi Chú |
|---------|----------|---------|
| < 65% | Kém | Cần hành động khẩn cấp, nhiều tổn thất lớn |
| 65–75% | Trung bình | Mức phổ biến trong các nhà máy chưa tối ưu |
| 75–85% | Tốt | Mục tiêu điển hình cho nhà máy cơ khí |
| 85–95% | Xuất sắc | World-class manufacturing |
| > 95% | World Class | Chỉ đạt được với lean + TPM đầy đủ |

**Benchmark đặc thù cho CNC machining:**
- Máy CNC tiện/phay: Target OEE 78–85%
- Máy ép dập: Target OEE 80–88%
- Dây chuyền lắp ráp: Target OEE 72–82%

## 3. Six Big Losses (Sáu Tổn Thất Lớn)

OEE phân tích theo TPM Six Big Losses:

**Nhóm Availability:**
1. Breakdown losses — dừng máy do hỏng hóc bất ngờ
2. Setup & adjustment losses — thời gian đổi khuôn, setup, hiệu chỉnh

**Nhóm Performance:**
3. Minor stoppage losses — dừng máy ngắn < 5 phút, không được ghi nhận
4. Reduced speed losses — máy chạy chậm hơn tốc độ thiết kế

**Nhóm Quality:**
5. Quality defects & rework — sản phẩm lỗi, phải làm lại
6. Startup losses — lãng phí khi khởi động máy/đổi sản phẩm

## 4. Phân Loại Downtime

### 4.1 Unplanned Downtime (Tính Vào OEE)

| Reason Code | Mô Tả | Tần Suất Điển Hình |
|-------------|-------|-------------------|
| mechanical | Hỏng cơ khí: gãy dao, mòn vòng bi, rò dầu | 35-45% tổng downtime |
| electrical | Hỏng điện/điện tử: cháy encoder, lỗi servo | 20-30% tổng downtime |
| tooling | Mòn/gãy dụng cụ cắt, fixture | 15-25% tổng downtime |
| material | Thiếu phôi, phôi lỗi, chờ WIP | 5-15% tổng downtime |
| changeover | Đổi sản phẩm, setup khuôn, program | 10-20% tổng downtime |

### 4.2 Planned Downtime (Không Tính Vào OEE)

| Reason Code | Mô Tả |
|-------------|-------|
| planned_pm | Bảo trì phòng ngừa theo lịch |
| scheduled_break | Nghỉ ca theo quy định |
| planned_shutdown | Dừng máy kế hoạch: kiểm định, nâng cấp |

## 5. Quy Trình Cải Tiến OEE

### Bước 1: Đo Lường Baseline
- Thu thập dữ liệu fact_production_run ít nhất 30 ngày
- Phân tích OEE theo máy, shift, sản phẩm

### Bước 2: Pareto Analysis
- Xếp hạng tổn thất theo giá trị thời gian/tiền bộ
- Tập trung 20% nguyên nhân gây 80% tổn thất

### Bước 3: Root Cause Analysis
- Fishbone diagram cho top 3 nguyên nhân
- 5-Why analysis cho mỗi major breakdown

### Bước 4: Corrective Action
- PM schedule optimization dựa trên MTBF thực tế
- Standardize changeover (SMED methodology)
- Error-proofing (poka-yoke) cho defect chính

### Bước 5: Monitor & Sustain
- Daily OEE board trong xưởng
- Weekly review với production + maintenance
- Monthly trend analysis với management

## 6. OEE Và Các Chỉ Số Liên Quan

| Chỉ Số | Công Thức | Ý Nghĩa |
|--------|-----------|---------|
| MTBF | Total Run Time / Number of Breakdowns | Thời gian trung bình giữa 2 lần hỏng |
| MTTR | Total Repair Time / Number of Breakdowns | Thời gian trung bình sửa chữa |
| TEEP | OEE × Utilization | Hiệu suất thực tế so với tổng thời gian có thể |
| Capacity Utilization | Actual Production / Rated Capacity | Tỷ lệ sử dụng công suất thiết kế |

## 7. Tích Hợp Với Hệ Thống ORCA

Chỉ số OEE được tính tự động từ:
- `fact_production_run`: actual_qty, defect_qty, run_time_minutes, downtime_minutes, planned_qty
- `dim_machine`: capacity_per_hour (tốc độ thiết kế)

Câu hỏi phân tích gợi ý:
- "OEE của từng máy tháng này so với benchmark 78%?"
- "Máy nào có Availability thấp nhất — nguyên nhân downtime chính?"
- "Trend OEE 3 tháng gần đây — cải thiện hay đang đi xuống?"
