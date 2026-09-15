"""pmo_task_tracking answer narrative — deterministic, scope-first.

Replaces the generic ranking/list narrative for PMO answers: states the applied
scope ("Phạm vi: …") so a mis-parsed filter is visible instead of silent, states
totals, handles ties, discloses truncation, and never adds template-generic
causes/actions (PMO rows carry no evidence for a cause). Scalar/ratio/summary
answers keep their existing sentence, prefixed with the scope.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from schemas import InsightResponse
from semantic import field_labels

_STATUS_LABELS = {
    "on_track": "đúng tiến độ",
    "behind": "chậm tiến độ",
    "done": "hoàn thành",
    "not_done": "chưa hoàn thành",
    "not_started": "chưa thực hiện",
    "blocked": "vướng mắc/cần hỗ trợ",
}
_TYPE_LABELS = {"TT": "nhiệm vụ trọng tâm", "TX": "nhiệm vụ thường xuyên"}
_CONTENT_SCOPE = {"comments": "có ý kiến Tổ công tác", "recommendation": "có đề xuất, kiến nghị"}
_REASON_SCOPE = {
    "missing": "chưa giải trình lý do",
    "present": "đã có giải trình lý do",
}
_RATIO_CONDITION_LABELS = {
    "focus": "nhiệm vụ trọng tâm",
    "routine": "nhiệm vụ thường xuyên",
    "overdue": "quá hạn",
    "explained": "đã có giải trình lý do",
    "no_reason": "chưa giải trình lý do",
    "reported": "đã báo cáo kết quả",
    "no_status": "chưa cập nhật trạng thái",
    "done": "hoàn thành",
    "not_done": "chưa hoàn thành",
    "stalled": "chưa có tiến triển",
}
_ENTITY_SUMMARY_LABELS = {
    "so_luong_count": "nhiệm vụ",
    "so_nhiem_vu_qua_han_count": "nhiệm vụ quá hạn",
    "so_nhiem_vu_qua_han_da_giai_trinh_count": "quá hạn đã giải trình",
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


_PMO_CATALOG_LABELS = {
    "task_group_name": "nhóm công việc",
    "task_type_name": "loại nhiệm vụ",
    "task_status": "tình trạng công việc",
    "lead_department": "ban chủ trì / đơn vị",
}


def scope_sentence(tags: dict[str, str]) -> str:
    parts: list[str] = []
    ratio_mode = bool(tags.get("pmo_num"))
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
    if not ratio_mode and tags.get("pmo_type") in _TYPE_LABELS:
        parts.append(_TYPE_LABELS[tags["pmo_type"]])
    if not ratio_mode and tags.get("pmo_status") in _STATUS_LABELS:
        parts.append(f"trạng thái {_STATUS_LABELS[tags['pmo_status']]}")
    if not ratio_mode and tags.get("pmo_overdue") == "1" and tags.get("pmo_metric") != "overdue_ratio":
        parts.append("quá hạn")
    if not ratio_mode and tags.get("pmo_reported") == "1":
        parts.append("đã báo cáo kết quả")
    elif not ratio_mode and tags.get("pmo_reported") == "0":
        parts.append("chưa báo cáo kết quả")
    if not ratio_mode and tags.get("pmo_reason") in _REASON_SCOPE:
        parts.append(_REASON_SCOPE[tags["pmo_reason"]])
    if not ratio_mode and tags.get("pmo_progress") == "stalled":
        parts.append("chưa có tiến triển so với kỳ trước")
    if tags.get("pmo_mismatch") == "1":
        parts.append("đơn vị tự đánh giá khác Tổ công tác")
    if ratio_mode:
        parts.extend(
            _RATIO_CONDITION_LABELS[key]
            for key in tags.get("pmo_pop", "").split("~")
            if key in _RATIO_CONDITION_LABELS
        )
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
    # Only a content term the question NAMED narrows the rows. A code lookup
    # selects the same columns without filtering, so claiming "có ý kiến Tổ công
    # tác" there would describe a filter that was never applied.
    if tags.get("pmo_content_filter") == "1":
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


def _fmt(value: Any, column: str = "") -> str:
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if str(column).endswith("_ratio"):
            return f"{float(value) * 100:.1f}%".replace(".", ",")
        return f"{int(value):,}".replace(",", ".")
    return str(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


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
    elif shape == "catalog":
        # A danh-mục question is answered by the catalogue itself, not by a
        # ranking of tasks. Two readings: one code ("ATCL là ban nào?") or the
        # whole list ("có những nhóm công việc nào?").
        trends = []
        dim_col = next((c for c in _PMO_CATALOG_LABELS if c in columns), "")
        label = _PMO_CATALOG_LABELS.get(dim_col, "danh mục")
        asked_code = tags.get("pmo_catalog_code", "")
        if not dim_col or not rows:
            summary = f"Kỳ dữ liệu hiện có không ghi nhận {label} nào khớp yêu cầu."
        elif asked_code and len(rows) == 1:
            # "ATCL là ban nào?" — answer the mapping, using the code the reader
            # typed (departments carry no code column in the task table).
            row = rows[0]
            code = str(row.get("ma_danh_muc") or "").strip() or asked_code
            name = str(row.get(dim_col) or "").strip()
            # A department's own name already says what it is ("Ban …", "PTSC …"),
            # so repeating the dimension label reads as noise.
            named = name if dim_col == "lead_department" else f"{label} “{name}”"
            summary = (
                f"{code} là {named} — {_fmt(row.get('so_luong_count'))} "
                "nhiệm vụ trong kỳ dữ liệu này."
            )
            # The same code can belong to two danh mục (TT: Trọng tâm / Truyền
            # thông). Name the other reading rather than leave the reader unsure
            # which one they were given.
            alt_noun, _, alt_name = tags.get("pmo_catalog_alt", "").partition(":")
            if alt_name:
                summary += f" Lưu ý: {code} cũng là mã {alt_noun} “{alt_name}”."
        elif len(rows) == 1:
            # A list ask that found exactly one value. Saying only "X là …" would
            # hide the more important fact: the rest of the published catalogue
            # does not appear in this snapshot at all.
            row = rows[0]
            name = str(row.get(dim_col) or "").strip()
            summary = (
                f"Kỳ dữ liệu này chỉ ghi nhận 1 {label}: {name} "
                f"({_fmt(row.get('so_luong_count'))} nhiệm vụ). Các giá trị khác trong "
                "danh mục đã ban hành không xuất hiện ở kỳ này."
            )
        else:
            ranked = sorted(
                (r for r in rows if _is_number(r.get("so_luong_count"))),
                key=lambda r: -float(r["so_luong_count"]),
            )[:3]
            top = ", ".join(
                f"{r.get(dim_col)} ({_fmt(r.get('so_luong_count'))})" for r in ranked
            )
            summary = (
                f"Kỳ dữ liệu này ghi nhận {len(rows)} {label}"
                + (f". Nhiều nhiệm vụ nhất: {top}" if top else "")
                + f". Danh sách đầy đủ ở tab Dữ liệu — đây là các {label} có xuất hiện"
                " trong kỳ, không phải toàn bộ danh mục đã ban hành."
            )
    elif shape == "entity_summary" and rows:
        # This is a one-entity PMO report, not a ranking. The generic insight
        # fallback calls every single row a "top" group and emits heavy-style
        # concentration filler, which is both semantically wrong and outside
        # the PMO vocabulary gate.
        row = rows[0]
        dim_col = next((c for c in columns if isinstance(row.get(c), str)), None)
        facts = [
            f"{_fmt(row[col], col)} {_ENTITY_SUMMARY_LABELS[col]}"
            for col in columns
            if col in _ENTITY_SUMMARY_LABELS and _is_number(row.get(col))
        ]
        if facts:
            entity = str(row.get(dim_col) or "phạm vi đã chọn") if dim_col else "Phạm vi đã chọn"
            summary = f"Tổng hợp {entity}: " + "; ".join(facts) + "."
        else:
            summary = "Không có chỉ số tổng hợp hợp lệ trong kết quả."
        trends = []
    elif shape == "overview" and rows:
        row = rows[0]
        total = row.get("so_luong_count")
        overdue = row.get("so_nhiem_vu_qua_han_count")
        unexplained = row.get("so_nhiem_vu_qua_han_chua_giai_trinh_count")
        reported = row.get("so_nhiem_vu_da_bao_cao_ket_qua_count")
        focus = row.get("so_nhiem_vu_trong_tam_count")
        on_track = row.get("so_nhiem_vu_dung_tien_do_count")

        def _share(part: Any) -> str:
            if not (_is_number(part) and _is_number(total)) or not float(total):
                return ""
            share = float(part) / float(total) * 100
            return " ({}%)".format(f"{share:.1f}".replace(".", ","))

        sentences = [f"Tổng {_fmt(total)} nhiệm vụ trong kỳ dữ liệu."]
        if _is_number(overdue):
            late = f"{_fmt(overdue)} nhiệm vụ quá hạn{_share(overdue)}"
            if _is_number(unexplained) and float(unexplained):
                late += f", trong đó {_fmt(unexplained)} chưa giải trình lý do"
            sentences.append(late + ".")
        if _is_number(reported):
            sentences.append(f"{_fmt(reported)} nhiệm vụ đã báo cáo kết quả{_share(reported)}.")
        trailing = []
        if _is_number(focus):
            trailing.append(f"{_fmt(focus)} nhiệm vụ trọng tâm")
        if _is_number(on_track):
            trailing.append(f"{_fmt(on_track)} nhiệm vụ được ghi nhận đúng tiến độ")
        if trailing:
            sentences.append(" và ".join(trailing) + ".")
        summary = " ".join(sentences)
        # The reader's next question is always "ai đang chậm" — the derived
        # breakdown chart under this answer is what answers it.
        trends = []
    elif shape == "ratio" and rows:
        row = rows[0]
        ratio_col = next((col for col in columns if col.endswith("_ratio")), "")
        num = row.get("so_thoa_dieu_kien_count")
        den = row.get("so_hang_muc_count") if "so_hang_muc_count" in row else row.get("so_luong_count")
        value = row.get(ratio_col)
        label = labels.get(ratio_col, ratio_col) if ratio_col else "Tỷ lệ"
        # The scope sentence is prepended in front of this one, so it opens a
        # sentence and has to be capitalised like one.
        label = label[:1].upper() + label[1:]
        noun = "hạng mục" if tags.get("pmo_unit") == "subtask" else "nhiệm vụ"
        summary = f"{label}: {_fmt(value, ratio_col)} ({_fmt(num)}/{_fmt(den)} {noun})."
        if _is_number(num) and float(num) == 0:
            summary += " Chưa có nhiệm vụ nào thỏa điều kiện trong kỳ báo cáo này."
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
    elif shape == "scalar_count" and rows:
        # Without this the generic insight ranks the lone row's date column as if
        # it were a dimension ("2026-08-21 đang dẫn đầu…").
        row = rows[0]
        count_col = next((col for col in columns if col.endswith("_count") and _is_number(row.get(col))), None)
        if count_col:
            summary = f"{_fmt(row.get(count_col), count_col)} {_noun(labels.get(count_col, count_col))}."
        else:
            summary = "Không có số liệu tổng hợp hợp lệ trong kết quả."
        trends = []
    elif shape in ("count_by_dim", "ratio_by_dim") and rows:
        dim_col = next((c for c in columns if isinstance(rows[0].get(c), str)), None)
        val_col = next(
            (c for c in columns if c != dim_col and _is_number(rows[0].get(c))), None
        )
        if dim_col and val_col:
            trends = []
            values = [r[val_col] for r in rows if _is_number(r.get(val_col))]
            ascending = tags.get("pmo_order") == "asc"
            best = min(values) if ascending else max(values)
            leaders = [str(r.get(dim_col)) for r in rows if r.get(val_col) == best]
            head = " và ".join(leaders[:3]) + (" (và các đơn vị khác)" if len(leaders) > 3 else "")
            rank = "thấp nhất" if ascending else "cao nhất"
            sentences: list[str] = []
            if values and min(values) == max(values):
                # Nothing separates the groups, so there is no leader to name.
                # "Ban A và Ban B (và các đơn vị khác) cao nhất với 0,0%" reads as
                # a ranking of a column where every value is the same.
                dim_name = labels.get(dim_col, dim_col).lower()
                metric_name = labels.get(val_col, val_col).lower()
                if shape == "count_by_dim" and not truncated:
                    sentences.append(
                        f"Tổng cộng {_fmt(sum(values), val_col)} {_noun(labels.get(val_col, val_col))} "
                        f"trên {len(rows)} {dim_name}."
                    )
                if float(best) == 0:
                    sentences.append(
                        f"Chưa có {metric_name} ở bất kỳ {dim_name} nào trong kỳ dữ liệu này."
                    )
                else:
                    sentences.append(
                        f"Toàn bộ {len(rows)} {dim_name} đều ở mức {_fmt(best, val_col)} "
                        f"{metric_name} — không có chênh lệch để xếp hạng."
                    )
            elif shape == "ratio_by_dim":
                leader_row = next((r for r in rows if r.get(val_col) == best), rows[0])
                num = leader_row.get("so_thoa_dieu_kien_count")
                den = leader_row.get("so_hang_muc_count") if "so_hang_muc_count" in leader_row else leader_row.get("so_luong_count")
                sentences.append(f"{head} {rank} với {_fmt(best, val_col)} ({_fmt(num)}/{_fmt(den)} nhiệm vụ).")
                if _is_number(den) and float(den) < 5:
                    sentences[-1] += " — mẫu nhỏ, cần thận trọng khi so sánh."
            else:
                # A truncated list has no trustworthy total, but the leader IS the
                # answer to a "top N" question — never drop it (P0 behaviour).
                if not truncated:
                    sentences.append(
                        f"Tổng cộng {_fmt(sum(values), val_col)} {_noun(labels.get(val_col, val_col))} "
                        f"trên {len(rows)} {labels.get(dim_col, dim_col).lower()}."
                    )
                sentences.append(f"{head} {'cùng ' if len(leaders) > 1 else ''}{rank} với {_fmt(best, val_col)}.")
                if truncated:
                    sentences.append(
                        f"Đang hiển thị {len(rows)} {labels.get(dim_col, dim_col).lower()} đầu tiên."
                    )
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
            # A catalogue is not a filtered set of tasks, so the scope sentence
            # ("Phạm vi: toàn bộ nhiệm vụ…") would describe something the answer
            # is not about.
            "summary": summary.strip() if shape == "catalog" else f"{scope_sentence(tags)} {summary}".strip(),
            "trends": trends,
            # The LLM's "anomalies" on a single-snapshot task table are unfounded
            # commentary, and carry other templates' vocabulary with them
            # (observed: "bất thường về doanh thu/billing"). Same reason as causes.
            "anomalies": [],
            "causes": [],
            "actions": [],
        }
    )
