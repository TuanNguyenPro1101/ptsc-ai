"""pmo_task_tracking answer narrative — deterministic, scope-first.

Replaces the generic ranking/list narrative for PMO answers: states the applied
scope ("Phạm vi: …") so a mis-parsed filter is visible instead of silent, states
totals, handles ties, discloses truncation, and never adds template-generic
causes/actions (PMO rows carry no evidence for a cause). Scalar/ratio/summary
answers keep their existing sentence, prefixed with the scope.
"""
from __future__ import annotations

import re
from typing import Any

from schemas import InsightResponse
from semantic import field_labels

_STATUS_LABELS = {
    "on_track": "đúng tiến độ",
    "behind": "chậm tiến độ",
    "done": "hoàn thành",
    "not_started": "chưa thực hiện",
    "blocked": "vướng mắc/cần hỗ trợ",
}
_TYPE_LABELS = {"TT": "nhiệm vụ trọng tâm", "TX": "nhiệm vụ thường xuyên"}
_CONTENT_SCOPE = {"comments": "có ý kiến Tổ công tác", "recommendation": "có đề xuất, kiến nghị"}
_REASON_SCOPE = {
    "missing": "chưa giải trình lý do",
    "present": "đã có giải trình lý do",
}
_ENTITY_SUMMARY_LABELS = {
    "so_luong_count": "nhiệm vụ",
    "so_nhiem_vu_qua_han_count": "nhiệm vụ quá hạn",
    "so_nhiem_vu_dung_tien_do_count": "nhiệm vụ đúng tiến độ",
    "so_nhiem_vu_chua_tien_trien_count": "nhiệm vụ chưa có tiến triển",
    "so_nhiem_vu_chua_cap_nhat_count": "nhiệm vụ chưa cập nhật trạng thái",
}


