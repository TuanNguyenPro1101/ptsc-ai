"""POC runner for the Report Review agent (LLM semantic review of PMO report text).

Runs each mode against the local pmo_task_tracking workspace and prints a table.
Requires the backend env (real OPENAI_API_KEY) and the loaded fact_dtl_obt_task data.

    cd ptsc-chat-data && .venv/bin/python scripts/poc_report_review.py
    .venv/bin/python scripts/poc_report_review.py --mode overdue_reason_class --limit 10
"""

from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from request_context import RequestContext, set_request_context  # noqa: E402


def _fmt(v: object, width: int) -> str:
    s = str(v if v is not None else "")
    s = " ".join(s.split())
    return (s[: width - 1] + "…") if len(s) > width else s.ljust(width)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", help="single mode; default runs all")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--org", default="default")
    args = ap.parse_args()

    set_request_context(RequestContext(org_id=args.org, user_id="poc@local", role="admin"))

    from agents.report_review import available_modes, run

    modes = [args.mode] if args.mode else [m["mode"] for m in available_modes()]
    for mode in modes:
        print("\n" + "=" * 100)
        res = run(mode, limit=args.limit)
        if res.get("error"):
            print(f"[{mode}] ERROR: {res.get('message')}")
            continue
        print(f"MODE: {mode}  —  {res['title']}")
        print(f"SUMMARY: {res['summary']}")
        print("-" * 100)
        print(f"{'subtask':<14}{'ban':<26}{'category':<22}{'evidence':<38}")
        print("-" * 100)
        for r in res["results"]:
            print(
                f"{_fmt(r['subtask_code'],14)}{_fmt(r['lead_department'],26)}"
                f"{_fmt(r['category'],22)}{_fmt(r['evidence'],38)}"
            )
            if r.get("verdict"):
                print(f"  ↳ {textwrap.shorten(r['verdict'], 94)}")
    print()
    try:
        from postgres_pool import close_all_pools

        close_all_pools()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
