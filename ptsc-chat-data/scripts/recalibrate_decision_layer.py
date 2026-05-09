"""Decision-layer recalibration script (P2/F2).

Joins `audit_log` × `feedback` by `query_id` and computes precision / recall
of each decision mode (`auto`, `auto_with_explain`, `clarification`) against
the user's thumbs rating. Recommends new threshold values when the current
calibration is wrong.

Run weekly during pilot:

    python scripts/recalibrate_decision_layer.py --window-days 7

Output (JSON to stdout, plus optional file under docs/decision-recalibration/):

    {
      "window_days": 7,
      "samples": 247,
      "feedback_samples": 89,
      "by_mode": {
        "auto":               {"total": 198, "feedback": 71, "positive": 60, "negative": 11, "positive_rate": 0.845},
        "auto_with_explain":  {"total":  35, "feedback": 12, "positive":  9, "negative":  3, "positive_rate": 0.750},
        "clarification":      {"total":  14, "feedback":  6, "positive":  5, "negative":  1, "positive_rate": 0.833}
      },
      "current_thresholds": {"auto": 0.8, "clarify": 0.5},
      "recommended_thresholds": {"auto": 0.78, "clarify": 0.5},
      "reasoning": "auto positive rate 0.845 (target 0.85), shifting auto threshold down by 0.02"
    }

The recommended thresholds are written into the report so PM can paste them
into `.env` (`DECISION_AUTO_CONFIDENCE`, `DECISION_CLARIFY_CONFIDENCE`).
This script does **not** auto-update thresholds — that requires PM sign-off.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings


# Target positive rates by mode. Modes that fall below trigger a threshold
# nudge in the recommended values.
MODE_POSITIVE_TARGET = {
    "auto": 0.85,             # AUTO must be high-trust
    "auto_with_explain": 0.75,
    "clarification": 0.70,    # ok to be lower; we did ask the user
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _aggregate(window_days: int, db_path: str) -> dict[str, Any]:
    cutoff_iso = (_utcnow() - timedelta(days=window_days)).isoformat() + "Z"
    if not Path(db_path).exists():
        return {"window_days": window_days, "samples": 0, "feedback_samples": 0, "by_mode": {}}
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        existing_tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "audit_log" not in existing_tables:
            return {"window_days": window_days, "samples": 0, "feedback_samples": 0, "by_mode": {}}
        # Total queries by mode in window.
        mode_totals = conn.execute(
            """
            SELECT COALESCE(NULLIF(decision_mode, ''), 'unset') AS mode,
                   COUNT(*) AS n
            FROM audit_log WHERE created_at >= ?
            GROUP BY mode
            """,
            (cutoff_iso,),
        ).fetchall()

        # Feedback joined by query_id (only if feedback table exists).
        if "feedback" in existing_tables:
            feedback_rows = conn.execute(
                """
                SELECT COALESCE(NULLIF(a.decision_mode, ''), 'unset') AS mode,
                       f.rating,
                       COUNT(*) AS n
                FROM feedback f
                JOIN audit_log a ON a.query_id = f.query_id
                WHERE f.created_at >= ?
                GROUP BY mode, f.rating
                """,
                (cutoff_iso,),
            ).fetchall()
        else:
            feedback_rows = []
    finally:
        conn.close()

    by_mode: dict[str, dict[str, Any]] = {
        row["mode"]: {"total": int(row["n"]), "feedback": 0, "positive": 0, "negative": 0, "positive_rate": 0.0}
        for row in mode_totals
    }
    for row in feedback_rows:
        mode = row["mode"]
        bucket = by_mode.setdefault(mode, {"total": 0, "feedback": 0, "positive": 0, "negative": 0, "positive_rate": 0.0})
        bucket["feedback"] += int(row["n"])
        if row["rating"] == "up":
            bucket["positive"] += int(row["n"])
        elif row["rating"] == "down":
            bucket["negative"] += int(row["n"])

    for mode, bucket in by_mode.items():
        if bucket["feedback"] > 0:
            bucket["positive_rate"] = round(bucket["positive"] / bucket["feedback"], 4)

    samples = sum(bucket["total"] for bucket in by_mode.values())
    feedback_samples = sum(bucket["feedback"] for bucket in by_mode.values())
    return {
        "window_days": window_days,
        "samples": samples,
        "feedback_samples": feedback_samples,
        "by_mode": by_mode,
    }


def _recommend_thresholds(
    by_mode: dict[str, dict[str, Any]],
    current_auto: float,
    current_clarify: float,
) -> dict[str, Any]:
    """Heuristic: nudge `DECISION_AUTO_CONFIDENCE` based on AUTO positive rate.

    - AUTO positive < target -> raise auto threshold (be more conservative)
    - AUTO positive >> target AND clarification rate > target -> lower auto
      threshold (we're overly defensive).
    Always keep `clarify <= auto`.
    """
    auto_bucket = by_mode.get("auto") or {}
    auto_pos_rate = float(auto_bucket.get("positive_rate") or 0.0)
    auto_feedback = int(auto_bucket.get("feedback") or 0)
    target_auto = MODE_POSITIVE_TARGET["auto"]

    rec_auto = current_auto
    rec_clarify = current_clarify
    reasoning: list[str] = []

    if auto_feedback < 10:
        reasoning.append(
            f"AUTO feedback sample size ({auto_feedback}) below 10 — keeping current thresholds, recommend re-running next week."
        )
    else:
        # Step size scales with how far we are from target.
        step = max(0.01, min(0.05, abs(auto_pos_rate - target_auto)))
        if auto_pos_rate + 0.02 < target_auto:
            rec_auto = round(min(0.99, current_auto + step), 3)
            reasoning.append(
                f"AUTO positive rate {auto_pos_rate:.2%} below target {target_auto:.2%} — raising auto threshold by {step:.2f}."
            )
        elif auto_pos_rate > target_auto + 0.05:
            clarification_bucket = by_mode.get("clarification") or {}
            clarification_pos = float(clarification_bucket.get("positive_rate") or 0.0)
            target_clarification = MODE_POSITIVE_TARGET["clarification"]
            if clarification_pos > target_clarification:
                rec_auto = round(max(rec_clarify + 0.05, current_auto - step), 3)
                reasoning.append(
                    f"AUTO positive rate {auto_pos_rate:.2%} >> target — and clarification path is also strong. Loosening auto threshold by {step:.2f}."
                )
            else:
                reasoning.append(
                    f"AUTO positive rate {auto_pos_rate:.2%} above target but clarification feedback weak; keeping auto threshold."
                )
        else:
            reasoning.append(f"AUTO positive rate {auto_pos_rate:.2%} on target — no change recommended.")

    if rec_clarify >= rec_auto:
        rec_clarify = max(0.0, round(rec_auto - 0.30, 3))
        reasoning.append("Clarify threshold pinned to auto - 0.30 to keep ordering intact.")

    return {
        "current_thresholds": {"auto": current_auto, "clarify": current_clarify},
        "recommended_thresholds": {"auto": rec_auto, "clarify": rec_clarify},
        "reasoning": " ".join(reasoning),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Decision-layer recalibration: aggregate audit_log × feedback and recommend new thresholds.")
    parser.add_argument("--window-days", type=int, default=7)
    parser.add_argument("--db-path", default=settings.DB_PATH, help="SQLite path holding audit_log + feedback (defaults to settings.DB_PATH).")
    parser.add_argument("--report-dir", default=str(ROOT_DIR / "docs" / "decision-recalibration"), help="Where to write the JSON report. Empty disables.")
    args = parser.parse_args()

    base = _aggregate(args.window_days, args.db_path)
    rec = _recommend_thresholds(
        base["by_mode"],
        current_auto=float(settings.DECISION_AUTO_CONFIDENCE),
        current_clarify=float(settings.DECISION_CLARIFY_CONFIDENCE),
    )
    report = {**base, **rec, "generated_at": _utcnow().isoformat() + "Z"}
    output = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    print(output)

    if args.report_dir:
        report_dir = Path(args.report_dir)
        report_dir.mkdir(parents=True, exist_ok=True)
        ts = _utcnow().strftime("%Y%m%dT%H%M%S")
        (report_dir / f"recalibration-{ts}.json").write_text(output, encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
