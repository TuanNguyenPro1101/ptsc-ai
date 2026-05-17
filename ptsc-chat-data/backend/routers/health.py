"""Health check endpoint — accepts GET + HEAD for uptime monitors."""

from fastapi import APIRouter

router = APIRouter()


@router.api_route("/api/health", methods=["GET", "HEAD"])
async def health():
    return {"status": "ok"}
