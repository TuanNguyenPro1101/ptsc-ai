# Lập Kế Hoạch Sản Xuất Và Quản Lý WIP

## 1. Quy Trình Lập Kế Hoạch Sản Xuất

### 1.1 Sơ Đồ Tổng Thể

```
Đơn hàng (fact_sales_order) → MRP → Kế hoạch sản xuất → fact_production_run
                                 ↓
                        Kiểm tra tồn kho (fact_inventory_on_hand)
                                 ↓
                     Kế hoạch vật tư / dim_bom
```

### 1.2 Master Production Schedule (MPS)

MPS được lập hàng tuần, horizon 6 tuần, với các bước:

1. **Demand Review**: Tổng hợp đơn hàng confirmed + forecast từ Sales
2. **Capacity Check**: So sánh planned_qty với capacity_per_hour × shift_hours
3. **Material Check**: MRP run — kiểm tra dim_bom + fact_inventory_on_hand
4. **Freeze Zone**: 2 tuần đầu frozen (không thay đổi), tuần 3-6 flexible

### 1.3 Material Requirements Planning (MRP)

Với mỗi FG cần sản xuất:
```
Net Requirement = Gross Requirement - On-Hand - Scheduled Receipts + Safety Stock
```

Sử dụng dim_bom để tính gross requirement cho sub-assemblies và raw materials:
```sql
SELECT b.component_sku, SUM(b.qty_per_unit * planned_qty) AS req_qty
FROM dim_bom b
WHERE b.sku = :fg_sku
GROUP BY b.component_sku
```

## 2. Quản Lý Năng Lực Sản Xuất (Capacity Management)

### 2.1 Rough Cut Capacity Planning (RCCP)

Tính tải máy theo ca:

```
Machine Load (%) = (Planned Qty × Standard Cycle Time) / (Available Minutes per Shift) × 100%
```

Ví dụ: Máy MC-A1 (capacity 12 unit/h), ca ngày 7.5h
- Standard cycle time: 5 min/unit
- Planned qty: 80 units
- Load = (80 × 5) / (7.5 × 60) = 400/450 = 88.9%

**Ngưỡng cảnh báo:**
- Load < 70%: Under-utilized, xem xét bổ sung sản phẩm
- Load 70-85%: Optimal
- Load 85-95%: Căng thẳng, chuẩn bị overtime
- Load > 95%: Overloaded, cần reschedule hoặc thêm ca

### 2.2 Bottleneck Management (Theory of Constraints)

Xác định bottleneck: máy có load cao nhất + downtime nhiều nhất → máy kiềm chế cả line

**Nguyên tắc Drum-Buffer-Rope:**
- Drum: nhịp sản xuất theo bottleneck
- Buffer: tồn kho WIP trước bottleneck (bảo vệ throughput)
- Rope: phát lệnh WO theo nhịp bottleneck, không theo capacity non-bottleneck

## 3. Work-in-Progress (WIP) Management

### 3.1 Tính WIP Value

WIP bao gồm tất cả sản phẩm đang trong quá trình gia công, chưa hoàn thành:

```
WIP Value = SUM(qty_wip × unit_cost)  -- từ fact_inventory_on_hand
```

**WIP Target (days of production):**
- Sub-assemblies: ≤ 3 ngày
- Finished goods chờ QC: ≤ 1 ngày
- Raw material tại xưởng: ≤ 5 ngày

### 3.2 WIP Reduction Strategies

**One-Piece Flow:**
- Giảm batch size → giảm WIP
- Trade-off: setup time tăng, cần SMED để offset

**Pull System (Kanban):**
- Signal sản xuất khi downstream tiêu thụ
- Kanban card = WIP upper limit
- Max WIP per station = (Demand Rate × Lead Time) + Safety Stock

**Visual Management:**
- Red bin: vật tư cần gấp / hàng lỗi chờ disposition
- Yellow bin: WIP đang gia công
- Green bin: hoàn thành, chờ chuyển tiếp

### 3.3 Inventory Days Calculation

```
Inventory Days = On-Hand Quantity / Daily Usage Rate

Daily Usage Rate = 30-day Sales Qty / 30
```

**Target tồn kho theo loại:**
- Finished goods: 7-14 ngày
- Sub-assemblies: 3-7 ngày
- Raw materials: 14-30 ngày (tùy lead time supplier)

Nếu Inventory Days > target × 1.5 → trigger review với Sales về demand forecast

## 4. Production Order (Work Order) Management

### 4.1 Thông Tin Work Order

Mỗi Work Order bao gồm:
- WO Number, Product SKU, Machine, Shift
- Planned Qty, Start Date/Time, Due Date
- Bill of Materials reference
- Routing (thứ tự các bước gia công)

### 4.2 Work Order Status Flow

```
Draft → Released → In Progress → QC Hold → Completed / Partially Completed
```

**Closed WO**: actual_qty confirmed, defect_qty recorded, downtime logged

### 4.3 Deviation Reporting

Khi actual_qty < planned_qty × 90%:
- Production supervisor ghi nhận lý do
- Phân loại: machine issue / material issue / manpower issue / quality issue
- Trigger rescheduling cho phần còn thiếu

## 5. Scheduling Principles

### 5.1 Priority Rules

Khi nhiều WO cùng chờ một máy:

| Rule | Áp Dụng Khi |
|------|------------|
| EDD (Earliest Due Date) | Có đơn hàng đang trễ |
| SPT (Shortest Processing Time) | Tối đa throughput, cân bằng WIP |
| FIFO | Sản phẩm tương tự nhau, setup = 0 |
| CR (Critical Ratio) | Kết hợp due date + remaining time |

**Critical Ratio = (Due Date - Today) / Remaining Lead Time**
- CR < 1.0: Đang trễ, ưu tiên cao nhất
- CR = 1.0: Đúng tiến độ
- CR > 1.0: Có buffer, ưu tiên thấp hơn

### 5.2 Setup Optimization (Sequence-Dependent Setups)

Với CNC machines, setup time phụ thuộc cặp sản phẩm (A→B ≠ B→A):
- Nhóm WO theo tooling similarity → minimize total setup
- Travelling Salesman approach cho daily schedule
- Target: giảm changeover time 20% qua SMED

## 6. Phối Hợp Sản Xuất — Kho — Bán Hàng

### 6.1 Daily Production Meeting (15 phút)

Tham gia: Production Manager, QC Lead, Warehouse, Planning
- Review actual vs planned ngày hôm qua
- Top 3 issues cần giải quyết trong ngày
- Confirm priority orders cho ngày hôm nay

### 6.2 Weekly S&OP (Sales & Operations Planning)

Tham gia: Sales Director, Production Manager, Supply Chain, CFO
- 6-week rolling demand plan
- Capacity gaps và action plans
- Inventory position và working capital impact
- Decision: accept new orders, negotiate delivery date, or decline
