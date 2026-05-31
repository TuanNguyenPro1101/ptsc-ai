"""R4 RAG benchmark (W3.2): recall@5 and MRR — linear-70/30 vs RRF.

Improvements over the original R4:
- Corpus: 40 documents (was 10), each with enough content for ≥3 chunks
- Queries: 32 queries with ground-truth doc_ids (was 20)
- Comparison: both linear-70/30 (baseline) and RRF (current) are measured
- Topics: 8 categories — contracts, quotations, maintenance, quality,
  production, OEE reports, inventory, safety/finance — overlapping
  vocabulary so recall does not hit the 1.0 ceiling

Usage:
    DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai \\
        python scripts/benchmark_rag_recall.py

Output:
    - Prints recall@5 and MRR comparison table
    - Writes JSON + Markdown to docs/demo-results/rag-benchmark-<date>.md
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

# ---------------------------------------------------------------------------
# 40-document corpus — 8 topic categories × 5 docs each
# Longer docs ensure ≥3 chunks per document after split_chunks(max_chars=1200)
# Topics share vocabulary ("hợp đồng", "chi phí", "máy"...) to prevent trivial recall
# ---------------------------------------------------------------------------

_CORPUS: list[dict[str, str]] = [
    # ── Contracts (5 docs) ────────────────────────────────────────────────
    {
        "id": "contract_honda",
        "title": "Hợp đồng mua bán Honda 2026",
        "content": """Hợp đồng mua bán linh kiện CNC số HĐ-2026-001 giữa The GenG Manufacturing và Honda Việt Nam.

Điều 1: Đối tượng và giá trị hợp đồng
Bên A (Honda Việt Nam) đặt mua các linh kiện CNC theo danh sách tại Phụ lục A.
Giá trị hợp đồng: 5 tỷ đồng (năm tỷ đồng chẵn). Đơn giá từng SKU xem Phụ lục B.

Điều 2: Thời hạn giao hàng và điều kiện giao nhận
Thời hạn giao hàng: 30 ngày kể từ ngày đặt hàng. Địa điểm giao nhận: Kho Honda Bình Dương.
Phương thức giao nhận: CIF tại kho Bên A. Điều kiện bao bì: khay nhựa chống tĩnh điện.
Kiểm tra chất lượng tại cổng theo AQL 1.0 (ISO 2859-1).

Điều 3: Điều khoản thanh toán
Phương thức: chuyển khoản ngân hàng. Thời hạn: Net 45 ngày kể từ ngày nhận hàng đủ.
Bảo lãnh thực hiện hợp đồng: 5% giá trị, hiệu lực 12 tháng kể từ ngày ký.
Phạt vi phạm giao hàng trễ: 0.1%/ngày giá trị lô hàng chậm giao, tối đa 10%.

Điều 4: Bảo hành và hậu mãi
Thời hạn bảo hành: 12 tháng kể từ ngày xuất kho Bên B. Phạm vi bảo hành: lỗi vật liệu, lỗi gia công.
Không bảo hành: hư hỏng do sử dụng sai, tai nạn, tác động bên ngoài.
Phụ lục A: Danh sách 45 mã SKU. Phụ lục B: Bảng giá đơn vị. Phụ lục C: Tiêu chuẩn chất lượng.
""",
    },
    {
        "id": "contract_sici",
        "title": "Hợp đồng SICI Corporation 2026",
        "content": """Hợp đồng cung cấp linh kiện điện tử và cơ khí chính xác số HĐ-2026-002 với SICI Corporation.

Điều 1: Mô tả sản phẩm và số lượng
Sản phẩm chính: trục inox 12mm (mã P001), vỏ hộp số nhôm (mã P002), bu-lông đặc biệt (mã P003).
Số lượng hàng tháng: P001 - 5,000 đơn vị; P002 - 2,000 đơn vị; P003 - 10,000 đơn vị.
Giá trị hợp đồng hàng năm: 3.2 tỷ đồng. Kênh giao dịch: OEM trực tiếp.

Điều 2: Tiêu chuẩn kỹ thuật và kiểm soát chất lượng
Tiêu chuẩn áp dụng: JIS B0601 (độ nhám bề mặt), ISO 286 (dung sai kích thước).
Chứng chỉ yêu cầu: Certificate of Conformance theo SICI-QSP-001 cho mỗi lô hàng.
Tỷ lệ lỗi cho phép: dưới 0.3% (PPM dưới 3000). Thông báo lỗi trong 48 giờ.

Điều 3: Điều khoản tài chính và thanh toán
Điều khoản thanh toán: Net 45 ngày. Phương thức: L/C at sight hoặc TT.
Bảo lãnh ngân hàng: Bank Guarantee tương đương 10% giá trị đơn hàng.
Phụ lục hợp đồng: Bản vẽ kỹ thuật P001-P003, Quy trình kiểm tra nhập kho SICI.
""",
    },
    {
        "id": "contract_toyota",
        "title": "Hợp đồng Toyota Motor Việt Nam",
        "content": """Hợp đồng khung cung cấp phụ tùng ô tô số HĐ-TMVN-2026 với Toyota Motor Việt Nam.

Điều 1: Phạm vi cung cấp và cam kết số lượng
The GenG cam kết cung cấp các chi tiết gia công CNC theo danh mục TMVN-Parts-2026.
Số lượng cam kết hàng tháng: 8,000 chi tiết thân xe (Tier-1 OEM).
Giá trị hợp đồng khung 12 tháng: 12.5 tỷ đồng. Giá điều chỉnh theo chỉ số thép LME.

Điều 2: Quản lý chất lượng theo Toyota Production System
Áp dụng tiêu chuẩn: IATF 16949:2016, Toyota SQAM (Supplier Quality Assurance Manual).
Kiểm soát đặc tính: Cpk ≥ 1.67 cho tất cả CTQ (Critical to Quality characteristics).
Quy trình phê duyệt PPAP (Production Part Approval Process) cấp 3 trước sản xuất hàng loạt.
First Article Inspection (FAI) bắt buộc cho mỗi mã sản phẩm mới.

Điều 3: Logistics và Just-In-Time
Giao hàng theo kanban signal từ Toyota. Tần suất: 3 lần/tuần.
Yêu cầu JIT: giao hàng trong cửa sổ ±2 giờ so với lịch hẹn. Phạt trễ: phí logistics bổ sung.
Kho đệm tối thiểu tại nhà máy The GenG: 3 ngày safety stock. Điểm đặt hàng lại: 1.5 ngày.
""",
    },
    {
        "id": "contract_samsung",
        "title": "Hợp đồng Samsung SDI 2026",
        "content": """Hợp đồng cung cấp linh kiện pin và vỏ máy cho Samsung SDI Việt Nam.

Điều 1: Sản phẩm và thông số kỹ thuật
Sản phẩm: vỏ cell pin hình trụ (mã SS-CYL-18650), giá đỡ module pin (mã SS-TRAY-001).
Vật liệu: nhôm 6061-T6 (vỏ cell), thép không gỉ 304 (giá đỡ). Độ dày: ±0.05mm.
Sản lượng cam kết: 50,000 vỏ cell/tháng, 5,000 giá đỡ/tháng.

Điều 2: Yêu cầu đặc biệt ngành pin
Chứng chỉ bắt buộc: IEC 62133-2:2017, UN38.3 (vận chuyển). MSDS đầy đủ.
Không sử dụng: hàn chì, cadmium, thủy ngân (RoHS 2.0 compliant).
Truy xuất nguồn gốc: mã QR trên từng linh kiện, tích hợp SAP S/4HANA Samsung.

Điều 3: Tài chính và rủi ro
Giá trị hợp đồng: 8.8 tỷ đồng/năm. Chia sẻ biến động giá nhôm: 50/50 so với giá LME tháng ký hợp đồng.
Điều khoản force majeure: miễn trách nhiệm khi thiên tai, dịch bệnh, chiến tranh có xác nhận chính phủ.
Bảo hiểm hàng hóa vận chuyển: All Risk, tối thiểu 110% giá trị lô hàng.
""",
    },
    {
        "id": "contract_bosch",
        "title": "Hợp đồng Bosch Việt Nam - Phụ tùng phanh",
        "content": """Hợp đồng cung cấp chi tiết hệ thống phanh ABS cho Bosch Automotive Việt Nam.

Điều 1: Danh mục sản phẩm và tiêu chuẩn
Sản phẩm: piston hệ thống phanh (mã BVN-PB-003), vỏ xi lanh phanh (mã BVN-CB-007).
Tiêu chuẩn: ECE R13, ISO 7141 (hệ thống phanh ô tô). Hệ thống quản lý: ISO/TS 16949.
Yêu cầu đặc biệt: nhiệt xử lý tôi cao tần theo quy trình Bosch HF-2024.

Điều 2: Chuỗi cung ứng và phê duyệt nhà thầm
Nguồn vật liệu: chỉ từ danh sách nhà cung cấp phê duyệt (Bosch Approved Supplier List).
Thay đổi quy trình: phải thông báo 60 ngày trước và tái phê duyệt theo Bosch PPAP Level 2.
Kiểm toán nhà máy: Bosch có quyền kiểm toán 2 lần/năm không báo trước.

Điều 3: Giá trị hợp đồng và điều khoản đặc biệt
Giá trị: 6.5 tỷ đồng/năm với cơ chế target costing hàng năm (giảm 3-5%/năm theo lộ trình).
Bảo hiểm trách nhiệm sản phẩm: tối thiểu 2 triệu USD/sự cố. Lưu giữ hồ sơ: 15 năm.
Điều khoản recall: The GenG chịu 100% chi phí recall nếu do lỗi cung cấp linh kiện.
""",
    },

    # ── Quotations / Báo giá (5 docs) ────────────────────────────────────
    {
        "id": "quote_mazak",
        "title": "Báo giá máy tiện CNC Mazak QT-300",
        "content": """Báo giá số BG-2026-MZK-001 — Máy tiện CNC Mazak QT-300 dành cho xưởng sản xuất.

