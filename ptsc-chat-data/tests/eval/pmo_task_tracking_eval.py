"""PMO task-tracking golden-set eval — answer-level, against a running backend.

Runs every item in templates/pmo_task_tracking/eval_golden_set.jsonl through
POST /api/query on a live backend and grades the ANSWER (numbers, filters,
columns, honest abstain), not just the plan shape. Expected values are
recomputed from each item's `reference_sql` against the same database the
backend reads, so a reseeded snapshot re-grades itself; a mismatch with the
snapshot stored in the JSONL is reported as DRIFT.

Opt-in (NOT part of `pytest tests/backend`): the PTSC snapshot is customer data
and is not committed, so this needs the dataset loaded locally
(scripts/load_pmo_dataset.py) and the backend running with the default org
pointed at the pmo_task_tracking template.

Usage:
    python tests/eval/pmo_task_tracking_eval.py                 # all items
    python tests/eval/pmo_task_tracking_eval.py --priority P0   # demo gate
    python tests/eval/pmo_task_tracking_eval.py --only PMO-S1,PMO-F1 --verbose
    python tests/eval/pmo_task_tracking_eval.py --strict        # exit 1 on any P0 fail
    python tests/eval/pmo_task_tracking_eval.py --strict-all    # exit 1 on any fail (P1 gate)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_SET = ROOT / "templates" / "pmo_task_tracking" / "eval_golden_set.jsonl"
DEFAULT_API = "http://localhost:8010"
DEFAULT_DSN = "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai"

# Vocabulary from other templates (plus the "nhóm top N" ranking artefact) that must
# never reach a PMO user. Kept narrow on purpose: "hợp đồng"/"lợi nhuận" legitimately
# occur inside PTSC task text, which a content narrative may quote. The last two are
# generic trend filler with no basis in a single-snapshot task table (brief 16, T9).
HEAVY_VOCAB = ("doanh thu", "oee", "giao đúng hạn", "billing", "nhóm top", "đảo chiều", "phản ứng sớm")


def _resolve_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        return dsn
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                return line.split("=", 1)[1].strip().strip('"')
    return DEFAULT_DSN


def _num(value: Any) -> Any:
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        return round(value, 4)
    return value


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _close(actual: Any, expected: float, *, ratio: bool) -> bool:
    if not _is_number(actual):
        return False
    actual = float(actual)
    if ratio:
        return abs(actual - expected) <= 0.005 or abs(actual - expected * 100) <= 0.5
    return abs(actual - expected) < 1e-9


def _compute_expected(conn: psycopg.Connection, item: dict[str, Any]) -> dict[str, Any] | None:
    sql = item.get("reference_sql")
    if not sql:
        return None
    rows = conn.execute(sql).fetchall()
    check = item["check"]
    if check == "scalar":
        return {"value": _num(rows[0][0])}
    if check in ("breakdown", "top"):
        pairs = [[r[0], _num(r[1])] for r in rows]
        top_value = pairs[0][1]
        out: dict[str, Any] = {"top_keys": [k for k, v in pairs if v == top_value], "top_value": top_value}
        if check == "breakdown":
            out["pairs"] = pairs
        else:
            out["dimension_size"] = len(pairs)
        return out
    if check in ("set", "honest_or_subset"):
        return {"task_codes": [r[0] for r in rows], "count": len(rows)}
    if check == "scoped":
        return {"task_count": _num(rows[0][0])}
    return None


def _ask(api: str, question: str, session_id: str) -> dict[str, Any]:
    body = json.dumps({"question": question, "session_id": session_id}).encode()
    request = urllib.request.Request(
        f"{api}/api/query",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-App-User": "pmo-eval@local",
            "X-App-Role": "admin",
            "X-App-Org-Id": "default",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as resp:
            payload = json.load(resp)
            payload["_http"] = resp.status
            return payload
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(text).get("detail")
        except Exception:
            detail = text
        return {"_http": exc.code, "_detail": detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)}


# The AI content digest is labelled to the user as quoting the report and is
# citation-gated to rows that exist. PTSC's own task text says "doanh thu",
# "công nợ", "biên lợi nhuận" — quoting the customer's words back is not a
# template leak. The vocabulary gate targets text ORCA itself writes, so the
# block under this marker is excluded from it (and only from it: its numbers and
# citations are still graded by _grade_answer).
_AI_CONTENT_MARKER = "Tóm tắt bởi AI"


def _visible_text(resp: dict[str, Any], *, include_ai_quotes: bool = True) -> str:
    parts: list[str] = [str(resp.get("_detail") or "")]
    insight = resp.get("insight") or {}
    if isinstance(insight, dict):
        parts.append(str(insight.get("summary") or ""))
        for key in ("trends", "anomalies", "causes"):
            values = [str(x) for x in insight.get(key) or []]
            if key == "trends" and not include_ai_quotes:
                marker_at = next(
                    (i for i, value in enumerate(values) if _AI_CONTENT_MARKER in value), None
                )
                if marker_at is not None:
                    values = values[:marker_at]
            parts.extend(values)
        parts.extend(str((a or {}).get("title") or "") for a in insight.get("actions") or [])
    for chart in resp.get("charts") or []:
        if isinstance(chart, dict):
            parts.append(str(chart.get("title") or ""))
            parts.append(str(chart.get("description") or ""))
    return "\n".join(p for p in parts if p)


def _is_capability_gap(resp: dict[str, Any]) -> bool:
    return resp.get("query_mode") == "capability_gap" or (resp.get("_http") == 409)


def _first_row_numbers(rows: list[dict[str, Any]]) -> list[Any]:
    return [v for v in rows[0].values() if _is_number(v)] if rows else []


def _row_pair(row: dict[str, Any], columns: list[str]) -> tuple[str | None, list[Any]]:
    label = next((row.get(c) for c in columns if isinstance(row.get(c), str)), None)
    return label, [row.get(c) for c in columns if _is_number(row.get(c))]


def _grade(item: dict[str, Any], expected: dict[str, Any] | None, resp: dict[str, Any]) -> tuple[bool, str]:
    """Answer check first, then the vocabulary check — both reasons are reported so a
    narrative artefact never hides whether the numbers underneath are right."""
    ok, reason = _grade_answer(item, expected, resp)
    allow = {a.lower() for a in item.get("allow_text") or []}
    authored = _visible_text(resp, include_ai_quotes=False).lower()
    leaked = [w for w in HEAVY_VOCAB if w not in allow and w in authored]
    if leaked:
        return False, f"{'answer ok' if ok else reason} | off-template text: {leaked}"
    return ok, reason


def _grade_answer(item: dict[str, Any], expected: dict[str, Any] | None, resp: dict[str, Any]) -> tuple[bool, str]:
    rows: list[dict[str, Any]] = list(resp.get("rows") or [])
    columns: list[str] = list(resp.get("columns") or (list(rows[0].keys()) if rows else []))
    text = _visible_text(resp)
    haystack = (text + "\n" + json.dumps(rows, ensure_ascii=False)).lower()
    ratio = bool(item.get("ratio"))
    check = item["check"]

    if resp.get("_http") not in (200, 409):
        return False, f"HTTP {resp.get('_http')}: {str(resp.get('_detail'))[:120]}"

    for group in item.get("must_show_columns") or []:
        if not any(c in columns for c in group):
            return False, f"missing column (any of {group}); got {columns}"
    for needle in item.get("must_contain_text") or []:
        if needle.lower() not in haystack:
            return False, f"answer never states '{needle}'"

    if check == "abstain":
        if _is_capability_gap(resp) and not rows:
            return True, "honest abstain"
        return False, f"answered instead of abstaining: rows={len(rows)} summary={text[:120]!r}"

    if _is_capability_gap(resp):
        if check == "honest_or_subset" or item.get("accept_capability_gap"):
            return True, "honest capability-gap (accepted for this item)"
        return False, f"unexpected clarify/abstain: {text[:140]!r}"

    assert expected is not None
    if check == "scalar":
        want = expected["value"]
        if not rows:
            ok = want == 0 and ("0" in text or "không có" in text.lower())
            return ok, "0 rows + stated zero" if ok else "no rows"
        if len(rows) > 1:
            # A breakdown whose first row happens to equal the scalar is still the
            # wrong answer (e.g. the named group's filter was dropped and it merely
            # tops the ranking).
            return False, f"expected one value, got a {len(rows)}-row breakdown"
        nums = _first_row_numbers(rows)
        if any(_close(n, float(want), ratio=ratio) for n in nums):
            return True, f"= {want}"
        return False, f"expected {want}, first row numbers {nums[:4]}"

    if check == "top":
        if not rows:
            return False, "no rows"
        label, nums = _row_pair(rows[0], columns)
        if label not in expected["top_keys"]:
            return False, f"top = {label!r}, expected one of {expected['top_keys']}"
        if not any(_close(n, float(expected["top_value"]), ratio=ratio) for n in nums):
            return False, f"top value {nums[:3]} != {expected['top_value']}"
        return True, f"top {label} = {expected['top_value']}"

    if check == "breakdown":
        want = {k: v for k, v in expected["pairs"]}
        got: dict[str, list[Any]] = {}
        for row in rows:
            label, nums = _row_pair(row, columns)
            if label is not None:
                got[label] = nums
        keys = item.get("required_keys") or (list(want) if item.get("full") else [])
        missing = [k for k in keys if k not in got]
        if missing:
            return False, f"missing groups {missing[:4]} (got {len(got)} rows, expected {len(want)})"
        wrong = [k for k, nums in got.items() if k in want and not any(_close(n, float(want[k]), ratio=ratio) for n in nums)]
        if wrong:
            sample = wrong[0]
            return False, f"{len(wrong)} wrong values, e.g. {sample}: got {got[sample][:3]} want {want[sample]}"
        extra = [k for k in got if k not in want]
        if extra:
            return False, f"unexpected groups {extra[:3]}"
        order = item.get("order")
        if order and len(rows) >= 2:
            first = _row_pair(rows[0], columns)[0]
            best = max(want.values()) if order == "desc" else min(want.values())
            if first is None or want.get(first) != best:
                return False, f"not sorted {order}: first row {first}"
        return True, f"{len(got)} groups match"

    if check in ("set", "honest_or_subset"):
        want_codes = set(expected["task_codes"])
        if "task_code" not in columns and rows:
            return False, f"no task_code column to identify tasks; got {columns}"
        got_codes = {str(r.get("task_code")) for r in rows if r.get("task_code") is not None}
        if not want_codes:
            return (not rows), "0 rows (correct)" if not rows else f"expected none, got {len(got_codes)} tasks"
        if got_codes == want_codes:
            return True, f"{len(want_codes)} tasks exact"
        outside = got_codes - want_codes
        if outside:
            return False, f"{len(outside)} tasks outside the filter, e.g. {sorted(outside)[:3]}"
        if check == "honest_or_subset" and got_codes:
            return True, f"subset {len(got_codes)}/{len(want_codes)}"
        if item.get("truncation_ok_if_disclosed") and ("đang hiển thị" in text.lower() or str(len(want_codes)) in text):
            return True, f"truncated {len(got_codes)}/{len(want_codes)} + disclosed"
        return False, f"only {len(got_codes)}/{len(want_codes)} tasks, truncation not disclosed"

    if check == "scoped":
        for col, value in (item.get("rows_all_match") or {}).items():
            if col in columns:
                off = [r.get(col) for r in rows if r.get(col) != value]
                if off:
                    return False, f"{len(off)} rows outside {col}={value!r}, e.g. {off[0]!r}"
            elif value.lower() not in haystack:
                return False, f"answer not scoped to {value!r}"
        return True, "scoped"

    return False, f"unknown check {check}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default=os.environ.get("ORCA_API", DEFAULT_API))
    parser.add_argument("--priority", choices=("P0", "P1"), default=None)
    parser.add_argument("--only", default="", help="comma-separated item ids")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any P0 item fails")
    parser.add_argument("--strict-all", action="store_true", help="exit 1 if any selected item fails")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", default="", help="write per-item results to this path")
    args = parser.parse_args()

    items = [json.loads(line) for line in GOLDEN_SET.read_text(encoding="utf-8").splitlines() if line.strip()]
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    if only:
        items = [i for i in items if i["id"] in only or (i.get("session") and any(o.startswith(i["id"][:-1]) for o in only))]
    if args.priority:
        items = [i for i in items if i["priority"] == args.priority]

    run_id = uuid.uuid4().hex[:8]
    sessions: dict[str, str] = {}
    results: list[dict[str, Any]] = []
    with psycopg.connect(_resolve_dsn()) as conn:
        conn.execute("SET search_path TO public")
        for item in items:
            expected = _compute_expected(conn, item)
            drift = item.get("expected") is not None and expected is not None and expected != item["expected"]
            session_key = item.get("session")
            session_id = sessions.setdefault(session_key, f"pmo-eval-{run_id}-{session_key}") if session_key \
                else f"pmo-eval-{run_id}-{item['id']}"
            resp = _ask(args.api, item["q"], session_id)
            ok, reason = _grade(item, expected, resp)
            results.append({"id": item["id"], "priority": item["priority"], "category": item["category"],
                            "ok": ok, "reason": reason, "drift": drift, "sql": resp.get("sql", "")})
            mark = "PASS" if ok else "FAIL"
            print(f"{mark}  {item['priority']}  {item['id']:<8} {item['q'][:70]:<70}  {reason}"
                  + ("  [DRIFT: snapshot changed]" if drift else ""))
            if args.verbose and not ok:
                print(f"        sql: {str(resp.get('sql') or '')[:300]}")

    print()
    for prio in ("P0", "P1"):
        subset = [r for r in results if r["priority"] == prio]
        if subset:
            passed = sum(r["ok"] for r in subset)
            print(f"{prio}: {passed}/{len(subset)} pass")
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    p0_fail = [r for r in results if r["priority"] == "P0" and not r["ok"]]
    if args.strict_all and any(not r["ok"] for r in results):
        return 1
    return 1 if (args.strict and p0_fail) else 0


if __name__ == "__main__":
    sys.exit(main())
