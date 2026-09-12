-- PMO Task Tracking Template Schema
-- Industry: corporate PMO / objective (OBT) + recurring-task governance
-- Single denormalized fact table — one row per subtask per reporting cycle.
-- Compatible with SQLite and PostgreSQL. ISO 8601 dates where dates are clean;
-- period/deadline text columns are free-form as captured from the source report.
--
-- DOMAINS (for NL→SQL grounding — filter on these exact strings):
--   task_status / task_force_status:
--     'Đang triển khai (đúng tiến độ)'   -- on track
--     'Đang triển khai (chậm tiến độ)'   -- delayed / behind schedule ("chậm tiến độ")
--     'Chưa thực hiện'                    -- not started
--     'Hoàn thành'                        -- completed
--     'Đóng'                              -- closed
--     'Vướng mắc/ cần hỗ trợ'             -- blocked / needs support
--   task_type_name:  'Trọng tâm' (key/focus) | 'Thường xuyên' (routine) | 'Chung' (general)
--   task_type_code:  'TT' | 'TX' | 'C'
--   "quá hạn" (overdue) is NOT a task_status value — it is derived: is_overdue = 1
--     (parsed from due_date / due_date_adjust containing the text 'Quá hạn').
--   task_status vs task_force_status: task_status is the unit's self-report;
--     task_force_status is the review board's assessment — compare for discrepancies.

CREATE TABLE IF NOT EXISTS fact_dtl_obt_task (
    subtask_code            TEXT PRIMARY KEY,          -- e.g. 2026-001-01 (unique per row)
    task_code               TEXT NOT NULL,             -- parent task, e.g. 2026-001 (1 task -> many subtasks)
    updated_at              TEXT,                      -- snapshot date, ISO 8601

    -- Classification
    task_type_code          TEXT,                      -- TT / TX / C
    task_type_name          TEXT,                      -- Trọng tâm / Thường xuyên / Chung
    task_group_code         TEXT,                      -- SXKD / DTU / ...
    task_group_name         TEXT,                      -- Sản xuất kinh doanh / Đầu tư / ...

    -- Ownership. "của <đơn vị/ban>" in a question filters lead_department, e.g.
    -- PTSC Marine, PTSC Quang Ngai, Ban Ke hoach Dau tu, POS, PPS, PV Shipyard.
    -- A question may name the unit by its ma ban chuc nang instead — KTSX is
    -- Ban Ky thuat San xuat, TCKT is Ban Tai chinh Ke toan, VP is Phong Van phong.
    -- Always compare against the full name stored here, never the code.
    lead_department         TEXT,                      -- owning department / unit
    cooperating_department  TEXT,                      -- supporting departments, free text, NOT the owner
    leader_name             TEXT,                      -- review-board leader who commented, usually empty

    -- Names / descriptions
    task_name               TEXT,
    task_description        TEXT,
    subtask_name            TEXT,
    subtask_description     TEXT,
    deliverables_output     TEXT,

    -- Status
    task_status             TEXT,                      -- unit self-reported status, see DOMAINS above
    task_force_status       TEXT,                      -- review-board assessed status, see DOMAINS above
    progress_status         TEXT,                      -- vs previous cycle, NULL means board still assessing

    -- Deadlines, free-form as captured, not guaranteed ISO
    planned_completion_date TEXT,
    due_date                TEXT,                      -- e.g. Quy IV/2026, Thuong xuyen, or text containing "Quá hạn"
    due_date_adjust         TEXT,                      -- adjusted deadline text, usually empty, also carries "Quá hạn"
    is_overdue              INTEGER NOT NULL DEFAULT 0, -- 1 when due_date or due_date_adjust contains "Quá hạn"
    -- Derived at load time by backend/pmo_normalize.py; raw text columns stay untouched.
    overdue_since           TEXT,
    days_overdue             INTEGER,
    origin_kind              TEXT,
    origin_period            TEXT,
    origin_age_months        INTEGER,
    unit_type                TEXT,
    incurred_period         TEXT,                      -- origin review cycle, e.g. GB-01/2026

    -- Narrative reporting fields (free text)
    execution_summary       TEXT,
    task_result             TEXT,
    next_plan               TEXT,
    overdue_reason          TEXT,
    proposed_recommendation TEXT,
    dept_comment            TEXT,
    task_note               TEXT,
    task_force_comments     TEXT,
    note_meeting            TEXT,

    -- Reporting cycle
    reporting_month         TEXT,                      -- e.g. T08
    reporting_quarter       TEXT,                      -- e.g. Quý 3/2026
    reporting_year          TEXT                       -- e.g. 2026
);

CREATE INDEX IF NOT EXISTS idx_obt_task_code        ON fact_dtl_obt_task (task_code);
CREATE INDEX IF NOT EXISTS idx_obt_lead_department  ON fact_dtl_obt_task (lead_department);
CREATE INDEX IF NOT EXISTS idx_obt_task_group       ON fact_dtl_obt_task (task_group_name);
CREATE INDEX IF NOT EXISTS idx_obt_task_type        ON fact_dtl_obt_task (task_type_code);
CREATE INDEX IF NOT EXISTS idx_obt_task_status      ON fact_dtl_obt_task (task_status);
CREATE INDEX IF NOT EXISTS idx_obt_is_overdue       ON fact_dtl_obt_task (is_overdue);
CREATE INDEX IF NOT EXISTS idx_obt_incurred_period  ON fact_dtl_obt_task (incurred_period);
CREATE INDEX IF NOT EXISTS idx_obt_reporting_month  ON fact_dtl_obt_task (reporting_month);
CREATE INDEX IF NOT EXISTS idx_obt_origin_period    ON fact_dtl_obt_task (origin_period);

-- One row per deadline part. A cell may contain several deadlines and free-text
-- markers; the loader owns this current-snapshot child table.
CREATE TABLE IF NOT EXISTS fact_dtl_obt_task_deadline (
    subtask_code     TEXT NOT NULL,
    task_code        TEXT NOT NULL,
    part_no          INTEGER NOT NULL,
    due_kind         TEXT NOT NULL,
    due_date         TEXT,
    due_quarter      TEXT,
    is_overdue_part  INTEGER NOT NULL DEFAULT 0,
    days_to_due      INTEGER,
    PRIMARY KEY (subtask_code, part_no)
);

CREATE INDEX IF NOT EXISTS idx_obt_deadline_subtask ON fact_dtl_obt_task_deadline (subtask_code);
CREATE INDEX IF NOT EXISTS idx_obt_deadline_quarter ON fact_dtl_obt_task_deadline (due_quarter);
