# Handback — Chart grammar (phương án A)

**Ngày:** 2026-09-13  
**Target branch:** `feature/pmo-task-tracking`  
**Base:** `84151d9` — brief 20  
**Implementation worktree:** clone tạm `chart-grammar-20260913`; chưa merge vào `v7-fast-track`.

## Kết quả

Đã thực hiện phương án A: hợp đồng chart additive, story tất định từ chính rows, chart PMO giữ tổng khi cắt top-N, bar ngang cho nhãn dài, palette kể chuyện, reference line, source footer, copy PNG, và chart trong báo cáo giao ban.

`ChartConfig` mới đều optional/default `None`, nên payload chart cũ vẫn deserialize được.

## Commit receipts

| Cụm | Commit | Receipt chính |
|---|---|---|
| Contract | `b3b5fed` | 5 trường optional trên backend/frontend; `test_chart_story.py` |
| Deterministic story | `c56e758` | R1–R5, vi-VN rounding, no-fabrication/invalid-input tests |
| Shared templates | `ed66b6d` | fallback + sanitized LLM chart đều dùng story; `test_pmo_shared_changes.py` |
| PMO story/reconciliation | `cc30a50` | source/takeaway/highlight/reference; sort + “còn lại” giữ tổng |
| PMO source note guard | `13a48c7` | chart PMO đã tồn tại cũng nhận source + kỳ + n |
| FE presentation/export | `842a1ca` | bar ngang, direct labels, stable palette, reference line, ResultPanel, PNG export |
| Meeting brief SVG | `72f702d` | đúng một SVG, 6 thanh lấy từ section counts, escape label |
| Cache namespace | `2a93080` | `CACHE_KEY_VERSION = "sql-v117-chart-grammar"` |

## Shared changes và guard tests

- `ChartConfig.orientation`, `takeaway`, `highlight`, `reference`, `source_note`: `tests/backend/test_chart_story.py::test_chart_config_new_fields_default_to_none` và frontend type-check.
- `backend/chart_story.py`: hàm thuần, không I/O/LLM; test từng luật R1–R5, phân bố phẳng, rows rỗng/không số, và digit provenance trong `test_chart_story.py`.
- `backend/insight.py`: `_sanitize_chart` và `_fallback_chart_configs` đều gắn story bằng `metric_family_for_column` + `_x_is_time_axis`; `test_pmo_shared_changes.py` bảo vệ cả hai nhánh.
- Render-boundary cũ vẫn giữ nguyên: chart thiếu `unit_metadata` tiếp tục degrade thành bảng; guard hiện hành ở `phase2-ui.test.tsx` vẫn xanh.
- PMO chart: `chart_rows_with_others` sắp xếp giảm dần, gộp count tail thành một dòng `n ban ... còn lại`, không cộng ratio; `test_pmo_analysis.py` kiểm tra 27 nhóm, 9 rows, và tổng reconciliation.
- FE: `resolveOrientation`, `barFill`, `svgToDataUrl` đều là hàm thuần có test; `phase2-ui.test.tsx` kiểm tra takeaway/sanitize/source footer.
- Meeting brief: `test_pmo_p1.py::test_meeting_brief_html_has_one_escaped_section_chart` kiểm tra đúng một SVG, giá trị section, escape, không external asset.

## Gate receipts

Các lệnh chạy trên implementation clone, trừ demo dùng frozen DB read-only tại `/Users/zik/ORCA/ptsc-chat-data/ptsc_demo.db`.

| Gate | Kết quả |
|---|---|
| `ruff check backend/ tests/ scripts/ --select E,F,W --ignore E501,E402` | PASS |
| `pytest tests/backend -q` | **2051 passed / 26 skipped / 116 deselected** |
| Frontend Vitest Node 22 | **37 files / 220 tests passed** |
| `npm run build` | PASS, Vite production build |
| `python scripts/check_schema_sync.py --all` | PASS — 41 bảng / 5 template |
| `python scripts/verify_demo_9q_local.py ...ptsc_demo.db` | **9/9 PASS** |
| mechanical eval trong `request_context_scope(RequestContext(org_id="mechanical_manufacturing"))` | **25/25 PASS** |

## Evidence boundary / chưa thể claim

- `python tests/eval/pmo_task_tracking_eval.py --strict-all` (**70/70 live HTTP**) là **NOT_RUN**. Hiện không có backend ở `localhost:8010`; Docker socket bị từ chối và không có Postgres/PMO snapshot local khả dụng để chạy đúng evaluator. Không thay thế bằng unit/offline output.
- Ảnh before/after PMO count-by-dim, PMO ratio, heavy và bản in A4 chưa được capture trong session này; browser UAT/export A4 vì vậy **NOT_RUN**. Unit/render gates đã chạy, nhưng không được gọi là browser visual PASS.
- `rm -rf ptsc-chat-data/.cache/` không thực hiện vì safety guard của `AGENTS.md` yêu cầu xác nhận owner trước khi xoá `.cache`. Cache namespace đã bump; eval không dùng cache cũ theo key mới.

## Đã không làm

- Không làm phương án B: stacked / bullet / waterfall / lollipop; không đổi thư viện chart.
- Không đụng Stripe, không thêm LLM surface, không merge/push `v7-fast-track`, không mở PR vào v7.
- Không commit dữ liệu khách hàng, `backend/docs/`, demo result snapshots hay `.claude/`.

## Handover

Các commit trên cần được cherry-pick vào `feature/pmo-task-tracking`, kiểm tra lại `git log`/gates trên branch target, rồi owner mới quyết định push/merge. Không có kết luận “70/70” hay “visual UAT PASS” trong handback này.
