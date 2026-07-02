"""User-level endpoints: marketing opt-in / unsubscribe."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query

import org_store
from config import settings
from notifications import verify_unsubscribe_token
from observability import utcnow_iso
from operational_store import OperationalStore

router = APIRouter()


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

    # Durable across connectors — writes to public.org_members on Postgres via
    # org_store. Was a SQLite-only write that never persisted on prod, where the
    # Postgres org_members had no marketing_opt_in column at all (unsubscribe
    # 404'd for every real user). See docs/audit/durability-class-sweep-2026-07-02.md.
    rows_updated = await asyncio.to_thread(
        org_store.set_marketing_opt_in, org_id, user_id, False
    )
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
