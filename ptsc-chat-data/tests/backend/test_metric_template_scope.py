"""#3 — Template-scoped metric catalog tests.

Verifies that metric_prompt_catalog() is template-aware:
- heavy_industry keeps its own metrics (revenue/cost/profit → fact_project_finance)
- non-heavy templates (mechanical, commerce, real_estate) do NOT see heavy metrics
  in source_table or expression; they DO see their own template metrics
- effective_metric_names() reflects the template-scoped set
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _set_template(monkeypatch, industry: str) -> None:
    """Wire org_store and request_context so metric_registry resolves to industry."""
    import org_store
    import request_context as rc

    monkeypatch.setattr(
        org_store,
        "get_org",
        lambda oid: {"org_id": oid, "industry": industry, "plan": "active"},
    )
    rc.set_request_context(rc.RequestContext(org_id="test-org"))


def _catalog_source_tables(catalog: dict) -> set[str]:
    return {str(v.get("source_table") or "") for v in catalog.values() if v.get("source_table")}


def _catalog_expressions(catalog: dict) -> str:
    return " ".join(str(v.get("expression") or "") for v in catalog.values())


# ---------------------------------------------------------------------------
# AC.1 + AC.2 — heavy keeps metrics; non-heavy drops heavy metrics
# ---------------------------------------------------------------------------


def test_heavy_industry_catalog_contains_revenue_cost_profit(monkeypatch) -> None:
    _set_template(monkeypatch, "heavy_industry")
    import metric_registry
    cat = metric_registry.metric_prompt_catalog()
    for name in ("revenue", "cost", "profit"):
        assert name in cat, f"heavy catalog missing '{name}'"
    assert "fact_project_finance" in (cat["revenue"].get("source_table") or "")


def test_mechanical_catalog_has_no_heavy_fact_project_finance(monkeypatch) -> None:
    """AC.1: mechanical catalog must not reference fact_project_finance in source or expression."""
    _set_template(monkeypatch, "mechanical_manufacturing")
    import metric_registry
    cat = metric_registry.metric_prompt_catalog()
    heavy_leak = [
        name for name, v in cat.items()
        if "fact_project_finance" in str(v.get("source_table") or "")
        or "fact_project_finance" in str(v.get("expression") or "")
    ]
    assert heavy_leak == [], f"heavy metrics leaked into mechanical catalog: {heavy_leak}"


def test_mechanical_catalog_has_own_metrics(monkeypatch) -> None:
    """mechanical catalog has sales_revenue → fact_sales_order."""
    _set_template(monkeypatch, "mechanical_manufacturing")
    import metric_registry
    cat = metric_registry.metric_prompt_catalog()
    assert "sales_revenue" in cat, "mechanical catalog missing sales_revenue"
    assert "fact_sales_order" in str(cat["sales_revenue"].get("source_table") or "")


def test_commerce_catalog_has_no_heavy_fact_project_finance(monkeypatch) -> None:
    _set_template(monkeypatch, "commerce_logistics")
    import metric_registry
    cat = metric_registry.metric_prompt_catalog()
    heavy_leak = [
        name for name, v in cat.items()
        if "fact_project_finance" in str(v.get("source_table") or "")
        or "fact_project_finance" in str(v.get("expression") or "")
    ]
    assert heavy_leak == [], f"heavy metrics leaked into commerce catalog: {heavy_leak}"


def test_real_estate_catalog_has_no_heavy_fact_project_finance(monkeypatch) -> None:
    _set_template(monkeypatch, "real_estate_services")
    import metric_registry
    cat = metric_registry.metric_prompt_catalog()
    heavy_leak = [
        name for name, v in cat.items()
        if "fact_project_finance" in str(v.get("source_table") or "")
        or "fact_project_finance" in str(v.get("expression") or "")
    ]
    assert heavy_leak == [], f"heavy metrics leaked into real_estate catalog: {heavy_leak}"


# ---------------------------------------------------------------------------
# AC.4 — effective_metric_names() is template-scoped
# ---------------------------------------------------------------------------


def test_effective_metric_names_contains_own_metrics_not_heavy(monkeypatch) -> None:
    """AC.4: effective_metric_names for mechanical has sales_revenue but NOT heavy revenue."""
    _set_template(monkeypatch, "mechanical_manufacturing")
    import metric_registry
    eff = metric_registry.effective_metric_names()
    assert "sales_revenue" in eff, "effective_metric_names missing mechanical sales_revenue"
    assert "revenue" not in eff, "heavy 'revenue' leaked into mechanical effective_metric_names"
    assert "profit" not in eff, "heavy 'profit' leaked into mechanical effective_metric_names"


def test_effective_metric_names_for_heavy_includes_registry_metrics(monkeypatch) -> None:
    """effective_metric_names for heavy includes the static REGISTRY metrics."""
    _set_template(monkeypatch, "heavy_industry")
    import metric_registry
    eff = metric_registry.effective_metric_names()
    assert "revenue" in eff
    assert "cost" in eff
    assert "profit" in eff


# ---------------------------------------------------------------------------
# Catalog size sanity
# ---------------------------------------------------------------------------


def test_mechanical_catalog_is_smaller_than_heavy(monkeypatch) -> None:
    """Non-heavy catalog should be smaller (no REGISTRY base), at least < 25 metrics."""
    _set_template(monkeypatch, "mechanical_manufacturing")
    import metric_registry
    cat_mech = metric_registry.metric_prompt_catalog()

    _set_template(monkeypatch, "heavy_industry")
    cat_heavy = metric_registry.metric_prompt_catalog()

    # mechanical should have fewer metrics than heavy (no 21 REGISTRY entries as base)
    assert len(cat_mech) < len(cat_heavy), (
        f"mechanical catalog ({len(cat_mech)}) should be smaller than heavy ({len(cat_heavy)})"
    )