def pmo_tags(rationale: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(rationale or "").split("|"):
        if part.startswith("pmo_") and "=" in part:
            key, _, value = part.partition("=")
            out[key] = value
    return out


def scope_sentence(tags: dict[str, str]) -> str:
    parts: list[str] = []
    if tags.get("pmo_subcode"):
        parts.append(f"hạng mục {tags['pmo_subcode']}")
    elif tags.get("pmo_code"):
        parts.append(f"nhiệm vụ {tags['pmo_code']}")
    if tags.get("pmo_depts"):
        parts.append(", ".join(tags["pmo_depts"].split("~")))
    elif tags.get("pmo_dept"):
        parts.append(tags["pmo_dept"])
    if tags.get("pmo_group"):
        parts.append(f"nhóm {tags['pmo_group']}")
    if tags.get("pmo_org") == "hq":
        parts.append("khối cơ quan Tổng công ty")
    elif tags.get("pmo_org") == "member":
        parts.append("đơn vị thành viên")
    if tags.get("pmo_type") in _TYPE_LABELS:
        parts.append(_TYPE_LABELS[tags["pmo_type"]])
    if tags.get("pmo_status") in _STATUS_LABELS:
        parts.append(f"trạng thái {_STATUS_LABELS[tags['pmo_status']]}")
    if tags.get("pmo_overdue") == "1" and tags.get("pmo_metric") != "overdue_ratio":
        parts.append("quá hạn")
    if tags.get("pmo_reason") in _REASON_SCOPE:
        parts.append(_REASON_SCOPE[tags["pmo_reason"]])
    if tags.get("pmo_progress") == "stalled":
        parts.append("chưa có tiến triển so với kỳ trước")
    if tags.get("pmo_mismatch") == "1":
        parts.append("đơn vị tự đánh giá khác Tổ công tác")
    if tags.get("pmo_origin") == "M":
        parts.append("mới nêu tại cuộc họp lần này (M)")
    elif tags.get("pmo_origin") == "PS":
        parts.append("phát sinh từ cuộc họp liền trước (PS)")
    elif tags.get("pmo_origin") == "oldest":
        parts.append("tồn đọng lâu nhất")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_to", "")):
        parts.append(f"có từ các kỳ giao ban năm {tags['pmo_origin_to'][:4]} trở về trước")
    if re.fullmatch(r"\d{4}-\d{2}", tags.get("pmo_origin_at", "")):
        parts.append(f"có từ cuộc họp tháng {_period_label(tags['pmo_origin_at'])}")
    deadline_scope = False
    if tags.get("pmo_due_unmarked") == "1":
        parts.append("đã qua mốc hạn nhưng báo cáo chưa ghi quá hạn (không tính hạng mục ghi 'Đóng')")
        deadline_scope = True
    elif tags.get("pmo_due_none") == "1":
        parts.append("không có mốc hạn cụ thể")
        deadline_scope = True
    elif tags.get("pmo_due_within"):
        parts.append(f"đến hạn trong {tags['pmo_due_within']} ngày tới")
        deadline_scope = True
    elif tags.get("pmo_due_q"):
        parts.append(f"có hạn trong {tags['pmo_due_q']}")
        deadline_scope = True
    elif tags.get("pmo_due_m"):
        parts.append(f"có hạn trong {tags['pmo_due_m']}")
        deadline_scope = True
    if tags.get("pmo_overdue_days") or tags.get("pmo_overdue_oldest") == "1":
        deadline_scope = True
    for content in tags.get("pmo_content", "").split("~"):
        if content in _CONTENT_SCOPE:
            parts.append(_CONTENT_SCOPE[content])
    if not parts:
        return "Phạm vi: toàn bộ nhiệm vụ (chưa áp dụng điều kiện lọc nào)."
    sentence = "Phạm vi: " + " · ".join(parts) + "."
    if deadline_scope:
        sentence += (
            " Hạng mục nhiều mốc hạn được tính nếu bất kỳ mốc nào thỏa; hạng mục ghi "
            "'Thường xuyên/Liên tục/Đóng/Theo tiến độ' không có mốc cụ thể nên không tính."
        )
    return sentence


def _noun(label: str) -> str:
    return re.sub(r"^số (lượng )?", "", label.strip().lower()) or label


def _period_label(period: Any) -> str:
    value = str(period or "")
    if re.fullmatch(r"\d{4}-\d{2}", value):
        return f"{value[5:7]}/{value[:4]}"
    return value


def _date_label(value: Any) -> str:
    text = str(value or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return f"{text[8:10]}/{text[5:7]}/{text[:4]}"
    return str(value or "")


def _fmt(value: Any) -> str:
    if isinstance(value, float) and value <= 1:
        return f"{value * 100:.1f}%".replace(".", ",")
    if isinstance(value, (int, float)):
        return f"{int(value):,}".replace(",", ".")
    return str(value)


def pmo_postprocess_insight(
    insight: InsightResponse,
    *,
    rows: list[dict[str, Any]],
    columns: list[str],
    planner: dict[str, Any],
) -> InsightResponse:
    tags = pmo_tags(str(planner.get("rationale") or ""))
    shape = tags.get("pmo_shape")
    if not shape:
        return insight
    limit = int(planner.get("limit") or 0)
    truncated = bool(limit) and len(rows) >= limit
    labels = field_labels(columns)
    summary = insight.summary
    trends = list(insight.trends or [])

    if shape == "detail":
        trends = []
        lookup_code = tags.get("pmo_subcode") or tags.get("pmo_code")
        if lookup_code:
            if not rows:
                summary = f"Không tìm thấy nhiệm vụ mã {lookup_code} trong dữ liệu hiện có."
            else:
                first = rows[0]
                department = str(first.get("lead_department") or "chưa xác định").strip()
                result = str(first.get("task_result") or "").strip()[:200] or "chưa báo cáo kết quả"
                noun = "Hạng mục" if tags.get("pmo_subcode") else "Nhiệm vụ"
                summary = f"{noun} {lookup_code} ({department}) có {len(rows)} hạng mục. Kết quả mới nhất: “{result}”."
        elif not rows:
            summary = "Không có nhiệm vụ nào khớp điều kiện."
        n_tasks = len({r.get("task_code") for r in rows if r.get("task_code")})
        if not lookup_code:
            if truncated:
                summary = (
                    f"Đang hiển thị {len(rows)} dòng đầu tiên — kết quả thực tế nhiều hơn. "
                    "Hãy lọc thêm theo ban, nhóm công việc hoặc loại nhiệm vụ."
                )
            elif rows:
                summary = f"Có {len(rows)} nhiệm vụ thành phần thuộc {n_tasks} nhiệm vụ."
        if not lookup_code and tags.get("pmo_origin") == "oldest" and rows:
            first = rows[0]
            origin_period = first.get("origin_period")
            age = first.get("origin_age_months")
            summary = (
                f"Tồn đọng lâu nhất: {n_tasks} nhiệm vụ có từ cuộc họp "
                f"{_period_label(origin_period)} ({_fmt(age)} tháng tính đến kỳ báo cáo)."
            )
        if not lookup_code and tags.get("pmo_overdue_oldest") == "1" and rows:
            first = rows[0]
            summary = (
                f"Quá hạn lâu nhất: {n_tasks} nhiệm vụ, mốc hạn {_date_label(first.get('overdue_since'))} "
                f"({_fmt(first.get('days_overdue'))} ngày tính đến {_date_label(first.get('updated_at'))})."
            )
    elif shape == "entity_summary" and rows:
        # This is a one-entity PMO report, not a ranking. The generic insight
        # fallback calls every single row a "top" group and emits heavy-style
        # concentration filler, which is both semantically wrong and outside
        # the PMO vocabulary gate.
        row = rows[0]
        dim_col = next((c for c in columns if isinstance(row.get(c), str)), None)
        facts = [
            f"{_fmt(row[col])} {_ENTITY_SUMMARY_LABELS[col]}"
            for col in columns
            if col in _ENTITY_SUMMARY_LABELS and isinstance(row.get(col), (int, float))
        ]
        if facts:
            entity = str(row.get(dim_col) or "phạm vi đã chọn") if dim_col else "Phạm vi đã chọn"
            summary = f"Tổng hợp {entity}: " + "; ".join(facts) + "."
        else:
            summary = "Không có chỉ số tổng hợp hợp lệ trong kết quả."
        trends = []
    elif shape == "scalar_count" and tags.get("pmo_origin") == "M" and rows:
        row = rows[0]
        count = row.get("so_luong_count")
        if count is None:
            count = row.get("so_hang_muc_count")
        same_month = row.get("so_nhiem_vu_moc_ky_nay_count")
        updated = str(row.get("ngay_cap_nhat") or "")[:7]
        summary = (
            f"{_fmt(count)} nhiệm vụ ghi 'M' — mới nêu tại cuộc họp lần này "
            f"(theo Khung báo cáo giao ban). Ngoài ra {_fmt(same_month)} nhiệm vụ "
            f"ghi mốc giao ban {_period_label(updated)} (cùng tháng kỳ báo cáo)."
        )
        trends = []
    elif shape in ("count_by_dim", "ratio_by_dim") and rows:
        dim_col = next((c for c in columns if isinstance(rows[0].get(c), str)), None)
        val_col = next(
            (c for c in columns if c != dim_col and isinstance(rows[0].get(c), (int, float))), None
        )
        if dim_col and val_col:
            trends = []
            values = [r[val_col] for r in rows if isinstance(r.get(val_col), (int, float))]
            ascending = tags.get("pmo_order") == "asc"
            best = min(values) if ascending else max(values)
            leaders = [str(r.get(dim_col)) for r in rows if r.get(val_col) == best]
            head = " và ".join(leaders[:3]) + (" (và các đơn vị khác)" if len(leaders) > 3 else "")
            rank = "thấp nhất" if ascending else "cao nhất"
            sentences: list[str] = []
            if shape == "count_by_dim" and not truncated:
                sentences.append(
                    f"Tổng cộng {_fmt(sum(values))} {_noun(labels.get(val_col, val_col))} "
                    f"trên {len(rows)} {labels.get(dim_col, dim_col).lower()}."
                )
            sentences.append(f"{head} {'cùng ' if len(leaders) > 1 else ''}{rank} với {_fmt(best)}.")
            summary = " ".join(sentences)

    relative_deadline = tags.get("pmo_due_within") or tags.get("pmo_overdue_days")
    if relative_deadline:
        anchor = None
        if rows:
            anchor = rows[0].get("ngay_cap_nhat") or rows[0].get("updated_at")
        if anchor:
            summary = f"{summary.rstrip('.')} Mốc thời gian tính đến ngày cập nhật {_date_label(anchor)}."

    return InsightResponse(
        **{
            **insight.model_dump(),
            "summary": f"{scope_sentence(tags)} {summary}".strip(),
            "trends": trends,
            "causes": [],
            "actions": [],
        }
    )
