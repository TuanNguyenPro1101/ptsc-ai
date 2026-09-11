from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import settings
from document_store import ingest_document
from observability import utcnow_iso
from org_store import reset_org_dataset_state, update_org_profile
from request_context import get_current_org_id, get_current_user_id, get_current_user_role

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
_DISPLAY_NAMES = {
    "heavy_industry": "Heavy Industry & EPC",
    "commerce_logistics": "Commerce & Logistics",
    "real_estate_services": "Real Estate & Services",
    "mechanical_manufacturing": "Mechanical Manufacturing",
    "pmo_task_tracking": "PMO Task Tracking",
}
_DEFAULT_ORDER = [
    "heavy_industry",
    "commerce_logistics",
    "real_estate_services",
    "mechanical_manufacturing",
    "pmo_task_tracking",
]


def _safe_read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ImportError:
        return {}
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except Exception:
        return {}
    return data or {}


def _load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return {}
    return data or {}


def _template_dir(slug: str) -> Path:
    return _TEMPLATES_DIR / str(slug or "").strip()


def available_template_slugs() -> list[str]:
    discovered = [item.name for item in _TEMPLATES_DIR.iterdir() if item.is_dir()] if _TEMPLATES_DIR.exists() else []
    ordered = [slug for slug in _DEFAULT_ORDER if slug in discovered]
    ordered.extend(sorted(slug for slug in discovered if slug not in ordered))
    return ordered


def template_exists(slug: str) -> bool:
    return _template_dir(slug).is_dir()


def _metric_items(slug: str) -> list[dict[str, Any]]:
    metrics = _load_yaml(_template_dir(slug) / "metrics.yml").get("metrics", [])
    items: list[dict[str, Any]] = []
    for metric in metrics or []:
        name = str(metric.get("name") or "").strip()
        if not name:
            continue
        items.append(
            {
                "name": name,
                "label": str(metric.get("label") or name).strip(),
                "description": str(metric.get("description") or "").strip(),
            }
        )
    return items


def _starter_questions(slug: str) -> list[str]:
    payload = _load_json(_template_dir(slug) / "starter_questions.json")
    questions = payload.get("questions") or []
    return [str(item.get("text") or "").strip() for item in questions if str(item.get("text") or "").strip()]


def _landing_content(slug: str) -> dict[str, str]:
    landing_dir = _template_dir(slug) / "landing"
    output: dict[str, str] = {}
    for name in ("hero", "faq", "case_study"):
        text = _safe_read_text(landing_dir / f"{name}.md")
        if text:
            output[name] = text
    return output


def _sample_corpus_files(slug: str) -> list[str]:
    corpus_dir = _template_dir(slug) / "sample_corpus"
    if not corpus_dir.exists():
        return []
    return sorted(item.name for item in corpus_dir.iterdir() if item.is_file() and item.name.lower() != "readme.md")


def template_catalog() -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for slug in available_template_slugs():
        template_dir = _template_dir(slug)
        metrics = _metric_items(slug)
        starter_questions = _starter_questions(slug)
        sample_corpus_files = _sample_corpus_files(slug)
        landing = _landing_content(slug)
        catalog.append(
            {
                "slug": slug,
                "name": _DISPLAY_NAMES.get(slug, slug.replace("_", " ").title()),
                "description": str(_load_yaml(template_dir / "metrics.yml").get("description") or "").strip(),
                "status": "ready" if metrics and starter_questions and sample_corpus_files else "partial",
                "metric_count": len(metrics),
                "starter_question_count": len(starter_questions),
                "sample_doc_count": len(sample_corpus_files),
                "metrics": metrics,
                "starter_questions": starter_questions,
                "sample_corpus_files": sample_corpus_files,
                "landing": landing,
                "assets": {
                    "schema_sql": (template_dir / "schema.sql").exists(),
                    "data_contract": (template_dir / "data_contract.py").exists(),
                    "excel_template": "excel_template.xlsx" if (template_dir / "excel_template.xlsx").exists() else None,
                },
            }
        )
    return catalog


def get_template_detail(slug: str) -> dict[str, Any]:
    resolved_slug = str(slug or "").strip()
    for item in template_catalog():
        if item["slug"] == resolved_slug:
            return item
    raise ValueError(f"Unknown template slug: {resolved_slug}")