Thông số kỹ thuật chính:
Đường kính quay tối đa: 370mm. Khoảng cách tâm: 1,500mm.
Tốc độ trục chính tối đa: 4,000 RPM. Công suất động cơ: 18.5 kW.
Hệ điều khiển Fanuc 31i-B Plus với trợ lý AI SMOOTH Technology.
Dung sai định vị: ±0.003mm. Độ lặp lại: ±0.001mm. Tích hợp đo lường tự động.

Báo giá chi tiết:
Đơn giá máy cơ bản: 680 triệu đồng/máy.
Phụ kiện bổ sung: đầu dao 12 vị trí (+35 triệu), hệ thống làm mát áp cao (+22 triệu).
Dịch vụ lắp đặt và commissioning: 25 triệu đồng.
Đào tạo vận hành: 5 ngày, miễn phí trong gói mua đầu tiên.

Điều kiện thương mại:
Thời gian giao hàng: 90 ngày từ PO. Xuất xứ: Nhật Bản.
Bảo hành: 24 tháng toàn bộ linh kiện và nhân công. Hỗ trợ kỹ thuật 24/7.
Phụ tùng thay thế cam kết 15 năm. Phương thức thanh toán: 30% tiền đặt cọc, 70% khi giao.
Giảm giá mua 3 máy trở lên: 5%. Hiệu lực báo giá: 60 ngày.
""",
    },
    {
        "id": "quote_fanuc",
        "title": "Báo giá Robot hàn Fanuc ARC Mate",
        "content": """Báo giá số BG-2026-FNC-003 — Robot hàn MIG/MAG Fanuc ARC Mate 100iD/8L.

Thông số kỹ thuật:
Tầm với tối đa: 2,032mm. Trọng tải cổ tay: 8kg. Số trục: 6.
Độ chính xác lặp lại: ±0.08mm. Điều khiển: R-30iB Plus controller.
Phần mềm tích hợp: RoboGuide simulation, iRVision 3D vision, ArcTool V8.3.
Dải tốc độ hàn: 100-1500 mm/phút. Nguồn hàn: Lincoln Power Wave i400 (bao gồm).

Báo giá:
Đơn giá robot cơ bản (không kể nguồn hàn): 450 triệu đồng.
Nguồn hàn Lincoln Power Wave i400: 95 triệu đồng.
Trạm hàn tự động hoàn chỉnh (robot + positioner + safety fence): 780 triệu.
Tích hợp với dây chuyền hiện có: tùy công trình, khảo sát miễn phí.

Dịch vụ sau bán hàng:
Bảo hành toàn bộ 18 tháng. Dự phòng linh kiện quan trọng tại kho Việt Nam.
Hợp đồng bảo trì định kỳ: 45 triệu/năm (kiểm tra 2 lần/năm + ưu tiên khắc phục sự cố).
Fanuc Certified Service Center tại Hà Nội và TP.HCM.
""",
    },
    {
        "id": "quote_mitsubishi",
        "title": "Báo giá trung tâm gia công Mitsubishi M800V",
        "content": """Báo giá số BG-2026-MSB-002 — Trung tâm gia công đứng Mitsubishi MV2400 Series.

Thông số kỹ thuật:
Hành trình X/Y/Z: 1,200 × 600 × 560mm. Kích thước bàn: 1,400 × 660mm.
Tốc độ trục chính: 10,000 RPM (tùy chọn đến 30,000 RPM). ATC 30 dao chuẩn (60 dao tùy chọn).
Điều khiển: Mitsubishi M800V NC với AI Contour Control II.
Tốc độ chạy dao tối đa: 50,000mm/phút. Gia tốc: 1.5G.

Chi tiết báo giá:
Máy cơ bản (10,000 RPM): 920 triệu đồng.
Nâng cấp trục chính 30,000 RPM: +180 triệu.
Hệ thống đo lường tự động Renishaw: +65 triệu.
Bơm tưới nguội trung áp (70 bar): +48 triệu.

Điều kiện giao dịch:
Thời gian sản xuất: 75 ngày. Giao tại cảng Hải Phòng.
Lắp đặt và hiệu chỉnh: 12 ngày. Đào tạo: 10 ngày operator + 5 ngày maintenance.
Bảo hành: 12 tháng toàn bộ, 24 tháng cơ cấu trục chính.
Hỗ trợ kỹ thuật từ xa (remote diagnostics): miễn phí 2 năm.
""",
    },
    {
        "id": "quote_haas",
        "title": "Báo giá máy phay CNC HAAS VF-3",
        "content": """Báo giá số BG-2026-HAS-005 — Máy phay đứng CNC HAAS VF-3 cho gia công khuôn mẫu.

Thông số kỹ thuật HAAS VF-3:
Hành trình X/Y/Z: 762 × 406 × 508mm. Tải trọng bàn: 1,360kg.
Trục chính: 8,100 RPM tiêu chuẩn, Side-Mount Tool Changer 30 dao.
Hệ điều khiển HAAS Next Generation (NGC) với Wireless Intuitive Probing System.
Thông lượng gấp đôi: tùy chọn 12,000 RPM + tốc độ tốc độ trục vít me.

Báo giá:
Máy HAAS VF-3 tiêu chuẩn: 520 triệu đồng (giá FOB USA, bao gồm thuế nhập khẩu).
Gói công nghệ gia công khuôn (High-Speed Machining package): +55 triệu.
Hệ thống quét 3D Renishaw OMP60: +42 triệu.
Vận chuyển và bảo hiểm từ California: 18 triệu đồng.

Ưu điểm so sánh:
Giá thành sở hữu (TCO) thấp nhất phân khúc 500-800 triệu. Phụ tùng sẵn có tại VN.
HAAS Factory Outlet (HFO) tại TP.HCM: hỗ trợ onsite trong 4 giờ làm việc.
Cộng đồng người dùng VN lớn nhất — dễ tuyển dụng kỹ thuật viên có kinh nghiệm.
""",
    },
    {
        "id": "quote_dmg",
        "title": "Báo giá máy 5 trục DMG Mori NMV3000",
        "content": """Báo giá số BG-2026-DMG-007 — Trung tâm gia công 5 trục DMG Mori NMV3000 DCG.

Thông số kỹ thuật 5 trục:
Trục chính: 20,000 RPM, công suất 35kW, torque 66Nm (S1 liên tục).
Bàn xoay nghiêng (B: -30°/+110°, C: 360° liên tục). Độ chính xác vị trí 5 trục: ±0.003°.
Hành trình tuyến tính X/Y/Z: 550 × 450 × 450mm. Tải bàn: 400kg.
Điều khiển: CELOS® + Siemens 840D sl. Tiêu thụ điện: 62 kVA.

Báo giá chi tiết:
Máy 5 trục cơ bản: 3.8 tỷ đồng.
Hệ thống thay dao tự động 60 vị trí: bao gồm.
Đo lường tự động Renishaw RLP40: +110 triệu.
DMG Mori Celos App Suite (lập trình, bảo trì dự báo): +85 triệu.
Dịch vụ lắp đặt turnkey (2 kỹ sư DMG Mori, 15 ngày): +200 triệu.

Ứng dụng phù hợp:
Gia công khuôn nhôm, titanium, thép không gỉ độ phức tạp cao.
Linh kiện hàng không vũ trụ, y tế, đúc áp lực.
Thời gian hoàn vốn ước tính: 4-6 năm với tỷ lệ sử dụng máy 75%.
""",
    },

    # ── Maintenance plans (5 docs) ────────────────────────────────────────
    {
        "id": "maintenance_q1q2_2026",
        "title": "Kế hoạch bảo trì Q1Q2 năm 2026",
        "content": """Kế hoạch bảo trì phòng ngừa (PM) quý 1 và quý 2 năm 2026 cho toàn bộ thiết bị sản xuất.

Dây chuyền LINE-A (Máy tiện CNC Mazak):
- Tháng 1: Kiểm tra bộ truyền động trục chính, thay dầu hộp số, hiệu chỉnh độ đảo trục.
- Tháng 3: Đại tu định kỳ 6 tháng — thay vòng bi trục chính, kiểm tra ATC, bôi trơn tổng thể.
Thời gian downtime kế hoạch LINE-A: 16 giờ/quý. Kỹ thuật viên: KTV-001, KTV-002.

Dây chuyền LINE-B (Máy phay CNC):
- Tháng 2: Kiểm tra vít me, thay dầu trục Z, vệ sinh bộ lọc dầu làm mát.
- Tháng 4: Kiểm tra hệ thống điện, đo dòng tải động cơ servo, thay carbon brush.
Thời gian downtime kế hoạch LINE-B: 12 giờ/quý. Kỹ thuật viên: KTV-003.

Dây chuyền LINE-C (Máy hàn Robot Fanuc):
- Tháng 1: Kiểm tra cáp robot, thay dầu hộp số khớp 1-6, hiệu chỉnh TCP.
- Tháng 5: Bảo trì robot 6 tháng — kiểm tra toàn bộ 6 trục, thay dầu gear.
Nguồn hàn Lincoln: kiểm tra tiếp điểm hàn, thay ống hàn mỗi 2 tháng.

Chi phí dự kiến Q1Q2: 185 triệu đồng (phụ tùng 120 triệu + nhân công 65 triệu).
Nhà cung cấp phụ tùng ưu tiên: Mazak VN, Fanuc VN, PMS Engineering.
""",
    },
    {
        "id": "maintenance_q3q4_2025",
        "title": "Kế hoạch bảo trì Q3Q4 năm 2025",
        "content": """Kế hoạch bảo trì phòng ngừa quý 3 và quý 4 năm 2025 — tổng kết thực hiện và kế hoạch.

Dây chuyền LINE-A — Thực hiện Q3/2025:
Tháng 7: Hoàn thành PM theo kế hoạch. Phát hiện mòn vòng bi trục chính #2, thay thế khẩn cấp.
Tháng 9: Đại tu 6 tháng — thay vòng bi, thay trục vít me Z (đã hết tuổi thọ 18,000 giờ).
Chi phí thực tế Q3: 95 triệu (vượt kế hoạch 15 triệu do thay trục vít me đột xuất).

