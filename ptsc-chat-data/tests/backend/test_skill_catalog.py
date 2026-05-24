"""Regression tests for the skill catalog scaffold.

The catalog is not wired into the live query pipeline yet, so the most important
guardrail is honesty: active KPI metadata must point at the current template
schemas, while future-only KPIs must stay marked as planned.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from skills.loader import discover_skills, get_skill, get_skill_kpis


def _template_tables(template_slug: str) -> set[str]:
    schema_path = REPO_ROOT / "templates" / template_slug / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")
    return set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+(\w+)", schema_sql, flags=re.I))


def test_skill_catalog_discovers_four_domain_skills():
    skills = discover_skills()

    assert {skill.manifest.slug for skill in skills} == {
        "du-an-hop-dong",
        "ban-hang-ton-kho",
        "kinh-doanh-cho-thue",
        "san-xuat-chat-luong",
    }


def test_active_skill_kpis_reference_existing_template_tables():
    for skill in discover_skills():
        assert skill.manifest.templates, f"{skill.manifest.slug} must link to a template"
        template = skill.manifest.templates[0]
        tables = _template_tables(template)

        for kpi_name, kpi in skill.semantic.get("kpis", {}).items():
            if kpi.get("status") == "planned":
                assert "source_table" not in kpi, f"{skill.manifest.slug}.{kpi_name} should not pretend to be routable"
                continue

            assert kpi.get("source_table") in tables, (
                f"{skill.manifest.slug}.{kpi_name} points at unknown table "
                f"{kpi.get('source_table')} for template {template}"
            )


def test_planned_skill_kpis_are_excluded_from_runtime_accessor():
    catalog = yaml.safe_load(
        (REPO_ROOT / "skills" / "kinh-doanh-cho-thue" / "semantic.yml").read_text(encoding="utf-8")
    )
    planned = {
        name
        for name, definition in catalog["kpis"].items()
        if definition.get("status") == "planned"
    }

    active_kpis = get_skill_kpis("real_estate_services")
    all_kpis = get_skill_kpis("real_estate_services", include_planned=True)

    assert planned
    assert planned.isdisjoint(active_kpis)
    assert planned.issubset(all_kpis)


def test_specific_skill_lookup_loads_assets():
    skill = get_skill("du-an-hop-dong")

    assert skill is not None
    assert skill.manifest.templates == ["heavy_industry"]
    assert "revenue" in skill.semantic["kpis"]
    assert skill.planner_hints.get("hints")
    assert skill.insight_prompt.strip()
    assert skill.governance_rules
    assert skill.eval_golden
