#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "ptsc_demo.db"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect or adjust public demo quota usage.")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH), help="SQLite DB path used by the demo backend.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List recent IP usage.")
    list_parser.add_argument("--limit", type=int, default=20)

    status_parser = subparsers.add_parser("status", help="Show quota usage for one IP.")
    status_parser.add_argument("--ip", required=True)
    status_parser.add_argument("--default-limit", type=int, default=15)

    set_parser = subparsers.add_parser("set", help="Set or raise the max request limit for one IP.")
    set_parser.add_argument("--ip", required=True)
    set_parser.add_argument("--limit", type=int, required=True)

    reset_parser = subparsers.add_parser("reset", help="Reset quota usage and override for one IP.")
    reset_parser.add_argument("--ip", required=True)
    return parser


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(Path(db_path).resolve()))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS demo_ip_usage (
            client_ip TEXT PRIMARY KEY,
            request_count INTEGER NOT NULL DEFAULT 0,
            max_requests_override INTEGER,
            first_seen_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_demo_ip_usage_updated_at ON demo_ip_usage(updated_at)")
    conn.commit()


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    conn = connect(args.db_path)
    try:
        ensure_tables(conn)

        if args.command == "list":
            rows = conn.execute(
                """
                SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                FROM demo_ip_usage
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (max(int(args.limit), 1),),
            ).fetchall()
            if not rows:
                print("No public demo IP usage recorded yet.")
                return 0
            for row in rows:
                limit = row["max_requests_override"] if row["max_requests_override"] is not None else "default"
                print(
                    f"{row['client_ip']} used={row['request_count']} "
                    f"limit={limit} updated_at={row['updated_at']}"
                )
            return 0

        if args.command == "status":
            row = conn.execute(
                """
                SELECT client_ip, request_count, max_requests_override, first_seen_at, updated_at
                FROM demo_ip_usage
                WHERE client_ip = ?
                """,
                (args.ip,),
            ).fetchone()
            used = int(row["request_count"] or 0) if row else 0
            limit = int(row["max_requests_override"]) if row and row["max_requests_override"] is not None else max(int(args.default_limit), 1)
            remaining = max(limit - used, 0)
            updated_at = row["updated_at"] if row else None
            print(f"{args.ip} used={used} limit={limit} remaining={remaining} updated_at={updated_at}")
            return 0

        if args.command == "set":
            conn.execute(
                """
                INSERT INTO demo_ip_usage (client_ip, request_count, max_requests_override, first_seen_at, updated_at)
                VALUES (?, 0, ?, datetime('now'), datetime('now'))
                ON CONFLICT(client_ip)
                DO UPDATE SET max_requests_override = excluded.max_requests_override, updated_at = excluded.updated_at
                """,
                (args.ip, max(int(args.limit), 1)),
            )
            conn.commit()
            print(f"{args.ip} override set to {max(int(args.limit), 1)}")
            return 0

        if args.command == "reset":
            conn.execute("DELETE FROM demo_ip_usage WHERE client_ip = ?", (args.ip,))
            conn.commit()
            print(f"{args.ip} quota usage reset.")
            return 0

        parser.error("Unknown command")
        return 2
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