def ingest_sample_corpus(
    org_id: str,
    template_slug: str,
    *,
    limit: int | None = None,
    filenames: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Ingest a template's sample_corpus documents into the tenant RAG scope.

    No-op when ENABLE_RAG is disabled. `limit` caps how many docs are ingested
    (trial workspaces get 2; paid bootstrap passes None for all). `filenames`,
    when given, ingests exactly those files in order (used so trial seeds the
    docs that back the showcase RAG/fusion starter questions). README files are
    skipped. Returns {"ingested": int, "skipped": [str], "reason": str}.
    """
    if not settings.ENABLE_RAG:
        return {"ingested": 0, "skipped": [], "reason": "rag_disabled"}
    if not template_exists(template_slug):
        return {"ingested": 0, "skipped": [], "reason": "unknown_template"}
    corpus_dir = _template_dir(template_slug) / "sample_corpus"
    if filenames:
        candidate_paths = [corpus_dir / name for name in filenames]
    else:
        candidate_paths = sorted(corpus_dir.glob("*"))
    ingested = 0
    skipped: list[str] = []
    for path in candidate_paths:
        if not path.is_file() or path.name.lower() == "readme.md":
            continue
        if limit is not None and ingested >= limit:
            break
        try:
            ingest_document(
                path,
                tenant_id=org_id,
                metadata={"template_slug": template_slug, "bootstrap": "sample_corpus"},
            )
            ingested += 1
        except Exception as exc:
            skipped.append(f"{path.name}: {exc}")
    return {"ingested": ingested, "skipped": skipped, "reason": "ok"}


def apply_template_to_org(
    *,
    org_id: str,
    template_slug: str,
    bootstrap_sample_corpus: bool = False,
    mode: str = "keep",
) -> dict[str, Any]:
    from org_store import get_org as _get_org, update_org_setup_state

    if not template_exists(template_slug):
        raise ValueError(f"Unknown template slug: {template_slug}")
    mode = "fresh" if str(mode or "keep").strip() == "fresh" else "keep"
    existing_org = _get_org(org_id)
    old_template = str((existing_org or {}).get("industry") or "unknown")

    if mode == "fresh":
        if str(settings.DATA_CONNECTOR or "").strip().lower() == "postgres":
            from tenant_provisioner import reset_tenant_schema

            reset_tenant_schema(org_id, industry=template_slug)
        else:
            reset_org_dataset_state(org_id=org_id)

    org = update_org_profile(org_id=org_id, industry=template_slug)
    if not org:
        raise ValueError(f"Organization not found: {org_id}")
    update_org_setup_state(org_id=org_id, setup_step="upload", setup_template=template_slug)

    try:
        from cache import bump_org_cache_version
        bump_org_cache_version(org_id)
    except Exception:
        pass

    ingested_documents = 0
    notes = [
        "Starter questions and KPI metadata are available immediately for frontend onboarding.",
    ]

    if mode == "fresh":
        notes.append(
            f"Mode=fresh: tenant dataset/schema reset. Old template: {old_template} → new: {template_slug}."
        )
        notes.append(
            "User data (org members, billing, feedback) is preserved. Uploaded data and cached queries are reset."
        )
    else:
        notes.append(
            f"Mode=keep: metrics and sample corpus swapped (old: {old_template} → new: {template_slug}). "
            "Previously uploaded data is retained — queries may fail if schema differs from new template."
        )
    org_plan = str((existing_org or {}).get("plan") or "").strip().lower()
    if bootstrap_sample_corpus:
        if not settings.ENABLE_RAG:
            notes.append("Sample corpus bootstrap skipped because ENABLE_RAG is disabled.")
        elif org_plan and org_plan != "trial":
            # Per product decision: paid/activated workspaces never auto-seed the
            # generic sample corpus — they upload their own documents instead.
            notes.append("Sample corpus bootstrap skipped: paid workspaces upload their own documents.")
        else:
            result = ingest_sample_corpus(org_id, template_slug)
            ingested_documents = int(result.get("ingested") or 0)
            for skip in result.get("skipped") or []:
                notes.append(f"Skipped sample document {skip}")
            notes.append(f"Bootstrapped {ingested_documents} sample RAG documents into tenant scope.")
    else:
        notes.append("Sample corpus ingestion is available later via bootstrap_sample_corpus=true.")

    try:
        _append_template_change_audit(
            org_id=org_id,
            old_template=old_template,
            new_template=template_slug,
            mode=mode,
        )
    except Exception:
        pass

    return {
        "org": org,
        "template": get_template_detail(template_slug),
        "bootstrap_applied": bool(bootstrap_sample_corpus and ingested_documents > 0),
        "ingested_documents": ingested_documents,
        "notes": notes,
    }


def _append_template_change_audit(*, org_id: str, old_template: str, new_template: str, mode: str) -> None:
    from operational_store import OperationalStore

    store = OperationalStore(settings.DB_PATH)
    store.ensure_tables()
    store.append_audit_log(
        {
            "tenant_id": org_id or get_current_org_id(),
            "query_id": f"template_switch:{org_id}:{utcnow_iso()}",
            "user_id": get_current_user_id(),
            "user_role": get_current_user_role(),
            "session_id": "template_switch",
            "question": f"template_switch old={old_template} new={new_template} mode={mode}",
            "sql": "",
            "tables_used": ["orgs"],
            "row_count": 1,
            "duration_ms": 0,
            "connector": "template_catalog",
            "status": "ok",
            "decision_mode": mode,
            "created_at": utcnow_iso(),
        }
    )