Dây chuyền LINE-B — Thực hiện Q3/2025:
Tháng 8: PM định kỳ theo kế hoạch. Ghi nhận rò dầu nhỏ tại joint trục Y — tạm thời dùng gasket.
Tháng 9: Khắc phục rò dầu triệt để — thay hoàn toàn joint trục Y và trục X.

Kế hoạch Q4/2025:
LINE-A Tháng 10: Kiểm tra sau đại tu Q3. LINE-A Tháng 12: PM cuối năm + kiểm kê phụ tùng.
LINE-B Tháng 11: Đại tu 6 tháng. LINE-C Tháng 12: PM robot định kỳ.
Tổng chi phí kế hoạch Q4: 145 triệu đồng. Nhân sự thực hiện: team 5 kỹ thuật viên.
""",
    },
    {
        "id": "maintenance_annual_2026",
        "title": "Kế hoạch bảo trì tổng thể năm 2026",
        "content": """Kế hoạch bảo trì tổng thể cho năm tài chính 2026 — tất cả thiết bị tại nhà máy.

Tổng quan và mục tiêu:
Mục tiêu OEE: ≥82% cho tất cả máy CNC. Mục tiêu MTBF: ≥500 giờ/máy.
Tổng ngân sách bảo trì 2026: 780 triệu đồng (tăng 15% so với 2025).
Tỷ lệ PM/CM (phòng ngừa/khắc phục): mục tiêu 70/30 (năm 2025 là 60/40).

Danh mục thiết bị và lịch bảo trì:
7 máy tiện CNC (LINE-A): PM hàng tháng 4h + đại tu 6 tháng 2 ngày.
4 máy phay CNC (LINE-B): PM hàng tháng 3h + đại tu 6 tháng 1.5 ngày.
2 robot hàn Fanuc (LINE-C): PM hàng tháng 2h + PM 6 tháng 1 ngày.
Hệ thống điện tổng: kiểm tra và đo cách điện mỗi quý, test tải mỗi 6 tháng.

Chương trình nâng cao năng lực bảo trì:
Đào tạo kỹ thuật viên: 5 ngày/người (Mazak, Fanuc courses). Chứng nhận: 3 KTV cấp độ 2.
Triển khai CMMS (Computerized Maintenance Management System): Q2/2026.
Mục tiêu: giảm downtime đột xuất 30%, giảm chi phí phụ tùng khẩn cấp 20%.
""",
    },
    {
        "id": "maintenance_emergency",
        "title": "Quy trình xử lý sự cố khẩn cấp máy móc",
        "content": """Quy trình xử lý sự cố máy móc khẩn cấp tại xưởng sản xuất CNC — SOP-MAINT-007.

Phân loại mức độ sự cố:
Cấp độ 1 (Critical): Máy dừng hoàn toàn, ảnh hưởng >20% công suất line.
Thời gian phản hồi: 30 phút. Hành động: kỹ thuật viên senior + báo cáo trưởng ca.
Cấp độ 2 (Major): Giảm hiệu suất >30% nhưng vẫn chạy được.
Thời gian phản hồi: 2 giờ. Đánh giá: có thể tiếp tục theo dõi hoặc dừng bảo trì.
Cấp độ 3 (Minor): Sự cố nhỏ, không ảnh hưởng sản xuất.
Xử lý trong ca làm việc hiện tại.

Quy trình xử lý cấp độ 1:
Bước 1: Dừng máy an toàn, cô lập năng lượng (lockout/tagout).
Bước 2: Điền phiếu sự cố (FM-001) trong 15 phút đầu.
Bước 3: Phân tích nguyên nhân gốc (5 Whys hoặc Fishbone) trong 2 giờ.
Bước 4: Đặt phụ tùng khẩn cấp nếu cần — liên hệ supplier hotline.
Bước 5: Khắc phục và test chạy thử. Bước 6: Báo cáo và cập nhật CMMS.

Danh sách liên hệ khẩn cấp 24/7:
Mazak Service VN: 028-3823-XXXX. Fanuc VN: 024-3764-XXXX.
Điện lực: 028-8899-XXXX. An toàn lao động: extension 101 (nội bộ).
""",
    },
    {
        "id": "maintenance_predictive",
        "title": "Báo cáo bảo trì dự báo - Phân tích rung động tháng 5/2026",
        "content": """Báo cáo phân tích rung động và bảo trì dự báo (PdM) tháng 5/2026.

Phương pháp đo lường:
Cảm biến rung động piezo điện trên 12 máy CNC (trục chính + ổ đỡ).
Phần mềm phân tích: SKF @ptitude Analyst. Tần suất đo: hàng tuần.
Ngưỡng cảnh báo: ISO 10816-3 (vận tốc rung ≥4.5 mm/s cảnh báo, ≥7.1 mm/s hành động).

Kết quả tháng 5:
MC_CNC_TIEN_01: rung tần số thấp tăng 35% → nghi ngờ mòn vòng bi đỡ. Khuyến nghị: thay trong 200 giờ.
MC_CNC_TIEN_03: rung bình thường, xu hướng ổn định.
MC_PHAY_02: đỉnh rung tại 150 Hz → dấu hiệu mất cân bằng dao phay. Khuyến nghị: cân bằng lại.
MC_ROBOT_01: không có bất thường, rung trong ngưỡng bình thường.

Dự báo và lịch can thiệp:
Thay vòng bi MC_CNC_TIEN_01: lên lịch tuần 3 tháng 6, downtime dự kiến 6 giờ.
Cân bằng dao MC_PHAY_02: thực hiện trong ca tối, downtime 2 giờ.
Chi phí dự kiến: 28 triệu đồng (vòng bi Schaeffler FAG + nhân công).
Lợi ích: tránh sự cố đột xuất ước tính 120 triệu (downtime + phụ tùng khẩn cấp).
""",
    },

    # ── Quality documents (5 docs) ────────────────────────────────────────
    {
        "id": "quality_iqc",
        "title": "Quy trình kiểm soát chất lượng đầu vào (IQC)",
        "content": """Quy trình kiểm soát chất lượng đầu vào — SOP-QC-IQC-001 phiên bản 3.0.

Phạm vi áp dụng:
Tất cả nguyên liệu thô và linh kiện nhập kho theo định mức AQL.
Vật tư chính: thép không gỉ 304/316, nhôm 6061, đồng thau C3604, thép SKD61.

Quy trình kiểm tra:
Bước 1: Nhận hàng và kiểm đếm số lượng so với PO. Ghi nhận batch number, ngày sản xuất.
Bước 2: Lấy mẫu theo bảng AQL tiêu chuẩn (ISO 2859-1).
  - Lô <500 đơn vị: AQL 1.0, cỡ mẫu phụ lục 1.
  - Lô 501-3,200: AQL 1.0, cỡ mẫu phụ lục 2.
Bước 3: Kiểm tra kích thước bằng CMM (Coordinate Measuring Machine) và caliper.
Bước 4: Kiểm tra độ nhám bề mặt (Ra) bằng máy đo độ nhám Mitutoyo.
Bước 5: Phân loại: Accept / Conditional Accept / Reject. Dán nhãn màu (xanh/vàng/đỏ).

Tiêu chí chấp nhận:
Kích thước: trong dung sai bản vẽ kỹ thuật. Độ nhám: Ra ≤ 1.6µm (gia công thô), ≤ 0.8µm (gia công tinh).
Ngoại quan: không vết nứt, không gỉ, không vết bẩn dầu mỡ.
Tỷ lệ lỗi cho phép IQC: dưới 0.5% (AQL 1.0 single sampling).
""",
    },
    {
        "id": "quality_fmea",
        "title": "FMEA - Phân tích rủi ro gia công trục inox 12mm",
        "content": """Phân tích các dạng lỗi và ảnh hưởng (FMEA) cho quy trình gia công trục inox 12mm (P001).

Thông tin tài liệu:
Sản phẩm: Trục inox 12mm (mã P001-VN). Quy trình: Tiện CNC trên Mazak QT-200.
Ngày cập nhật: 05/2026. Chủ trì: Kỹ sư chất lượng QE-003.

Các dạng lỗi chính (5 ưu tiên):
1. Sai kích thước đường kính (Ra > spec)
   Nguyên nhân: mòn dao, nhiệt độ cắt cao, rung máy. RPN = 8×7×6 = 336.
   Biện pháp: thay dao định kỳ 200 chi tiết, đo tự động mỗi 50 chi tiết.

2. Độ nhám Ra không đạt (Ra > 0.8µm)
   Nguyên nhân: tốc độ tiến dao sai, dao cùn. RPN = 7×6×5 = 210.
   Biện pháp: kiểm soát SPC tốc độ tiến dao, kiểm tra Ra sau mỗi 100 chi tiết.

3. Độ thẳng trục vượt dung sai
   Nguyên nhân: kẹp không đúng, nhiệt trong gia công. RPN = 9×5×4 = 180.
   Biện pháp: dùng steady rest khi gia công, đo biến dạng nhiệt.

4. Bề mặt xước, dập
   Nguyên nhân: va chạm khi vận chuyển, kẹp không đúng. RPN = 6×4×7 = 168.
   Biện pháp: dùng miếng đệm cao su khi kẹp, hộp chứa chuyên dụng.

5. Tạp chất phi kim loại trong vật liệu
   Nguyên nhân: chất lượng phôi thép đầu vào. RPN = 10×3×5 = 150.
   Biện pháp: kiểm tra spectro nhà cung cấp, PMI test 5%/lô.
""",
    },
    {
        "id": "quality_spc",
        "title": "Báo cáo SPC tháng 5/2026 - Đường kính trục inox",
        "content": """Báo cáo kiểm soát thống kê quá trình (SPC) tháng 5/2026 — đường kính trục inox 12mm.

Thông tin quy trình:
Đặc tính kiểm soát: đường kính ngoài trục inox 12mm (mã P001).
Giá trị danh nghĩa: 12.000mm. Dung sai: ±0.015mm.
Thiết bị đo: CMM Zeiss Contura (độ chính xác ±0.002mm). Tần suất lấy mẫu: 5 chi tiết/2 giờ.

