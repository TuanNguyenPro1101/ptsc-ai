"""User-level endpoints: marketing opt-in / unsubscribe."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException, Query

from config import settings
from notifications import verify_unsubscribe_token
from observability import utcnow_iso
from operational_store import OperationalStore

router = APIRouter()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


@router.post("/api/users/me/unsubscribe")
@router.get("/api/users/me/unsubscribe")
async def unsubscribe(token: str = Query(..., description="HMAC-signed unsubscribe token from email")):
    """Set marketing_opt_in=false for the user identified by the signed token.

    No bearer auth required — the signed token in the URL is the credential.
    Complies with CAN-SPAM one-click unsubscribe (RFC 8058).
    """
    result = verify_unsubscribe_token(token)
    if result is None:
        raise HTTPException(status_code=400, detail="Invalid or expired unsubscribe token.")
    user_id, org_id = result

    conn = _connect()
    try:
        conn.execute(
            "UPDATE org_members SET marketing_opt_in = 0 WHERE user_id = ? AND org_id = ?",
            (user_id, org_id),
        )
        conn.commit()
        rows_updated = conn.total_changes
    finally:
        conn.close()

    if rows_updated == 0:
        raise HTTPException(status_code=404, detail="User/org not found.")

    # Audit-log the unsubscribe action
    try:
        store = OperationalStore(str(settings.DB_PATH))
        store.append_audit_log({
            "tenant_id": org_id,
            "user_id": user_id,
            "action": "email.unsubscribe",
            "source": "unsubscribe_link",
            "created_at": utcnow_iso(),
        })
    except Exception:
        pass

    return {"unsubscribed": True, "user_id": user_id, "org_id": org_id}
