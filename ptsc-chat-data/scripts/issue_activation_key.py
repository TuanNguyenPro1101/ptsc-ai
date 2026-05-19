"""CLI for issuing and managing ORCA activation keys.

Usage:
    python scripts/issue_activation_key.py --tier growth --email customer@company.com --issued-by brian
    python scripts/issue_activation_key.py --tier starter --issued-by brian --notes "Internal test key"
    python scripts/issue_activation_key.py --list
    python scripts/issue_activation_key.py --lookup ORCA-GROWTH-7K3M9P2A
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from activation import TIER_SEAT_LIMITS, generate_key
from observability import utcnow_iso


def _db_path() -> str:
    """Resolve DB path from settings (respects .env overrides)."""
    try:
        from config import settings
        return str(settings.DB_PATH)
    except Exception:
        return str(PROJECT_ROOT / "ptsc_demo.db")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_table() -> None:
    """Ensure activation_keys table exists (runs migration if needed)."""
    from sqlite_migrations import run_migrations
    run_migrations(_db_path())


def issue_key(
    *,
    tier: str,
    issued_by: str,
    email: str | None = None,
    notes: str | None = None,
) -> str:
    """Generate and persist a new activation key. Returns the key string."""
    if tier not in TIER_SEAT_LIMITS:
        raise ValueError(f"Unknown tier: {tier!r}. Valid: {list(TIER_SEAT_LIMITS)}")

    _ensure_table()

    # Idempotency: warn if email already has an active unredeemed key
    if email:
        conn = _connect()
        try:
            existing = conn.execute(
                """
                SELECT key FROM activation_keys
                WHERE issued_to_email = ? AND redeemed_at IS NULL
                """,
                (email.strip().lower(),),
            ).fetchone()
        finally:
            conn.close()
        if existing:
            print(
                f"WARNING: {email} already has an unredeemed key: {existing[0]}",
                file=sys.stderr,
            )
            print(f"Issuing a new key anyway (old key still valid until redeemed).", file=sys.stderr)

    key = generate_key(tier)  # type: ignore[arg-type]
    seat_limit = TIER_SEAT_LIMITS[tier]
    now = utcnow_iso()

    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO activation_keys
                (key, tier, seat_limit, issued_to_email, issued_by, issued_at, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                key,
                tier,
                seat_limit,
                email.strip().lower() if email else None,
                issued_by,
                now,
                notes,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return key


def list_keys() -> list[dict]:
    """Return all issued keys with their redemption status."""
    _ensure_table()
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT key, tier, seat_limit, issued_to_email, issued_by, issued_at,
                   redeemed_by_org_id, redeemed_at, notes
            FROM activation_keys
            ORDER BY issued_at DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def lookup_key_status(key: str) -> dict | None:
    """Return key metadata by key string."""
    _ensure_table()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM activation_keys WHERE key = ?",
            (key.strip().upper(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _format_status(row: dict) -> str:
    redeemed = "✓ REDEEMED" if row.get("redeemed_at") else "○ UNREDEEMED"
    issued_to = row.get("issued_to_email") or "(no email)"
    org = row.get("redeemed_by_org_id") or ""
    redeem_line = f"  redeemed_by={org} at={row['redeemed_at']}" if row.get("redeemed_at") else ""
    notes = f"  notes={row['notes']}" if row.get("notes") else ""
    return (
        f"{row['key']}  [{redeemed}]  tier={row['tier']}  seats={row['seat_limit']}\n"
        f"  issued_to={issued_to}  by={row['issued_by']}  at={row['issued_at']}"
        + (f"\n{redeem_line}" if redeem_line else "")
        + (f"\n{notes}" if notes else "")
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Issue and manage ORCA activation keys",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Issue a Growth key for a prospect
  python scripts/issue_activation_key.py \\
      --tier growth --email customer@luxta.com --issued-by brian \\
      --notes "Luxta pilot signed 2026-05-19"

  # Issue a Starter key (no email restriction)
  python scripts/issue_activation_key.py --tier starter --issued-by brian

  # List all keys with status
  python scripts/issue_activation_key.py --list

  # Look up a specific key
  python scripts/issue_activation_key.py --lookup ORCA-GROWTH-7K3M9P2A
""",
    )
    parser.add_argument("--tier", choices=["starter", "growth", "business"], help="Tier to issue")
    parser.add_argument("--email", default=None, help="Customer email (optional, restricts redemption)")
    parser.add_argument("--issued-by", dest="issued_by", default=None, help="Issuer name (e.g. brian)")
    parser.add_argument("--notes", default=None, help="Free-form notes (e.g. deal context)")
    parser.add_argument("--list", action="store_true", help="List all issued keys")
    parser.add_argument("--lookup", metavar="KEY", help="Look up status of a specific key")

    args = parser.parse_args()

    if args.lookup:
        row = lookup_key_status(args.lookup)
        if not row:
            print(f"Key not found: {args.lookup}", file=sys.stderr)
            return 1
        print(_format_status(row))
        return 0

    if args.list:
        rows = list_keys()
        if not rows:
            print("No keys issued yet.")
            return 0
        for row in rows:
            print(_format_status(row))
            print()
        print(f"Total: {len(rows)} key(s)")
        return 0

    # Issue mode
    if not args.tier:
        parser.error("--tier is required when issuing a key")
    if not args.issued_by:
        parser.error("--issued-by is required when issuing a key")

    key = issue_key(
        tier=args.tier,
        issued_by=args.issued_by,
        email=args.email,
        notes=args.notes,
    )
    print(key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
