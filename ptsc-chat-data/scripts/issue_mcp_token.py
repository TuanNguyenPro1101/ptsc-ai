#!/usr/bin/env python3
"""issue_mcp_token.py — Admin CLI to issue scoped MCP JWT tokens.

Usage:
  python scripts/issue_mcp_token.py \\
      --org-id acme-corp \\
      --agent-id finance-variance-agent \\
      --scopes orca.query orca.semantic.lookup \\
      --ttl-hours 720

Output:
  Bearer token (JWT) printed to stdout.
  Use as: Authorization: Bearer <token>

Requirements:
  - AUTH_JWT_SECRET set in .env or environment
  - PyJWT installed (pip install PyJWT)
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings


def issue_token(
    *,
    org_id: str,
    agent_id: str,
    scopes: list[str],
    ttl_hours: int = 720,
) -> str:
    try:
        import jwt as pyjwt
    except ImportError:
        print("ERROR: PyJWT is required. Run: pip install PyJWT", file=sys.stderr)
        sys.exit(1)

    secret = str(settings.AUTH_JWT_SECRET or "").strip()
    if not secret:
        print("ERROR: AUTH_JWT_SECRET is not set in .env", file=sys.stderr)
        sys.exit(1)

    now = int(time.time())
    payload = {
        "org_id": org_id,
        "agent_id": agent_id,
        "scopes": scopes,
        "iat": now,
        "exp": now + ttl_hours * 3600,
        "iss": "orca-mcp-gateway",
    }
    return pyjwt.encode(payload, secret, algorithm="HS256")


def main() -> None:
    parser = argparse.ArgumentParser(description="Issue a scoped MCP JWT for an external agent")
    parser.add_argument("--org-id", required=True, help="Org ID the agent is authorized for")
    parser.add_argument("--agent-id", required=True, help="Unique agent identifier")
    parser.add_argument("--scopes", nargs="+", required=True,
                        help="Capability names (e.g. orca.query orca.semantic.lookup)")
    parser.add_argument("--ttl-hours", type=int, default=720,
                        help="Token validity in hours (default: 720 = 30 days)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print token details without issuing")
    args = parser.parse_args()

    if args.dry_run:
        print(f"Would issue token for org={args.org_id} agent={args.agent_id}")
        print(f"Scopes: {args.scopes}")
        print(f"TTL: {args.ttl_hours}h ({args.ttl_hours // 24} days)")
        return

    token = issue_token(
        org_id=args.org_id,
        agent_id=args.agent_id,
        scopes=args.scopes,
        ttl_hours=args.ttl_hours,
    )
    print(token)


if __name__ == "__main__":
    main()
