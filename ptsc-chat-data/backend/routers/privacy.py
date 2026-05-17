"""Privacy endpoint: PII masking utility (standalone, no org context)."""

from fastapi import APIRouter

from privacy_ops import pii_mask_payload
from schemas import PrivacyMaskRequest, PrivacyMaskResponse

router = APIRouter()


@router.post("/api/privacy/mask", response_model=PrivacyMaskResponse)
async def privacy_mask(req: PrivacyMaskRequest):
    payload = pii_mask_payload(req.text, placeholder=req.placeholder)
    return PrivacyMaskResponse(**payload)