Kết quả tháng 5 (480 điểm dữ liệu, 96 mẫu):
X-bar chart: 22 điểm nằm ngoài vùng kiểm soát 1σ (kiểm soát tốt).
R chart: Tất cả điểm trong giới hạn kiểm soát.
Cpk: 1.72 (vượt yêu cầu khách hàng 1.67).
Cp: 1.89. Process average: 12.002mm (dịch nhẹ +0.002mm so với nominal).
Tỷ lệ chi tiết ngoài dung sai: 0/480 = 0%.

Phân tích xu hướng:
Nhận thấy drift nhẹ về phía giới hạn trên vào ngày 15-18/5 (sau khi thay dao).
Nguyên nhân: dao mới cần break-in khoảng 50 chi tiết trước khi ổn định.
Khắc phục: bù offset +0.003mm trong 50 chi tiết đầu sau khi thay dao.
Khuyến nghị: cập nhật SOP thay dao để tự động bù offset.
""",
    },
    {
        "id": "quality_return",
        "title": "Phân tích hàng trả về khách hàng Q1/2026",
        "content": """Phân tích hàng trả về (Return Analysis) quý 1 năm 2026 — báo cáo chất lượng.

Tổng quan:
Tổng số lô hàng giao: 124 lô. Số lô bị trả về: 3 lô (tỷ lệ trả 2.4%).
Số chi tiết bị trả: 287 đơn vị (trên tổng 58,400 đơn vị giao = 0.49% — đạt mục tiêu <0.5%).
Khách hàng trả hàng: Honda VN (1 lô), SICI Corp (2 lô).

Chi tiết từng trường hợp:
Lô Honda HĐ-0126-L012:
  Lỗi: sai đường kính trục P001, 24 chi tiết lệch -0.020mm (ngoài dung sai -0.015mm).
  Nguyên nhân gốc: dụng cụ cắt bị mòn, SPC cảnh báo nhưng lệnh sửa chưa được thực hiện kịp thời.
  Biện pháp ngay lập tức: kiểm tra 100% lô liên quan, cô lập 12 chi tiết không đạt.
  Biện pháp căn bản: cập nhật quy trình phản hồi SPC — ngưỡng cảnh báo tự động dừng máy.

Lô SICI SC-0226-L007 và SC-0226-L009:
  Lỗi: xước bề mặt mức độ nhẹ trên 263 vỏ hộp số P002.
  Nguyên nhân: thay đổi phương pháp đóng gói của nhà thầu logistics mà không thông báo QC.
  Biện pháp: thiết kế lại bao bì đóng gói, kiểm tra 100% ngoại quan trước xuất kho.

Thống kê chi phí hàng trả về Q1: 35 triệu đồng (làm lại 12 triệu + logistics 23 triệu).
""",
    },
    {
        "id": "quality_audit",
        "title": "Báo cáo kiểm toán chất lượng nội bộ Q2/2026",
        "content": """Báo cáo kiểm toán chất lượng nội bộ (Internal Quality Audit) quý 2 năm 2026.

Phạm vi và chuẩn mực kiểm toán:
Chuẩn mực: ISO 9001:2015, IATF 16949:2016 (Toyota và Honda supply chain).
Bộ phận được kiểm toán: Sản xuất, Chất lượng, Kho, Mua hàng, Kỹ thuật.
Kiểm toán viên: AUD-001 (chứng chỉ ISO 9001 Lead Auditor từ BSI), AUD-002 (IATF Internal Auditor).

Kết quả kiểm toán:
Tổng điểm không phù hợp (NC): 7 NC (không có Major NC — điều kiện để duy trì chứng chỉ).
Minor NC:
  NC-01: Hồ sơ calibration thiết bị đo CMM-03 chưa cập nhật (hết hạn tháng 3, đến tháng 5 chưa làm).
  NC-02: Không có bằng chứng đào tạo nhân viên mới KTV-015 về SOP-QC-IQC-001.
  NC-03: Kho thành phẩm: 15 thùng hàng Accept không dán nhãn đúng vị trí.
  NC-04: Phiếu FM-001 (sự cố khẩn cấp) cho sự cố tháng 3 không có chữ ký giám sát.

Khuyến nghị cải thiện (OFI):
OFI-01: Triển khai calibration reminder tự động qua hệ thống CMMS.
OFI-02: Xây dựng ma trận năng lực (Skill Matrix) cho tất cả nhân viên.
Thời hạn khắc phục NC: 30 ngày. Theo dõi tái kiểm toán: 60 ngày.
""",
    },

    # ── Production reports (4 docs) ───────────────────────────────────────
    {
        "id": "production_may2026",
        "title": "Báo cáo sản xuất tháng 5/2026",
        "content": """Báo cáo sản xuất tháng 5 năm 2026 — nhà máy CNC The GenG Manufacturing.

Tổng kết sản lượng:
Kế hoạch: 18,500 đơn vị. Thực hiện: 17,840 đơn vị (96.4% kế hoạch).
Nguyên nhân hụt sản lượng 660 đơn vị: sự cố máy MC_CNC_TIEN_01 ngày 15/5 (mất 4 ca).
Sản phẩm chính: trục inox P001 (7,200 đơn vị), vỏ hộp số P002 (4,100 đơn vị), bu-lông P003 (6,540 đơn vị).

Hiệu suất theo dây chuyền:
LINE-A: 8,200 đơn vị (OEE 78.3%). LINE-B: 5,640 đơn vị (OEE 82.1%). LINE-C: 4,000 đơn vị (OEE 75.8%).
Tỷ lệ lỗi tháng 5: 0.42% (tổng 75 chi tiết lỗi, thấp hơn mục tiêu 0.5%).

Nguyên liệu tiêu thụ:
Thép không gỉ 304: 12.8 tấn (kế hoạch 13.2 tấn — tiết kiệm 3%).
Nhôm 6061: 4.1 tấn. Dụng cụ cắt (dao tiện, mũi khoan): 285 lưỡi.
Dầu tưới nguội: 840 lít. Điện năng: 145,000 kWh.

Giao hàng đúng hạn:
Tổng đơn hàng: 23 đơn. Giao đúng hạn: 21 đơn (91.3%). Giao trễ: 2 đơn (cả 2 do sự cố máy 15/5).
""",
    },
    {
        "id": "production_april2026",
        "title": "Báo cáo sản xuất tháng 4/2026",
        "content": """Báo cáo sản xuất tháng 4 năm 2026 — nhà máy CNC The GenG Manufacturing.

Tổng kết sản lượng tháng 4:
Kế hoạch: 18,000 đơn vị. Thực hiện: 18,450 đơn vị (102.5% kế hoạch — vượt kế hoạch).
Nguyên nhân vượt kế hoạch: tăng ca đêm 3 ngày do đơn hàng đột xuất từ Toyota.
Sản phẩm theo khách hàng: Honda 6,800 đơn vị, SICI 5,200 đơn vị, Toyota 4,500 đơn vị, khác 1,950.

Hiệu suất và chất lượng:
LINE-A OEE: 84.2% (tháng tốt nhất trong 6 tháng gần đây). LINE-B: 79.5%. LINE-C: 81.3%.
Tỷ lệ lỗi: 0.38% (69 chi tiết lỗi trên 18,450 — mức thấp kỷ lục).
MTBF (Mean Time Between Failures) tháng 4: 642 giờ (vượt mục tiêu 500 giờ).

Điểm nổi bật tháng 4:
Nhà máy đạt chứng nhận IATF 16949:2016 sau đánh giá giám sát BSI.
Triển khai thành công thử nghiệm IoT sensor trên 3 máy LINE-A (thu thập data real-time).
Tiết kiệm dầu tưới nguội 15% nhờ hệ thống tái chế mới lắp tháng 3.
""",
    },
    {
        "id": "production_plan_june2026",
        "title": "Kế hoạch sản xuất tháng 6/2026",
        "content": """Kế hoạch sản xuất tháng 6 năm 2026 — dự thảo được phê duyệt bởi Giám đốc Sản xuất.

Mục tiêu sản lượng tháng 6:
Tổng kế hoạch: 19,200 đơn vị (tăng 3.8% so với tháng 5 do đơn hàng tăng từ Toyota).
Cơ cấu: Trục inox P001: 7,500 đơn vị. Vỏ hộp số P002: 4,800 đơn vị. Bu-lông P003: 6,900 đơn vị.

Phân bổ theo dây chuyền:
LINE-A (Mazak tiện): 8,500 đơn vị — ưu tiên đơn hàng Honda và SICI (đúng hạn tháng 7).
LINE-B (phay CNC): 6,200 đơn vị — kết hợp gia công khuôn và chi tiết thương mại.
LINE-C (hàn robot): 4,500 đơn vị — tập trung cụm hàn cho Toyota.

Nguồn lực và nguyên liệu:
Thép không gỉ cần đặt: 14 tấn (đặt hàng trước 20/5 để đảm bảo tiến độ).
Nhân lực: kế hoạch 3 ca/ngày 6 ngày/tuần. Không tăng ca cuối tuần (tháng 6 có 2 ngày lễ).
Downtime kế hoạch cho bảo trì: 32 giờ (PM định kỳ + thay vòng bi MC_CNC_TIEN_01).
Mục tiêu OEE: 80% trung bình toàn nhà máy.
""",
    },
    {
        "id": "production_capacity",
        "title": "Phân tích công suất sản xuất và bottleneck 2026",
        "content": """Phân tích công suất và xác định nút thắt cổ chai (Bottleneck Analysis) nhà máy 2026.

Công suất lý thuyết và thực tế:
Giờ máy khả dụng: 3 ca × 8 giờ × 26 ngày = 624 giờ/tháng/dây chuyền.
Trừ downtime kế hoạch (PM 16h/tháng): 608 giờ khả dụng.
Tốc độ gia công P001 trung bình: 6 chi tiết/giờ trên LINE-A.
Công suất lý thuyết LINE-A: 608 × 6 = 3,648 chi tiết/tháng × 7 máy = 25,536 chi tiết/tháng.
Công suất thực tế (tính OEE 80%): 25,536 × 80% = 20,429 chi tiết/tháng.

