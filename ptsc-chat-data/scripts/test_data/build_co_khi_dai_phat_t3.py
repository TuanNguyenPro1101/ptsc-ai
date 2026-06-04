from openpyxl import Workbook
from pathlib import Path
import datetime as dt

wb = Workbook(); wb.remove(wb.active)

# dim_machine — VN abbreviated headers
ws = wb.create_sheet("Danh sách máy")
ws.append(["Mã máy", "Tên máy", "Loại", "Chuyền", "Công suất/giờ", "Chu kỳ BT (ngày)"])
machines = [("MC-CNC-01","CNC Lathe 01","CNC_lathe","LINE-A",30,30),
            ("MC-CNC-02","CNC Mill 02","CNC_mill","LINE-A",25,30),
            ("MC-PRESS-01","Máy dập 01","press","LINE-B",60,45),
            ("MC-PRESS-02","Máy dập 02","press","LINE-B",55,45)]
for m in machines: ws.append(list(m))

# dim_product
ws = wb.create_sheet("San pham")
ws.append(["SKU","Tên SP","Nhóm","Giá vốn","Đơn giá","ĐVT"])
prods = [("SKU-AX01","Trục khuỷu AX01","finished_good",120000,180000,"cái"),
         ("SKU-BR02","Bạc lót BR02","finished_good",45000,72000,"cái"),
         ("SKU-GE03","Bánh răng GE03","finished_good",90000,150000,"cái")]
for p in prods: ws.append(list(p))

# dim_customer
ws = wb.create_sheet("Khach hang")
ws.append(["Mã KH","Tên KH","Ngành","Kênh"])
for c in [("KH001","Cty Ô tô Trường Hải","automotive","oem"),
          ("KH002","Điện tử Sao Mai","electronics","direct"),
          ("KH003","Cơ khí Đại Phát","construction","distributor")]:
    ws.append(list(c))

# fact_production_run — messy headers, free-text defect reasons, a summary row
ws = wb.create_sheet("San xuat T3")
ws.append(["Mã lệnh","Mã máy","SKU","Ngày SX","Ca","KH","Thực tế","Phế","Lý do lỗi","TG dừng (phút)","Setup (phút)","TG chạy (phút)"])
runs = [
 ("R001","MC-CNC-01","SKU-AX01","2026-03-02","ngày",300,290,10,"mòn dao",20,15,420),
 ("R002","MC-CNC-01","SKU-AX01","2026-03-03","đêm",300,250,8,"lỗi kích thước",96,15,400),
 ("R003","MC-CNC-02","SKU-GE03","2026-03-02","ngày",250,245,5,"",10,12,430),
 ("R004","MC-CNC-02","SKU-GE03","2026-03-04","ngày",250,230,18,"lỗi bề mặt",30,12,410),
 ("R005","MC-PRESS-01","SKU-BR02","2026-03-02","ngày",600,580,12,"sai phôi",25,20,440),
 ("R006","MC-PRESS-01","SKU-BR02","2026-03-05","đêm",600,500,40,"mòn dao",110,20,380),
 ("R007","MC-PRESS-02","SKU-BR02","2026-03-03","ngày",550,540,6,"",8,18,445),
 ("R008","MC-CNC-01","SKU-AX01","2026-03-06","ngày",300,295,4,"lỗi kích thước",12,15,425),
 ("R009","MC-PRESS-01","SKU-BR02","2026-03-07","ngày",600,560,20,"lỗi bề mặt",35,20,420),
 ("R010","MC-CNC-02","SKU-GE03","2026-03-08","đêm",250,200,15,"sai phôi",60,12,360),
]
for r in runs: ws.append(list(r))
ws.append(["TỔNG","","","","",4000,3690,138,"","","",""])  # summary row → must be skipped

# fact_downtime — free-text VN reasons (unplanned + planned)
ws = wb.create_sheet("Dung may")
ws.append(["Mã sự cố","Mã máy","Ngày","Bắt đầu","Kết thúc","Thời gian (phút)","Nguyên nhân","Ca"])
dts = [
 ("DT001","MC-CNC-01","2026-03-03","02:10","03:46",96,"kẹt phôi gãy dao","đêm"),
 ("DT002","MC-PRESS-01","2026-03-05","20:00","21:50",110,"mòn dao phải thay","đêm"),
 ("DT003","MC-CNC-02","2026-03-08","23:00","00:00",60,"mất điện lưới","đêm"),
 ("DT004","MC-PRESS-01","2026-03-02","09:00","09:25",25,"đổi khuôn sản phẩm","ngày"),
 ("DT005","MC-CNC-01","2026-03-10","08:00","09:00",60,"bảo trì định kỳ","ngày"),
 ("DT006","MC-PRESS-02","2026-03-09","14:00","14:40",40,"hỏng cảm biến điện","ngày"),
]
for d in dts: ws.append(list(d))

# fact_sales_order — with promised + actual ship date (OTD), some late
ws = wb.create_sheet("Don hang")
ws.append(["Mã đơn","SKU","Mã KH","Ngày đặt","Ngày hẹn giao","Ngày giao thực","SL","Đơn giá","Trạng thái"])
orders = [
 ("SO001","SKU-AX01","KH001","2026-03-01","2026-03-10","2026-03-09",50,180000,"shipped"),  # on time
 ("SO002","SKU-BR02","KH002","2026-03-02","2026-03-12","2026-03-15",200,72000,"shipped"), # LATE 3d
 ("SO003","SKU-GE03","KH001","2026-03-03","2026-03-13","2026-03-13",80,150000,"shipped"), # on time
 ("SO004","SKU-AX01","KH003","2026-03-04","2026-03-14","2026-03-18",60,180000,"shipped"), # LATE 4d
 ("SO005","SKU-BR02","KH002","2026-03-05","2026-03-15","2026-03-14",150,72000,"shipped"), # on time
 ("SO006","SKU-GE03","KH003","2026-03-06","2026-03-16","",100,150000,"confirmed"),        # not shipped
 ("SO007","SKU-AX01","KH001","2026-03-07","2026-03-17","2026-03-17",40,180000,"shipped"), # on time
 ("SO008","SKU-BR02","KH002","2026-03-08","2026-03-18","2026-03-22",180,72000,"shipped"), # LATE 4d
]
for o in orders: ws.append(list(o))

out = Path("scripts/test_data/co_khi_dai_phat_t3.xlsx")
out.parent.mkdir(parents=True, exist_ok=True)
wb.save(out)
print("WROTE", out, "sheets:", wb.sheetnames)
# Expected KPIs (for verification):
# OTD: shipped=7, on-time=4 (SO001,003,005,007) => OTD = 4/7 = 57.1%, late=3
# Defect Pareto top reason: 'unknown'(empty)=? actually empty rows R003,R007 => grouped 'unknown'(defect 5+6=11); 'mòn dao'=10+40=50; 'lỗi kích thước'=8+4=12; 'lỗi bề mặt'=18+20=38; 'sai phôi'=12+15=27
#   top defect reason by qty = 'mòn dao' (50)
# MTBF/MTTR: unplanned downtime (exclude 'bảo trì định kỳ'->planned_pm): DT001,002,003,004,006 = 5 incidents; repair=96+110+60+25+40=331min=5.52h
print("EXPECT: OTD=4/7=57.1% late=3 | top defect reason=mòn dao(50) | unplanned incidents=5")
