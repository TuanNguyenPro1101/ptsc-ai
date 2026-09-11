"""Report Review Agent — POC for LLM semantic review of PMO report text.

Scope: proof-of-capability on the single-snapshot pmo_task_tracking dataset.
Each mode runs ONE deterministic SQL to pull the relevant free-text columns,
then a SINGLE batched LLM call classifies every row. Output is a structured
table + a short summary — the shape the customer's Q28–Q35 need once
multi-period history data is available.

NOT wired into the chat pipeline. Reachable via POST /api/agents/report-review/run
(admin/analyst gated) and scripts/poc_report_review.py.

Modes (all read fact_dtl_obt_task):
  - overdue_reason_class  : classify overdue_reason → khách quan / chủ quan / hỗn hợp   (cust. Q32)
  - report_substance      : task_result vs task_description/next_plan → có tiến triển
                            cụ thể / chỉ nêu trạng thái / hứa hẹn lặp lại              (cust. Q29–Q30)
  - status_vs_taskforce   : rows where task_status (self-report) conflicts with
                            task_force_status (review board)                          (cust. Q34)
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from config import settings
from data_connector import build_data_connector
from llm import generate_text_sync
from observability import utcnow_iso
from request_context import get_current_org_id
from planner_text import normalize_text

_MAX_ROWS = 25
_MAX_TEXT_CHARS = 700  # per free-text field sent to the LLM (keeps the batch prompt bounded)

_MODES: dict[str, dict[str, str]] = {
    "overdue_reason_class": {
        "title": "Phân loại nguyên nhân chậm tiến độ / quá hạn",
        "sql": """
            SELECT subtask_code, subtask_name, lead_department, overdue_reason,
                   execution_summary, task_force_comments
            FROM fact_dtl_obt_task
            WHERE is_overdue = 1
              AND (
                NULLIF(TRIM(overdue_reason), '') IS NOT NULL
                OR NULLIF(TRIM(execution_summary), '') IS NOT NULL
                OR NULLIF(TRIM(task_force_comments), '') IS NOT NULL
              )
            ORDER BY subtask_code
            LIMIT {limit}
        """,
        "instruction": (
            "Với mỗi nhiệm vụ, đọc `overdue_reason` và phân loại nguyên nhân:\n"
            "- \"khách quan\": do đối tác/khách hàng, thời tiết, cơ chế/chính sách, phê duyệt "
            "cấp trên, yếu tố ngoài tầm kiểm soát của đơn vị.\n"
            "- \"chủ quan\": do thiếu nhân sự, chậm hoàn thiện hồ sơ, năng lực nội bộ, phối hợp nội bộ kém.\n"
            "- \"hỗn hợp\": có cả hai.\n"
            "`evidence` = trích đúng cụm từ trong nguyên nhân dẫn tới phân loại (tối đa 25 từ)."
        ),
    },
    "report_substance": {
        "title": "Đánh giá thực chất nội dung báo cáo",
        "sql": """
            SELECT subtask_code, subtask_name, lead_department,
                   task_description, task_result, next_plan
            FROM fact_dtl_obt_task
            WHERE task_result IS NOT NULL AND TRIM(task_result) <> ''
            ORDER BY subtask_code
            LIMIT {limit}
        """,
        "instruction": (
            "Với mỗi nhiệm vụ, so sánh `task_result` với `task_description` và `next_plan`, phân loại:\n"
            "- \"tiến triển cụ thể\": báo cáo nêu khối lượng/mốc/kết quả đo được đã làm thêm.\n"
            "- \"chỉ nêu trạng thái\": chỉ mô tả 'đang triển khai', 'đang thực hiện' mà không có kết quả cụ thể.\n"
            "- \"hứa hẹn lặp lại\": chủ yếu nói 'sẽ hoàn thành', 'dự kiến', lặp lại kế hoạch cũ.\n"
            "`evidence` = cụm từ tiêu biểu trong task_result (tối đa 25 từ)."
        ),
    },
    "status_vs_taskforce": {
        "title": "Đối chiếu tự đánh giá của đơn vị vs tổ công tác",
        "sql": """
            SELECT subtask_code, subtask_name, lead_department,
                   task_status, task_force_status, task_force_comments
            FROM fact_dtl_obt_task
            WHERE task_status IS NOT NULL AND task_force_status IS NOT NULL
              AND task_status <> task_force_status
            ORDER BY subtask_code
            LIMIT {limit}
        """,
        "instruction": (
            "Mỗi dòng là nhiệm vụ mà trạng thái đơn vị tự báo (`task_status`) khác với đánh giá "
            "của tổ công tác (`task_force_status`). Phân loại mức lệch:\n"
            "- \"đơn vị lạc quan hơn\": đơn vị báo tốt hơn tổ công tác (vd tự báo Hoàn thành, tổ công tác Chưa đạt).\n"
            "- \"tổ công tác lạc quan hơn\": ngược lại.\n"
            "- \"khác nhóm\": lệch nhưng không so được mức độ.\n"
            "`evidence` = tóm tắt điểm lệch dựa trên task_force_comments nếu có (tối đa 25 từ)."
        ),
    },
}

_SYSTEM_PROMPT = (
    "Bạn là trợ lý rà soát báo cáo giao ban. Phân tích văn bản tiếng Việt và trả về "
    "DUY NHẤT một JSON array, không thêm chữ nào khác. Mỗi phần tử: "
    '{"subtask_code": str, "category": str, "verdict": str (1 câu ngắn), '
    '"evidence": str, "confidence": number 0..1}. '
    "Chỉ dùng dữ liệu được cung cấp; không bịa số liệu."
)


def available_modes() -> list[dict[str, str]]:
    if not getattr(settings, "REPORT_REVIEW_ENABLED", False):
        return []
    return [{"mode": k, "title": v["title"]} for k, v in _MODES.items()]


def _run_sql(sql: str) -> tuple[list[dict[str, Any]], list[str]]:
    connector = build_data_connector(settings.DB_PATH)

    async def _go() -> tuple[list[dict[str, Any]], list[str]]:
        return await connector.execute(sql)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        # called from an async context without await — run in a fresh loop thread
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(_go())).result()
    return asyncio.run(_go())


def _parse_json_array(text: str) -> list[dict[str, Any]]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1] if "```" in raw[3:] else raw.strip("`")
        raw = raw[4:].strip() if raw.lower().startswith("json") else raw
    start = raw.find("[")
    if start == -1:
        return []
    end = raw.rfind("]")
    candidate = raw[start : end + 1] if end > start else raw[start:]
    try:
        parsed = json.loads(candidate)
        return [p for p in parsed if isinstance(p, dict)]
    except Exception:
        pass
    # Salvage a truncated array: keep objects up to the last complete "}".
    last_obj = candidate.rfind("}")
    if last_obj != -1:
        try:
            parsed = json.loads(candidate[: last_obj + 1] + "]")
            return [p for p in parsed if isinstance(p, dict)]
        except Exception:
            pass
    return []


def run(mode: str, *, limit: int | None = None) -> dict[str, Any]:
    if not getattr(settings, "REPORT_REVIEW_ENABLED", False):
        return {"error": "disabled", "message": "Report review đang tắt theo chính sách pilot."}
    spec = _MODES.get(mode)
    if not spec:
        return {"error": "unknown_mode", "message": f"mode phải thuộc {list(_MODES)}"}

    row_cap = max(1, min(int(limit or _MAX_ROWS), _MAX_ROWS))
    sql = spec["sql"].format(limit=row_cap).strip()
    rows, columns = _run_sql(sql)

    # Bound each free-text field so the batch prompt stays within output limits.
    def _clip(v: Any) -> Any:
        if isinstance(v, str) and len(v) > _MAX_TEXT_CHARS:
            return v[:_MAX_TEXT_CHARS] + " …[cắt bớt]"
        return v

    rows = [{k: _clip(val) for k, val in r.items()} for r in rows]

    if not rows:
        return {
            "mode": mode,
            "title": spec["title"],
            "tenant_id": get_current_org_id(),
            "row_count": 0,
            "results": [],
            "summary": "Không có dòng dữ liệu phù hợp trong kỳ hiện tại (data mẫu chỉ có 1 kỳ T08).",
            "sql": sql,
            "generated_at": utcnow_iso(),
        }

    user_prompt = (
        f"{spec['instruction']}\n\n"
        f"DỮ LIỆU ({len(rows)} nhiệm vụ, JSON):\n"
        f"{json.dumps(rows, ensure_ascii=False)}"
    )
    llm_text = generate_text_sync(
        kind="insight",
        system_prompt=_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        max_output_tokens=3600,
    )
    verdicts = {v.get("subtask_code"): v for v in _parse_json_array(llm_text)}

    results: list[dict[str, Any]] = []
    text_columns = {
        "overdue_reason", "execution_summary", "task_force_comments",
        "task_description", "task_result", "next_plan", "task_status", "task_force_status",
    }
    for r in rows:
        code = r.get("subtask_code")
        v = verdicts.get(code) or {}
        evidence = str(v.get("evidence") or "").strip()
        row_text = " ".join(str(r.get(column) or "") for column in text_columns)
        evidence_verified = bool(evidence) and normalize_text(evidence) in normalize_text(row_text)
        results.append(
            {
                "subtask_code": code,
                "subtask_name": r.get("subtask_name"),
                "lead_department": r.get("lead_department"),
                "category": str(v.get("category") or "").strip() or "(không phân loại được)",
                "verdict": str(v.get("verdict") or "").strip(),
                "evidence": evidence,
                "evidence_verified": evidence_verified,
                "confidence": v.get("confidence"),
            }
        )

    cat_counts: dict[str, int] = {}
    for item in results:
        if not item["evidence_verified"]:
            continue
        cat_counts[item["category"]] = cat_counts.get(item["category"], 0) + 1
    breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(cat_counts.items(), key=lambda kv: -kv[1]))
    summary = f"{spec['title']} — {len(results)} nhiệm vụ. Phân bố: {breakdown}."

    return {
        "mode": mode,
        "title": spec["title"],
        "tenant_id": get_current_org_id(),
        "row_count": len(results),
        "results": results,
        "summary": summary,
        "category_breakdown": cat_counts,
        "sql": sql,
        "generated_at": utcnow_iso(),
    }