Nút thắt cổ chai xác định:
Bottleneck 1: LINE-A (Tiện CNC) — công suất bị giới hạn bởi số máy (7 máy, tỷ lệ sử dụng 91%).
Bottleneck 2: Kiểm tra đầu ra (QC) — chỉ 2 CMM, kiểm tra mất 8 phút/chi tiết.
Bottleneck 3: Kho thành phẩm — diện tích 200m² tối đa 3 ngày tồn kho.

Đề xuất mở rộng công suất:
Ngắn hạn (3 tháng): tăng ca thêm LINE-B, giảm thời gian setup (SMED target 25%).
Trung hạn (6-12 tháng): mua thêm 1 máy tiện CNC (ưu tiên Mazak QT-300), thuê thêm CMM.
Dài hạn (2027): nghiên cứu thay LINE-A cũ nhất bằng máy 5 trục DMG Mori.
""",
    },

    # ── OEE reports (4 docs) ──────────────────────────────────────────────
    {
        "id": "oee_may2026",
        "title": "Báo cáo OEE tháng 5/2026",
        "content": """Báo cáo hiệu suất thiết bị tổng thể (OEE) tháng 5 năm 2026.

Tổng quan OEE toàn nhà máy:
OEE trung bình toàn nhà máy: 78.5%.
Availability: 91.2%. Performance: 88.3%. Quality: 97.4%.
OEE tháng 4 (tháng trước): 81.7% — giảm 3.2% do sự cố MC_CNC_TIEN_01.

Phân tích OEE theo máy:
MC_CNC_TIEN_01: OEE 65.2% (thấp nhất). Availability 71.5% do dừng máy 12 giờ ngày 15/5.
MC_CNC_TIEN_02: OEE 83.4%. MC_CNC_TIEN_03: OEE 86.1%.
MC_PHAY_02: OEE 82.1%. MC_ROBOT_01: OEE 75.8% (giảm do set up thêm fixture cho đơn Toyota).

Phân tích Six Big Losses tháng 5:
1. Dừng máy có kế hoạch (PM): 16 giờ.
2. Dừng máy đột xuất: 18.5 giờ (73% từ MC_CNC_TIEN_01).
3. Setup và điều chỉnh: 24 giờ (tăng do 6 lần chuyển đổi sản phẩm).
4. Dừng máy ngắn (<10 phút): 8.2 giờ tổng (chip nghẹt băng tải).
5. Giảm tốc độ: performance 88.3% do dao cũ cuối vòng đời.
6. Phế phẩm và làm lại: 0.42% (tương đương 3.4 giờ).

Kế hoạch cải tiến:
Thay vòng bi MC_CNC_TIEN_01 trong tháng 6 để nâng Availability lên >90%.
Triển khai SMED giảm thời gian setup — mục tiêu ≤25 phút/lần thay sản phẩm.
""",
    },
    {
        "id": "oee_q1_2026",
        "title": "Tổng kết OEE quý 1/2026",
        "content": """Tổng kết hiệu suất thiết bị (OEE) quý 1 năm 2026 — phân tích xu hướng 3 tháng.

OEE theo tháng Q1:
Tháng 1/2026: OEE 79.2% (Avail 92.1%, Perf 87.3%, Qual 98.3%).
Tháng 2/2026: OEE 76.8% (Avail 88.5%, Perf 88.0%, Qual 98.6%) — Tết âm lịch, sản xuất thưa.
Tháng 3/2026: OEE 82.4% (Avail 92.8%, Perf 90.1%, Qual 98.7%) — tháng tốt nhất Q1.
Trung bình Q1: OEE 79.5%.

Phân tích theo dây chuyền Q1:
LINE-A trung bình: 80.2%. LINE-B trung bình: 77.8%. LINE-C trung bình: 80.5%.
Máy có OEE cao nhất Q1: MC_CNC_TIEN_04 (85.6%). Thấp nhất: MC_PHAY_03 (72.1%).

Nguyên nhân mất OEE Q1:
Unplanned downtime: 95 giờ tổng (22% vì gãy dao, 35% vì lỗi điện, 43% vì lỗi cơ khí).
Giảm tốc độ: 85% trường hợp do dao tiệm cận hết tuổi thọ nhưng chưa đến ngưỡng thay.
Phế phẩm: 0.38% — kiểm soát tốt.

Cải tiến tập trung Q2/2026:
Mục tiêu OEE Q2: ≥82%. Ưu tiên: giảm unplanned downtime ≤60 giờ/quý.
Kế hoạch: triển khai bảo trì dự báo (PdM) trên LINE-A trong tháng 4-5.
""",
    },
    {
        "id": "oee_benchmark",
        "title": "Phân tích OEE so sánh ngành CNC Việt Nam 2025",
        "content": """Phân tích OEE so sánh với chuẩn ngành gia công CNC Việt Nam và khu vực (2025).

Chuẩn ngành (Industry Benchmark):
Gia công CNC trung bình ngành VN: OEE 60-70% (theo khảo sát VietMachine 2025).
Doanh nghiệp dẫn đầu (top quartile) VN: OEE 78-85%.
Chuẩn quốc tế (Nhật, Hàn): OEE 85-92% cho nhà máy tier-1 auto supplier.

Vị trí The GenG:
OEE trung bình 2025: 79.8% (từ Q2/2025 đến Q1/2026).
Xếp hạng: top quartile VN, cách chuẩn quốc tế 6-12 điểm %.
Điểm mạnh: Quality rate xuất sắc (98-99%), Availability ổn định.
Điểm cần cải thiện: Performance 85-88% (chuẩn dẫn đầu 90-95%).

Gap Analysis và Lộ trình:
Performance gap: dao già sử dụng quá thời hạn, tốc độ cắt chưa tối ưu.
Biện pháp: thuật toán dự báo tuổi thọ dao (Tool Life Management) — giảm downtime và tối ưu tốc độ.
Mục tiêu 2027: OEE ≥85% trên toàn nhà máy (theo lộ trình 5 năm "Excellence Manufacturing 2030").
""",
    },
    {
        "id": "oee_downtime_analysis",
        "title": "Phân tích downtime theo nguyên nhân 2025-2026",
        "content": """Phân tích chi tiết nguyên nhân dừng máy (Downtime Root Cause Analysis) 2025-2026.

Phân loại downtime theo nguồn gốc (12 tháng, n=287 sự cố):
Hư hỏng cơ khí: 38.7% (111 sự cố) — gãy dao cắt 42%, mòn vòng bi 28%, khác 30%.
Hư hỏng điện/điều khiển: 22.6% (65 sự cố) — lỗi encoder 35%, lỗi cảm biến 45%, khác 20%.
Setup và chỉnh máy: 18.1% (52 sự cố) — đặc biệt cao khi chuyển đổi sản phẩm.
Vật liệu đầu vào kém chất lượng: 11.5% (33 sự cố) — phôi cứng không đồng đều, ba via quá lớn.
Sự cố chất lỏng (dầu, nước): 5.2% (15 sự cố). Khác: 3.9% (11 sự cố).

Pareto Analysis — Top 5 Failure Modes:
1. Gãy dao cắt: 47 sự cố, 128 giờ downtime. Chi phí: 22 triệu (thay dao) + 45 triệu (downtime).
2. Lỗi encoder servo: 23 sự cố, 87 giờ. Chi phí: 35 triệu phụ tùng + 31 triệu downtime.
3. Mòn vòng bi trục chính: 18 sự cố, 72 giờ. Chi phí: 18 triệu phụ tùng + 26 triệu downtime.
4. Nghẹt chip băng tải: 15 sự cố, 11 giờ. Thường sửa nhanh <1 giờ.
5. Rò dầu trục Y: 12 sự cố, 24 giờ. Chi phí sửa chữa: 8 triệu.

Khuyến nghị:
Gãy dao: triển khai Tool Life Management — thay dao chủ động trước ngưỡng nguy hiểm.
Encoder: PM định kỳ và dự trữ encoder thường xuyên hỏng.
""",
    },

    # ── Inventory reports (4 docs) ────────────────────────────────────────
    {
        "id": "inventory_may2026",
        "title": "Báo cáo tồn kho tháng 5/2026",
        "content": """Báo cáo tồn kho cuối tháng 5 năm 2026 — nhà máy CNC The GenG Manufacturing.

Tổng quan tồn kho:
Tổng giá trị tồn kho: 5.2 tỷ đồng (tăng 8% so với tháng 4 do nhập thêm nguyên liệu cho đơn hàng Toyota T6).
Thành phẩm: 1,450 đơn vị (2.4 tỷ). WIP: 520 đơn vị (1.1 tỷ). Nguyên liệu: 1.7 tỷ.

Tồn kho nguyên liệu:
Thép không gỉ 304: 8.2 tấn (đủ cho 3.2 tuần sản xuất theo kế hoạch tháng 6).
Nhôm 6061: 3.1 tấn. Đồng thau: 0.8 tấn. Tình trạng: bình thường.
Dụng cụ cắt (dao tiện, mũi khoan): tồn kho 310 lưỡi (mức an toàn là 200 lưỡi).

Tồn kho thành phẩm theo SKU:
Trục inox P001: 680 đơn vị. Vỏ hộp số P002: 320 đơn vị. Bu-lông P003: 450 đơn vị.
Số ngày tồn kho (DSI): 28 ngày (tăng nhẹ từ 25 ngày tháng 4 — do P001 chậm xuất).

Vòng quay tồn kho (Inventory Turnover):
Tháng 5: 2.1 lần/tháng (đạt mục tiêu ≥2.0 lần/tháng).
Trung bình 6 tháng gần nhất: 2.3 lần/tháng. Xu hướng ổn định.
Chi tiết sắp hết nguyên liệu (dưới điểm đặt hàng): thép SKD61 — đặt ngay.
""",
    },
    {
        "id": "inventory_slow_moving",
        "title": "Phân tích tồn kho chậm luân chuyển và lỗi thời",
        "content": """Phân tích tồn kho chậm luân chuyển (Slow-Moving và Obsolete Inventory) tháng 6/2026.

Định nghĩa và tiêu chí:
Slow-Moving: không có xuất kho trong 30-90 ngày.
Obsolete: không có kế hoạch sử dụng, hoặc SKU bị loại khỏi danh mục sản phẩm.
Nguồn dữ liệu: hệ thống ERP, cross-check với kế hoạch sản xuất 6 tháng tới.

