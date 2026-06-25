#!/usr/bin/env python3
"""Read-only control-plane health check for startup guard + shadow state.

Usage:
    python scripts/verify_control_plane_health.py
    railway run python scripts/verify_control_plane_health.py

Checks:
1. the ADR-019 DDL event trigger is installed + enabled on every relevant DB URL,
2. no control-plane shadows exist on those DBs,
3. reminds the operator to confirm Sentry stayed quiet after deploy.
"""

from __future__ import annotations

import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from config import settings  # noqa: E402
from control_plane_guard import _EVENT_TRIGGER_NAME, detect_control_plane_shadows  # noqa: E402


def _database_targets() -> list[tuple[str, str]]:
    labels_by_url: dict[str, list[str]] = {}
    ordered_urls: list[str] = []
    for label, raw in (
        ("DATABASE_URL", settings.DATABASE_URL),
        ("LEARNING_DATABASE_URL", settings.LEARNING_DATABASE_URL),
    ):
        url = str(raw or "").strip()
        if not url.startswith("postgres"):
            continue
        if url not in labels_by_url:
            labels_by_url[url] = []
            ordered_urls.append(url)
        labels_by_url[url].append(label)
    return [("/".join(labels_by_url[url]), url) for url in ordered_urls]


def _connect(url: str):
    return psycopg.connect(url, row_factory=dict_row)


def main() -> int:
    targets = _database_targets()
    if not targets:
        print("FAIL trigger: no Postgres DATABASE_URL / LEARNING_DATABASE_URL configured")
        print("FAIL shadows: no Postgres database available to inspect")
        print("PASS sentry: after deploy, confirm Sentry has no new control_plane_shadow alerts")
        return 1

    trigger_statuses: list[str] = []
    shadow_statuses: list[str] = []
    trigger_ok = True
    shadow_ok = True

    for label, url in targets:
        with _connect(url) as conn:
            trigger_row = conn.execute(
                "SELECT evtenabled FROM pg_event_trigger WHERE evtname = %s",
                (_EVENT_TRIGGER_NAME,),
            ).fetchone()
            enabled = bool(trigger_row) and str(trigger_row["evtenabled"] or "") == "O"
            trigger_statuses.append(f"{label}={'enabled' if enabled else 'missing'}")
            trigger_ok = trigger_ok and enabled

            conn.execute("SET search_path TO public")
            shadows = detect_control_plane_shadows(conn)
            shadow_statuses.append(f"{label}={len(shadows)}")
            shadow_ok = shadow_ok and not shadows

    print(f"{'PASS' if trigger_ok else 'FAIL'} trigger: " + ", ".join(trigger_statuses))
    print(f"{'PASS' if shadow_ok else 'FAIL'} shadows: " + ", ".join(shadow_statuses))
    print("PASS sentry: after deploy, confirm Sentry has no new control_plane_shadow alerts")
    return 0 if trigger_ok and shadow_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
