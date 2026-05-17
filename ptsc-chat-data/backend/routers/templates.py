"""Template endpoints: catalog, personas, Excel import template download."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from schemas import PersonaItem, PersonaListResponse, TemplateCatalogResponse
from template_catalog import template_catalog

router = APIRouter()


@router.get("/api/templates/catalog", response_model=TemplateCatalogResponse)
async def templates_catalog():
    return TemplateCatalogResponse(templates=template_catalog())


@router.get("/api/templates/{template_slug}/personas", response_model=PersonaListResponse)
async def list_template_personas(template_slug: str):
    safe = str(template_slug or "").strip().lower()
    if not safe or "/" in safe or ".." in safe:
        raise HTTPException(status_code=400, detail="Invalid template slug")
    from personas import load_personas

    return PersonaListResponse(
        template=safe,
        personas=[PersonaItem(**p) for p in load_personas(safe)],
    )


@router.get("/api/templates/{industry}/excel")
async def download_template_excel(industry: str):
    """Stream the Excel import template for a given industry template slug. F3.4."""
    safe = str(industry or "").strip().lower()
    if not safe or "/" in safe or ".." in safe:
        raise HTTPException(status_code=400, detail="Invalid industry slug")
    xlsx_path = (
        Path(__file__).resolve().parent.parent.parent / "templates" / safe / "excel_template.xlsx"
    )
    if not xlsx_path.exists():
        raise HTTPException(status_code=404, detail=f"Excel template not found for '{safe}'")
    return FileResponse(
        path=str(xlsx_path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"orca_template_{safe}.xlsx",
    )