Tồn kho chậm luân chuyển xác định:
Phụ tùng máy cũ (LINE-A cũ — đã thay 2 máy tháng 12/2025):
  - Vòng bi 6304 2Z (dùng cho máy Mazak QT-200 cũ đã thay): 15 cái × 850,000đ = 12.75 triệu.
  - Carbon brush motor servo cũ (lỗi thời): 8 bộ × 1.2 triệu = 9.6 triệu.
  Đề xuất: thanh lý hoặc trả nhà cung cấp (có thỏa thuận buyback).

Nguyên liệu đặt thừa:
  - Thép đặc biệt SKD61 tồn 0.3 tấn (đơn hàng khuôn hủy tháng 2): 7.5 triệu.
  Đề xuất: bán cho nhà cung cấp phụ tùng tại giá thị trường.

Tổng giá trị tồn kho lỗi thời: 29.85 triệu. Kế hoạch xử lý: hoàn thành trong Q3/2026.
Trích lập dự phòng giảm giá hàng tồn kho: 5% tổng giá trị slow-moving = 1.5 triệu.
""",
    },
    {
        "id": "inventory_reorder",
        "title": "Chính sách đặt hàng và quản lý tồn kho nguyên liệu",
        "content": """Chính sách quản lý tồn kho và quy trình đặt hàng nguyên liệu — POL-WH-002 v2.1.

Mô hình tồn kho áp dụng:
The GenG sử dụng mô hình tái đặt hàng (Reorder Point, ROP) kết hợp EOQ.
Công thức ROP: ROP = (Nhu cầu trung bình/ngày) × (Lead time) + Safety Stock.
Safety Stock = Z × σ × √Lead_time (Z=1.65 cho service level 95%).

Thông số chính theo SKU:
Thép 304 (S001):
  Nhu cầu trung bình: 480 kg/ngày. Lead time: 7 ngày.
  Safety Stock: 2.8 tấn. ROP: 6.2 tấn. EOQ: 12 tấn.
Nhôm 6061 (S002):
  Nhu cầu: 145 kg/ngày. Lead time: 10 ngày.
  Safety Stock: 0.9 tấn. ROP: 2.35 tấn. EOQ: 6 tấn.
Dụng cụ cắt (T001):
  Nhu cầu: 11 lưỡi/ngày. Lead time: 5 ngày.
  Safety Stock: 80 lưỡi. ROP: 135 lưỡi. EOQ: 250 lưỡi.

Quy trình đặt hàng:
Hệ thống ERP (Odoo) tự động cảnh báo khi tồn kho chạm ROP.
Người duyệt đặt hàng: Trưởng bộ phận mua hàng (tới 50 triệu) / Giám đốc sản xuất (>50 triệu).
Ưu tiên nhà cung cấp theo cấp độ: Tier 1 (chứng chỉ đầy đủ), Tier 2, Tier 3 (khẩn cấp).
""",
    },
    {
        "id": "inventory_valuation",
        "title": "Đánh giá và phân bổ chi phí tồn kho - Tháng 6/2026",
        "content": """Đánh giá tồn kho và phân bổ chi phí theo phương pháp FIFO — Tháng 6/2026.

Phương pháp định giá tồn kho:
The GenG áp dụng phương pháp FIFO (First In First Out) theo chuẩn VAS 02 và IAS 2.
Kiểm kê thực tế: hàng tháng cho nguyên liệu chính, quý cho thành phẩm và WIP.

Kết quả đánh giá cuối tháng 6/2026:
Nguyên liệu thô (tính theo giá nhập FIFO):
  Thép không gỉ 304: 9.1 tấn × 38,500 đồng/kg = 350 triệu.
  Nhôm 6061: 3.4 tấn × 85,000 đồng/kg = 289 triệu.
  Tổng nguyên liệu: 812 triệu.
WIP (Work in Progress):
  Phân bổ chi phí chuyển đổi: nguyên liệu 60% + nhân công 25% + overhead 15%.
  Giá trị WIP: 580 đơn vị × 1,820,000 đ/đơn vị trung bình = 1,056 triệu.
Thành phẩm:
  1,320 đơn vị × giá thành sản xuất bình quân gia quyền 2,105,000đ/đơn vị = 2,779 triệu.

Tổng giá trị tồn kho tháng 6: 4,647 triệu đồng (giảm 553 triệu so với tháng 5).
Vòng quay tồn kho tháng 6: 2.4 lần/tháng (cải thiện từ 2.1 tháng 5).
""",
    },

    # ── Safety documents (3 docs) ─────────────────────────────────────────
    {
        "id": "safety_machine",
        "title": "Nội quy an toàn vận hành máy CNC",
        "content": """Nội quy an toàn lao động tại xưởng sản xuất CNC — NQ-ATLĐ-001 phiên bản 4.0.

Quy định bắt buộc cho tất cả nhân viên vào xưởng:
- Đeo kính bảo hộ polycarbonate ANSI Z87.1 khi vận hành hoặc đứng gần máy đang chạy.
- Giày bảo hộ mũi thép (tiêu chuẩn EN ISO 20345:2012 class S3) — bắt buộc mọi lúc trong xưởng.
- Không được mặc quần áo rộng, áo không cài cúc, đeo vòng tay, đồng hồ khi làm việc gần máy quay.
- Tóc dài phải buộc gọn và đội mũ bảo hộ khi đứng trong vùng vận hành máy.

Quy định vận hành máy CNC:
Trước khi khởi động: kiểm tra độ an toàn của dao (clamp lực mô-men đúng spec), kiểm tra coolant.
Trong khi chạy: không mở cửa buồng gia công khi trục chính đang quay.
Thay dao: tắt máy hoàn toàn, dán biển "Đang bảo trì - Không khởi động" trước khi tay chạm vào dao.
Lockout/Tagout: bắt buộc theo SOP-LOTO-001 cho mọi công việc bảo trì, sửa chữa.

Thiết bị bảo hộ bắt buộc theo khu vực:
Khu tiện CNC: kính + giày + găng tay chống dầu loại nhẹ (không dùng khi máy quay).
Khu hàn robot: kính hàn shade 10+, tấm chắn phòng tia UV, biển cảnh báo hồ quang điện.
Kho hóa chất: kính kín, khẩu trang lọc hơi hữu cơ, găng tay chống hóa chất.
""",
    },
    {
        "id": "safety_fire",
        "title": "Quy trình phòng cháy chữa cháy xưởng sản xuất",
        "content": """Quy trình phòng cháy chữa cháy (PCCC) tại xưởng sản xuất — SOP-PCCC-002.

Nhận diện nguồn nguy cơ cháy:
Dầu tưới nguội (dễ cháy nếu tiếp xúc nhiệt cao) — lưu trữ trong bồn kín cách nhiệt.
Dầu thủy lực và dầu hộp số máy CNC — thay dầu đúng chu kỳ, tránh rò rỉ.
Giẻ lau nhiễm dầu — thùng kim loại có nắp kín, thu gom hàng ngày.
Điện: tủ điện phải có RCD/RCCB, kiểm tra cáp định kỳ.

Hệ thống phát hiện và chữa cháy:
Hệ thống báo cháy: đầu dò nhiệt và khói (Hochiki), tự động gửi SMS ban quản lý.
Bình chữa cháy: bột ABC 8kg (mỗi 50m², kiểm tra 6 tháng/lần), CO2 5kg tại khu điện.
Sprinkler tự động: khu kho và khu hàn robot (ngưỡng kích hoạt 68°C).

Quy trình sơ tán khi có cháy:
Bước 1: Bấm nút báo cháy gần nhất (màu đỏ), kích hoạt hệ thống loa thông báo.
Bước 2: Cô lập máy móc — tắt khẩn cấp tổng (nút đỏ E-STOP tại cửa ra vào).
Bước 3: Tất cả nhân viên sơ tán qua lối thoát hiểm có đánh dấu, tập hợp tại điểm muster E1.
Bước 4: Trưởng ca điểm danh và báo cáo cho PCCC (cơ quan: 114).
Tập diễn cứu hỏa: 2 lần/năm (có biên bản và hồ sơ lưu trữ 5 năm).
""",
    },
    {
        "id": "safety_chemical",
        "title": "Quản lý hóa chất và nguy hiểm môi trường - Xưởng CNC",
        "content": """Quản lý hóa chất nguy hiểm và tuân thủ môi trường tại nhà máy CNC — ENV-001.

Danh mục hóa chất sử dụng và phân loại:
Dầu tưới nguội TRIM E206 (gốc khoáng): GHS Class 3 (dễ cháy nhẹ). Lưu trữ ≤200L/khu vực.
Dung môi tẩy rửa isopropanol 99% (IPA): GHS Class 3 (dễ cháy). Hạn chế 20L tại điểm dùng.
Chất bôi trơn LPS3 (WD40 công nghiệp): không phân loại nguy hiểm. Lưu trữ thường.
Axit HCl 10% (tẩy ba via): GHS Class 8 (ăn mòn). Tủ hóa chất chuyên dụng, khóa.

Quy định xử lý chất thải hóa chất:
Dầu thải sau thay: thu gom vào thùng 200L có nhãn "DẦU THẢI NGUY HẠI". Hợp đồng với Công ty MTĐT Bình Dương thu gom định kỳ.
Giẻ lau dính dầu: thu gom riêng, hợp đồng xử lý với đơn vị có phép.
Nước thải chứa dầu tưới nguội: qua hệ thống lọc tách dầu trước khi thải ra cống.
Tuân thủ: QCVN 40:2011/BTNMT (nước thải công nghiệp), Nghị định 08/2022/NĐ-CP (chất thải nguy hại).

Báo cáo môi trường:
Giám sát nước thải: hàng quý bởi đơn vị kiểm định độc lập. Mục tiêu: dưới ngưỡng cột B QCVN 40.
Báo cáo Đánh giá tác động môi trường (ĐTM) nộp Sở TNMT: hàng năm.
""",
    },

    # ── Finance documents (3 docs) ────────────────────────────────────────
    {
        "id": "finance_q1_2026",
        "title": "Báo cáo tài chính quý 1/2026",
        "content": """Báo cáo tài chính quý 1 năm 2026 — The GenG Manufacturing Co., Ltd.

