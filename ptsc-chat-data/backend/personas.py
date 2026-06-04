from __future__ import annotations

import functools
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, Iterator

from cache import register_lru_clear_hook

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"

# Per-request persona id. Set by HTTP handlers when QueryRequest.persona_id is present.
_CURRENT_PERSONA_ID: ContextVar[str] = ContextVar("current_persona_id", default="")


def _safe_str(value: Any) -> str:
    return str(value or "").strip()


def _persona_definition_version(slug: str, yml_version: str, persona: dict[str, Any]) -> str:
    fingerprint = {
        "template": slug,
        "version": yml_version,
        "id": persona.get("id"),
        "label": persona.get("label"),
        "focus": persona.get("focus"),
        "narrative_style": persona.get("narrative_style"),
        "default_period": persona.get("default_period"),
        "default_metrics": persona.get("default_metrics"),
        "time_horizon": persona.get("time_horizon"),
        "decision_context": persona.get("decision_context"),
        "example_insight": persona.get("example_insight"),
    }
    digest = hashlib.sha256(
        json.dumps(fingerprint, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    return f"{slug}:{yml_version}:{digest}"


@functools.lru_cache(maxsize=8)
def load_personas(template_slug: str) -> list[dict[str, Any]]:
    """Load persona list for a template from templates/<slug>/personas.yml.

    Returns [] when YAML missing, parse fails, or pyyaml is absent. Each entry is a
    plain dict with stable keys so callers don't need to import yaml.
    """
    slug = _safe_str(template_slug)
    if not slug:
        return []
    try:
        import yaml  # type: ignore
    except ImportError:
        return []
    yml_path = _TEMPLATES_DIR / slug / "personas.yml"
    if not yml_path.exists():
        return []
    try:
        with yml_path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except Exception:
        return []
    yml_version = _safe_str((data or {}).get("version")) or "1.0"
    out: list[dict[str, Any]] = []
    for entry in (data or {}).get("personas", []) or []:
        pid = _safe_str(entry.get("id"))
        if not pid:
            continue
        persona = {
            "id": pid,
            "label": _safe_str(entry.get("label")) or pid,
            "focus": [_safe_str(f) for f in (entry.get("focus") or []) if _safe_str(f)],
            "narrative_style": _safe_str(entry.get("narrative_style")),
            "default_period": _safe_str(entry.get("default_period")) or None,
            "default_metrics": [
                _safe_str(m) for m in (entry.get("default_metrics") or []) if _safe_str(m)
            ],
            "time_horizon": _safe_str(entry.get("time_horizon")) or None,
            "decision_context": _safe_str(entry.get("decision_context")) or None,
            "example_insight": _safe_str(entry.get("example_insight")) or None,
        }
        persona["definition_version"] = _persona_definition_version(slug, yml_version, persona)
        out.append(persona)
    return out


def get_persona(template_slug: str, persona_id: str) -> dict[str, Any] | None:
    pid = _safe_str(persona_id)
    if not pid:
        return None
    for persona in load_personas(template_slug):
        if persona["id"] == pid:
            return persona
    return None


def default_persona_id(template_slug: str) -> str:
    """First persona id for a template, or empty string when none defined."""
    personas = load_personas(template_slug)
    return personas[0]["id"] if personas else ""


register_lru_clear_hook(load_personas.cache_clear)


def get_current_persona_id() -> str:
    return _CURRENT_PERSONA_ID.get()


def set_current_persona_id(persona_id: str) -> Token[str]:
    return _CURRENT_PERSONA_ID.set(_safe_str(persona_id))


def reset_current_persona_id(token: Token[str]) -> None:
    _CURRENT_PERSONA_ID.reset(token)


@contextmanager
def persona_scope(persona_id: str) -> Iterator[str]:
    token = set_current_persona_id(persona_id)
    try:
        yield get_current_persona_id()
    finally:
        reset_current_persona_id(token)


def get_current_persona_hint(template_slug: str) -> dict[str, Any] | None:
    """Resolve the active persona for the current request, given a template slug.

    Returns a compact dict with id/label/narrative_style/focus suitable for
    embedding in an LLM prompt, or None when no persona is selected / found.
    """
    pid = get_current_persona_id()
    if not pid:
        return None
    persona = get_persona(template_slug, pid)
    if not persona:
        return None
    return {
        "id": persona["id"],
        "label": persona["label"],
        "narrative_style": persona["narrative_style"],
        "focus": persona["focus"],
        "time_horizon": persona.get("time_horizon"),
        "decision_context": persona.get("decision_context"),
        "example_insight": persona.get("example_insight"),
        "definition_version": persona["definition_version"],
    }
