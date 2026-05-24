"""Skill catalog loader — discovers and validates skill metadata.

Skills are directories under `skills/` with a `manifest.yml`. The loader:
1. Discovers all valid skill directories
2. Validates manifest schema
3. Resolves template→skill links
4. Provides access to skill assets (semantic, hints, prompts, governance)

The current ORCA pipeline does not consume these assets at runtime yet. Callers
must treat them as catalog metadata until a dedicated adapter validates schema,
intent mapping, and governance semantics end to end.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SKILLS_DIR = Path(__file__).resolve().parent


@dataclass
class SkillManifest:
    """Parsed skill manifest."""
    slug: str
    display_name: str
    description: str
    version: str
    templates: list[str]  # which templates this skill auto-activates for
    category: str  # e.g. "financial", "operations", "quality"
    tags: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)


@dataclass
class LoadedSkill:
    """A fully loaded skill with all assets."""
    manifest: SkillManifest
    semantic: dict[str, Any]  # parsed semantic.yml
    planner_hints: dict[str, Any]  # parsed planner_hints.yml
    insight_prompt: str  # content of prompts/insight.md
    governance_rules: dict[str, Any]  # parsed governance/rules.yml
    eval_golden: list[dict[str, Any]]  # parsed eval/golden.json
    path: Path


def _load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML file, falling back to empty dict."""
    if not path.exists():
        return {}
    try:
        import yaml
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except ImportError:
        # Fallback: parse simple YAML manually for key: value pairs
        return _parse_simple_yaml(path)
    except Exception as exc:
        logger.warning("Failed to load %s: %s", path, exc)
        return {}


def _parse_simple_yaml(path: Path) -> dict[str, Any]:
    """Minimal YAML parser for simple key-value manifests."""
    import json
    text = path.read_text(encoding="utf-8")
    # Try JSON first (some files might be JSON-compatible)
    try:
        return json.loads(text)
    except Exception:
        pass
    # Simple line-by-line key: value parsing
    result: dict[str, Any] = {}
    for line in text.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if value.startswith("[") and value.endswith("]"):
                value = [v.strip().strip('"').strip("'") for v in value[1:-1].split(",")]
            result[key] = value
    return result


def _load_json(path: Path) -> list[dict[str, Any]]:
    """Load a JSON file, falling back to empty list."""
    if not path.exists():
        return []
    try:
        import json
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to load %s: %s", path, exc)
        return []


def discover_skills() -> list[LoadedSkill]:
    """Discover and load all valid skills from the skills directory."""
    skills: list[LoadedSkill] = []
    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        if not skill_dir.is_dir():
            continue
        manifest_path = skill_dir / "manifest.yml"
        if not manifest_path.exists():
            continue
        skill = _load_skill(skill_dir)
        if skill:
            skills.append(skill)
    return skills


def _load_skill(skill_dir: Path) -> LoadedSkill | None:
    """Load a single skill from its directory."""
    try:
        raw_manifest = _load_yaml(skill_dir / "manifest.yml")
        if not raw_manifest.get("slug"):
            raw_manifest["slug"] = skill_dir.name

        manifest = SkillManifest(
            slug=str(raw_manifest.get("slug", skill_dir.name)),
            display_name=str(raw_manifest.get("display_name", "")),
            description=str(raw_manifest.get("description", "")),
            version=str(raw_manifest.get("version", "0.1.0")),
            templates=list(raw_manifest.get("templates", [])),
            category=str(raw_manifest.get("category", "general")),
            tags=list(raw_manifest.get("tags", [])),
            depends_on=list(raw_manifest.get("depends_on", [])),
        )

        semantic = _load_yaml(skill_dir / "semantic.yml")
        planner_hints = _load_yaml(skill_dir / "planner_hints.yml")

        insight_prompt = ""
        insight_path = skill_dir / "prompts" / "insight.md"
        if insight_path.exists():
            insight_prompt = insight_path.read_text(encoding="utf-8")

        governance_rules = _load_yaml(skill_dir / "governance" / "rules.yml")
        eval_golden = _load_json(skill_dir / "eval" / "golden.json")

        return LoadedSkill(
            manifest=manifest,
            semantic=semantic,
            planner_hints=planner_hints,
            insight_prompt=insight_prompt,
            governance_rules=governance_rules,
            eval_golden=eval_golden,
            path=skill_dir,
        )
    except Exception as exc:
        logger.warning("Failed to load skill from %s: %s", skill_dir, exc)
        return None


def skills_for_template(template_slug: str) -> list[LoadedSkill]:
    """Return all skills linked to a given template."""
    all_skills = discover_skills()
    return [s for s in all_skills if template_slug in s.manifest.templates]


def get_skill(slug: str) -> LoadedSkill | None:
    """Get a specific skill by slug."""
    skill_dir = SKILLS_DIR / slug
    if skill_dir.is_dir() and (skill_dir / "manifest.yml").exists():
        return _load_skill(skill_dir)
    return None


def get_skill_kpis(template_slug: str, *, include_planned: bool = False) -> dict[str, Any]:
    """Aggregate KPI definitions from catalog skills for a template.

    Returns a dict of {kpi_name: kpi_definition} merged from all skills.
    Planned KPIs are excluded by default so future runtime adapters do not
    accidentally route to metrics that are not backed by the current schema.
    """
    kpis: dict[str, Any] = {}
    for skill in skills_for_template(template_slug):
        skill_kpis = skill.semantic.get("kpis", {})
        if isinstance(skill_kpis, dict):
            for name, definition in skill_kpis.items():
                if not include_planned and isinstance(definition, dict) and definition.get("status") == "planned":
                    continue
                kpis[name] = definition
        elif isinstance(skill_kpis, list):
            for item in skill_kpis:
                if isinstance(item, dict) and "name" in item:
                    if not include_planned and item.get("status") == "planned":
                        continue
                    kpis[item["name"]] = item
    return kpis


def get_skill_planner_hints(template_slug: str) -> list[dict[str, Any]]:
    """Aggregate planner hints from catalog skills for a template."""
    hints: list[dict[str, Any]] = []
    for skill in skills_for_template(template_slug):
        skill_hints = skill.planner_hints.get("hints", [])
        if isinstance(skill_hints, list):
            hints.extend(skill_hints)
    return hints


def get_skill_insight_prompts(template_slug: str) -> str:
    """Concatenate insight prompt fragments from catalog skills."""
    parts: list[str] = []
    for skill in skills_for_template(template_slug):
        if skill.insight_prompt:
            parts.append(f"# Skill: {skill.manifest.display_name}\n{skill.insight_prompt}")
    return "\n\n".join(parts)