Kết quả kinh doanh Q1/2026:
Doanh thu thuần: 28.5 tỷ đồng (tăng 12% YoY so với Q1/2025).
Giá vốn hàng bán (COGS): 21.8 tỷ đồng (76.5% doanh thu).
Lợi nhuận gộp: 6.7 tỷ đồng. Biên lợi nhuận gộp: 23.5%.
Chi phí bán hàng và quản lý: 1.9 tỷ. Chi phí tài chính: 0.35 tỷ.
Lợi nhuận trước thuế: 4.45 tỷ. Thuế TNDN (20%): 0.89 tỷ.
Lợi nhuận sau thuế: 3.56 tỷ đồng (biên 12.5%).

Phân tích doanh thu theo khách hàng Q1:
Honda Việt Nam: 9.2 tỷ (32.3%). SICI Corporation: 7.8 tỷ (27.4%). Toyota TMVN: 6.5 tỷ (22.8%).
Samsung SDI: 3.1 tỷ (10.9%). Khách hàng khác: 1.9 tỷ (6.6%).
Khách hàng mới Q1: 2 doanh nghiệp (Bosch và Denso Việt Nam, đang thử nghiệm mẫu).

Dòng tiền Q1:
Dòng tiền từ hoạt động kinh doanh: +5.2 tỷ.
Dòng tiền đầu tư: -2.8 tỷ (mua máy DMG Mori tháng 3).
Dòng tiền tài chính: -0.5 tỷ (trả nợ gốc vay ngắn hạn).
Tồn quỹ cuối Q1: 4.1 tỷ đồng. Hạn mức tín dụng còn lại: 8.5 tỷ.
""",
    },
    {
        "id": "finance_cost_analysis",
        "title": "Phân tích chi phí sản xuất chi tiết tháng 5/2026",
        "content": """Phân tích chi phí sản xuất chi tiết (Product Cost Analysis) tháng 5/2026.

Cơ cấu chi phí theo khoản mục:
Nguyên vật liệu trực tiếp: 11.2 tỷ (62.4% tổng chi phí sản xuất).
  - Thép không gỉ 304: 7.8 tỷ. Nhôm 6061: 2.1 tỷ. Vật liệu khác: 1.3 tỷ.
Nhân công trực tiếp: 2.8 tỷ (15.6%).
  - 60 công nhân sản xuất × lương bình quân 14.5 triệu/người/tháng + phụ cấp.
Chi phí sản xuất chung (Manufacturing Overhead): 3.9 tỷ (21.7%).
  - Khấu hao máy móc: 1.8 tỷ. Điện: 0.85 tỷ. Bảo trì: 0.65 tỷ. Dụng cụ cắt: 0.6 tỷ.

Giá thành sản phẩm theo SKU:
P001 (trục inox 12mm): giá thành 1,820,000đ/đơn vị. Giá bán: 2,250,000đ. Margin 19.1%.
P002 (vỏ hộp số nhôm): giá thành 3,400,000đ. Giá bán: 4,200,000đ. Margin 19.0%.
P003 (bu-lông đặc biệt): giá thành 315,000đ. Giá bán: 420,000đ. Margin 25.0%.

Phân tích biến động chi phí so với tháng 4:
Nguyên vật liệu tăng 3.2% (giá thép tăng theo LME). Nhân công tăng 1.5% (tăng lương tháng 5).
Khấu hao tăng 8.5% do đưa máy DMG Mori vào sử dụng từ tháng 4.
""",
    },
    {
        "id": "finance_budget",
        "title": "Kế hoạch ngân sách năm 2026-2027",
        "content": """Kế hoạch ngân sách và dự báo tài chính năm 2026-2027 — The GenG Manufacturing.

Dự báo doanh thu:
2026: 118 tỷ đồng (tăng trưởng 18% từ 100 tỷ năm 2025).
2027: 145 tỷ đồng (tăng trưởng 23% nhờ mở rộng thêm 2 khách hàng lớn).
Cơ sở: đơn hàng đã ký 85 tỷ (đến tháng 9/2026), đang đàm phán 25 tỷ còn lại.

Kế hoạch đầu tư:
2026: 15.5 tỷ đồng.
  - Mua 2 máy CNC (Mazak QT-300 + DMG Mori NMV3000): 12 tỷ.
  - Hệ thống CMMS và IoT sensor: 1.5 tỷ. Nâng cấp kho và WMS: 2 tỷ.
2027: 22 tỷ đồng.
  - Mở rộng xưởng thêm 2,000m² (xây dựng): 15 tỷ. Thiết bị mới: 7 tỷ.

Mục tiêu tài chính:
Biên lợi nhuận gộp 2026: ≥24% (cải thiện từ 22.8% năm 2025 nhờ tăng giá bán Toyota).
Hệ số nợ/VCSH: duy trì ≤1.5 lần. ROE mục tiêu: ≥20%.
Nguồn vốn đầu tư: vay ngân hàng 10 tỷ (lãi suất ưu đãi 7.5%/năm), VCSH 5.5 tỷ.
Điểm hòa vốn (Break-Even): doanh thu 75 tỷ/năm (tỷ lệ chi phí cố định/biến đổi = 40/60).
""",
    },
]


# ---------------------------------------------------------------------------
# Query set — 32 queries with ground-truth doc IDs
# Overlapping vocabulary: queries require distinguishing similar documents
# ---------------------------------------------------------------------------

_QUERIES: list[tuple[str, list[str]]] = [
    # Contracts
    ("hợp đồng Honda giá trị và điều khoản thanh toán", ["contract_honda"]),
    ("hợp đồng SICI Net 45 điều khoản thanh toán OEM", ["contract_sici"]),
    ("hợp đồng Toyota JIT kanban giao hàng đúng hạn", ["contract_toyota"]),
    ("hợp đồng Samsung vỏ cell pin RoHS truy xuất nguồn gốc", ["contract_samsung"]),
    ("hợp đồng Bosch phanh PPAP recall trách nhiệm sản phẩm", ["contract_bosch"]),
    ("bảo hành hợp đồng thời hạn điều khoản", ["contract_honda", "contract_sici"]),

    # Quotations
    ("báo giá máy tiện CNC Mazak đơn giá", ["quote_mazak"]),
    ("báo giá robot hàn Fanuc ARC nguồn hàn Lincoln", ["quote_fanuc"]),
    ("báo giá trung tâm gia công Mitsubishi bàn phay", ["quote_mitsubishi"]),
    ("báo giá HAAS VF-3 gia công khuôn mẫu phay đứng", ["quote_haas"]),
    ("báo giá máy 5 trục DMG Mori gia công titanium hàng không", ["quote_dmg"]),
    ("giá máy CNC thời gian giao hàng bảo hành dịch vụ sau bán", ["quote_mazak", "quote_mitsubishi"]),

    # Maintenance
    ("kế hoạch bảo trì phòng ngừa LINE-A LINE-B downtime kế hoạch 2026", ["maintenance_q1q2_2026"]),
    ("kết quả bảo trì quý 3 năm 2025 thay trục vít me", ["maintenance_q3q4_2025"]),
    ("bảo trì tổng thể cả năm ngân sách MTBF tỷ lệ PM CM", ["maintenance_annual_2026"]),
    ("quy trình xử lý sự cố khẩn cấp lockout tagout phân loại cấp độ", ["maintenance_emergency"]),
    ("phân tích rung động vòng bi PdM dự báo bảo trì SKF", ["maintenance_predictive"]),

    # Quality
    ("kiểm soát chất lượng đầu vào IQC AQL lấy mẫu CMM caliper", ["quality_iqc"]),
    ("FMEA phân tích rủi ro gãy dao RPN biện pháp phòng ngừa", ["quality_fmea"]),
    ("biểu đồ kiểm soát SPC Cpk dung sai kích thước xu hướng drift", ["quality_spc"]),
    ("hàng trả về return analysis nguyên nhân gốc rễ khắc phục", ["quality_return"]),
    ("kiểm toán nội bộ ISO 9001 IATF không phù hợp NC OFI", ["quality_audit"]),

    # Production
    ("sản lượng tháng 5 kế hoạch thực hiện OEE giao hàng đúng hạn", ["production_may2026"]),
    ("sản lượng tháng 4 vượt kế hoạch tăng ca Toyota IATF 16949", ["production_april2026"]),
    ("kế hoạch sản xuất tháng 6 phân bổ dây chuyền nguyên liệu cần đặt", ["production_plan_june2026"]),
    ("phân tích công suất bottleneck mở rộng nhà máy vít me dây chuyền", ["production_capacity"]),

    # OEE
    ("OEE nhà máy tháng 5 availability performance quality six big losses", ["oee_may2026"]),
    ("xu hướng OEE Q1 2026 ba tháng downtime đột xuất gãy dao encoder", ["oee_q1_2026"]),
    ("so sánh OEE ngành CNC Việt Nam chuẩn quốc tế gap analysis lộ trình", ["oee_benchmark"]),
    ("phân tích nguyên nhân downtime 2025-2026 pareto failure modes encoder vòng bi", ["oee_downtime_analysis"]),

    # Inventory
    ("tồn kho cuối tháng 5 giá trị WIP thành phẩm nguyên liệu DSI vòng quay", ["inventory_may2026"]),
    ("tồn kho chậm luân chuyển slow-moving obsolete phụ tùng thay thế lỗi thời", ["inventory_slow_moving"]),
]


# ---------------------------------------------------------------------------
# Benchmark functions
# ---------------------------------------------------------------------------

def _recall_at_k(retrieved_ids: list[str], relevant_ids: list[str], k: int = 5) -> float:
    top_k = set(retrieved_ids[:k])
    return 1.0 if any(r in top_k for r in relevant_ids) else 0.0


def _reciprocal_rank(retrieved_ids: list[str], relevant_ids: list[str]) -> float:
    for i, rid in enumerate(retrieved_ids, 1):
        if rid in relevant_ids:
            return 1.0 / i
    return 0.0


def _search_linear(
    query: str,
    *,
    query_vector: Any,
    tsquery_or: str | None,
    tenant_id: str,
    top_k: int,
    min_score: float,
    conn: Any,
) -> list[dict[str, Any]]:
    """Linear-70/30 fusion baseline: 0.7 × cosine_sim + 0.3 × ts_rank_cd."""
    if not tsquery_or:
        rows = conn.execute(
            f"""
            SELECT d.doc_id,
                   (1 - (c.embedding <=> %s::vector)) AS hybrid_score
            FROM document_chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE (1 - (c.embedding <=> %s::vector)) >= %s
              AND c.tenant_id = %s AND d.tenant_id = %s
            ORDER BY hybrid_score DESC
            LIMIT %s
            """,
            [query_vector, query_vector, min_score, tenant_id, tenant_id, top_k],
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT d.doc_id,
                   0.7 * (1 - (c.embedding <=> %s::vector))
                   + 0.3 * ts_rank_cd(c.content_tsv, to_tsquery('simple', %s), 1)
                   AS hybrid_score
            FROM document_chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE (1 - (c.embedding <=> %s::vector)) >= %s
              AND c.tenant_id = %s AND d.tenant_id = %s
            ORDER BY hybrid_score DESC
            LIMIT %s
            """,
            [query_vector, tsquery_or, query_vector, min_score, tenant_id, tenant_id, top_k],
        ).fetchall()
    return [dict(r) for r in rows]


