# Commerce & Logistics — Sample RAG Corpus Manifest

Template: `commerce_logistics`
Total documents: 6
Language: Vietnamese

| File | doc_type | Department | Description |
|---|---|---|---|
| `chinh_sach_doi_tra.md` | policy | Operations / CS | Return & refund policy — conditions, process, timelines |
| `hop_dong_3pl.md` | contract | Supply Chain | Third-party logistics service agreement template with SLA |
| `sla_tai_xe.md` | policy | Logistics | Driver performance SLA — KPIs, bonuses, penalties |
| `nghi_dinh_10_2020_van_tai.md` | regulation | Compliance | VN Decree 10/2020 on road transport business — key excerpts |
| `dieu_khoan_khach_hang.md` | policy | Legal / CS | Customer terms & conditions — payment, delivery, data privacy |
| `quy_che_kho_van.md` | policy | Supply Chain | Warehouse operations policy — receiving, picking, cycle count |

## Usage

These documents are indexed into the tenant's RAG store during template ingestion (F2.2).
Users can ask questions like:
- *"Chính sách hoàn hàng marketplace quy định bao nhiêu ngày?"*
- *"Hợp đồng 3PL có quy định gì về phạt vi phạm SLA giao hàng?"*
- *"Theo Nghị định 10/2020, xe tải bao nhiêu tấn phải có GPS?"*