def run_benchmark(database_url: str) -> dict[str, Any]:
    from document_store import (
        ingest_document,
        search_documents,
        _build_tsquery_or,
        ensure_document_tables,
    )
    from rag_embeddings import embed_query, to_pgvector
    from postgres_pool import acquire
    from request_context import RequestContext, set_request_context, reset_request_context
    from config import settings

    tenant_id = f"bench_{uuid.uuid4().hex[:8]}"
    ctx = RequestContext(org_id=tenant_id)
    token = set_request_context(ctx)
    ensure_document_tables()

    # ── Ingest corpus ──────────────────────────────────────────────────────
    print(f"\nBenchmark tenant: {tenant_id}")
    print(f"Ingesting {len(_CORPUS)} documents...")

    doc_id_map: dict[str, str] = {}  # corpus_id → actual doc_id
    with tempfile.TemporaryDirectory() as tmpdir:
        for doc in _CORPUS:
            path = Path(tmpdir) / f"{doc['id']}.md"
            path.write_text(doc["content"], encoding="utf-8")
            result = ingest_document(path, title=doc["title"], tenant_id=tenant_id)
            doc_id_map[doc["id"]] = result.doc_id
            print(f"  [{doc['id']}] → {result.chunks} chunks")

    # Build ground-truth using actual doc_ids
    queries_resolved = [
        (q, [doc_id_map[cid] for cid in cids if cid in doc_id_map])
        for q, cids in _QUERIES
    ]

    print(f"\nRunning {len(queries_resolved)} queries (top_k=5)...")

    min_score = 0.0  # low threshold so RRF/linear can compare apples-to-apples
    top_k = 5

    rrf_recall: list[float] = []
    rrf_mrr: list[float] = []
    lin_recall: list[float] = []
    lin_mrr: list[float] = []
    query_results: list[dict] = []

    with acquire(database_url) as conn:
        for query, relevant_doc_ids in queries_resolved:
            query_vec = to_pgvector(embed_query(query))
            tsq = _build_tsquery_or(query)

            # RRF (current implementation via search_documents)
            rrf_hits = search_documents(query, top_k=top_k, tenant_id=tenant_id, threshold=min_score)
            rrf_doc_ids = [h["doc_id"] for h in rrf_hits]
            r5_rrf = _recall_at_k(rrf_doc_ids, relevant_doc_ids, k=top_k)
            rr_rrf = _reciprocal_rank(rrf_doc_ids, relevant_doc_ids)

            # Linear 70/30 baseline
            lin_hits = _search_linear(
                query,
                query_vector=query_vec,
                tsquery_or=tsq,
                tenant_id=tenant_id,
                top_k=top_k,
                min_score=min_score,
                conn=conn,
            )
            lin_doc_ids = [h["doc_id"] for h in lin_hits]
            r5_lin = _recall_at_k(lin_doc_ids, relevant_doc_ids, k=top_k)
            rr_lin = _reciprocal_rank(lin_doc_ids, relevant_doc_ids)

            rrf_recall.append(r5_rrf)
            rrf_mrr.append(rr_rrf)
            lin_recall.append(r5_lin)
            lin_mrr.append(rr_lin)

            match_rrf = "✓" if r5_rrf > 0 else "✗"
            match_lin = "✓" if r5_lin > 0 else "✗"
            print(f"  RRF{match_rrf} Lin{match_lin} [{rr_rrf:.2f}/{rr_lin:.2f}] {query[:55]}")

            query_results.append({
                "query": query,
                "relevant_doc_ids": relevant_doc_ids,
                "rrf_recall5": r5_rrf,
                "rrf_mrr": rr_rrf,
                "lin_recall5": r5_lin,
                "lin_mrr": rr_lin,
            })

    # ── Results ────────────────────────────────────────────────────────────
    n = len(queries_resolved)
    rrf_r5 = sum(rrf_recall) / n
    rrf_mrr_avg = sum(rrf_mrr) / n
    lin_r5 = sum(lin_recall) / n
    lin_mrr_avg = sum(lin_mrr) / n

    print(f"\n{'='*60}")
    print(f"{'Metric':<20} {'Linear-70/30':>14} {'RRF (k=60)':>14} {'Delta':>10}")
    print(f"{'-'*60}")
    print(f"{'Recall@5':<20} {lin_r5:>14.3f} {rrf_r5:>14.3f} {rrf_r5-lin_r5:>+10.3f}")
    print(f"{'MRR':<20} {lin_mrr_avg:>14.3f} {rrf_mrr_avg:>14.3f} {rrf_mrr_avg-lin_mrr_avg:>+10.3f}")
    print(f"{'Queries hit@5':<20} {int(sum(lin_recall)):>14} {int(sum(rrf_recall)):>14} {int(sum(rrf_recall)-sum(lin_recall)):>+10}")
    print(f"{'Total queries':<20} {n:>14} {n:>14}")
    print(f"{'Corpus size':<20} {len(_CORPUS):>14} {len(_CORPUS):>14}")
    print(f"{'Embedding model':<20} {settings.RAG_EMBEDDING_MODEL or 'local-hash-v1':>24}")
    print(f"{'='*60}")

    conclusion = "RRF wins" if rrf_r5 > lin_r5 else ("Tie" if rrf_r5 == lin_r5 else "Linear wins")
    print(f"\nConclusion: {conclusion}")
    if abs(rrf_r5 - lin_r5) < 0.02:
        print("Delta < 0.02 — results not statistically distinguishable with local-hash-v1.")
        print("Run with text-embedding-3-small or multilingual-e5-base for meaningful comparison.")

    results = {
        "date": date.today().isoformat(),
        "corpus_docs": len(_CORPUS),
        "total_queries": n,
        "embedding_model": settings.RAG_EMBEDDING_MODEL or "local-hash-v1",
        "rrf": {"recall_at_5": round(rrf_r5, 4), "mrr": round(rrf_mrr_avg, 4)},
        "linear_7030": {"recall_at_5": round(lin_r5, 4), "mrr": round(lin_mrr_avg, 4)},
        "winner": conclusion,
        "queries": query_results,
    }

    # Cleanup
    reset_request_context(token)
    try:
        with acquire(database_url) as conn:
            conn.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tenant_id,))
            conn.execute("DELETE FROM documents WHERE tenant_id = %s", (tenant_id,))
        print(f"\nCleaned up tenant {tenant_id}")
    except Exception as e:
        print(f"Cleanup failed: {e}")

    return results


def _write_report(results: dict[str, Any], output_dir: Path) -> Path:
    today = results["date"]
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"rag-benchmark-{today}.json"
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    md_path = output_dir / f"rag-benchmark-{today}.md"
    rrf = results["rrf"]
    lin = results["linear_7030"]
    md = f"""# RAG Benchmark — {today}

## Summary

| Metric | Linear-70/30 | RRF (k=60) | Delta |
|--------|-------------|------------|-------|
| Recall@5 | {lin['recall_at_5']:.3f} | {rrf['recall_at_5']:.3f} | {rrf['recall_at_5']-lin['recall_at_5']:+.3f} |
| MRR | {lin['mrr']:.3f} | {rrf['mrr']:.3f} | {rrf['mrr']-lin['mrr']:+.3f} |

**Corpus:** {results['corpus_docs']} documents | **Queries:** {results['total_queries']} | **Winner:** {results['winner']}
**Embedding model:** `{results['embedding_model']}`

> If Delta < 0.02 with `local-hash-v1`, re-run with a semantic model
> (`text-embedding-3-small` or `multilingual-e5-base`) for meaningful comparison.
> The local hash is non-semantic — BM25 dominates and RRF/linear converge.

## Per-Query Results

| Query | RRF R@5 | RRF MRR | Lin R@5 | Lin MRR |
|-------|---------|---------|---------|---------|
"""
    for q in results["queries"]:
        short = q["query"][:60]
        md += f"| {short} | {q['rrf_recall5']:.1f} | {q['rrf_mrr']:.2f} | {q['lin_recall5']:.1f} | {q['lin_mrr']:.2f} |\n"

    md_path.write_text(md, encoding="utf-8")
    print(f"\nReport saved:\n  JSON: {json_path}\n  Markdown: {md_path}")
    return md_path


if __name__ == "__main__":
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("ERROR: DATABASE_URL not set", file=sys.stderr)
        print("Usage: DATABASE_URL=postgresql://ptsc:ptsc@localhost:5432/ptsc_ai python scripts/benchmark_rag_recall.py", file=sys.stderr)
        sys.exit(1)

    results = run_benchmark(db_url)
    output_dir = Path(__file__).resolve().parents[1] / "docs" / "demo-results"
    _write_report(results, output_dir)
