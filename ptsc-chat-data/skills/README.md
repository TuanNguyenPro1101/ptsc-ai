# ORCA Skill Catalog Scaffold

Domain intelligence skill definitions for future ORCA runtime integration. This
directory is currently a versioned catalog plus loader; it does not yet affect
query planning, metric registry behavior, insights, or RBAC enforcement.

## Architecture

```
skills/
├── README.md
├── loader.py              # Skill discovery and asset loading
├── du-an-hop-dong/        # heavy_industry: Project & Contract P&L
├── ban-hang-ton-kho/      # commerce_logistics: Sales & Inventory Ops
├── kinh-doanh-cho-thue/   # real_estate_services: Sales & Leasing
├── san-xuat-chat-luong/   # mechanical_manufacturing: Production & Quality
└── (future cross-cutting skills)
```

## Skill Manifest Structure

Each skill directory contains:

```
skill-slug/
├── manifest.yml           # Metadata, version, template links
├── semantic.yml           # KPI definitions (Vietnamese aliases, formulas)
├── planner_hints.yml      # Intent patterns → KPI/strategy mapping
├── prompts/
│   └── insight.md         # Domain-specific insight generation hints
├── governance/
│   └── rules.yml          # RBAC rules for this skill's KPIs
└── eval/
    └── golden.json        # Regression test questions
```

## Planned Activation Model

1. **Template-linked**: When an org selects a template, its default skills auto-activate
2. **Admin override**: Workspace admin can add/remove skills from catalog
3. **Runtime**: Active skills inject KPIs + planner hints into the query pipeline

These steps are not wired yet.

## Planned Integration Points

- `planner.py` may read `planner_hints.yml` after an explicit adapter maps skill intents to `QueryPlan.intent`
- `metric_registry.py` may load schema-validated `semantic.yml` KPIs into the template catalog
- `insight.py` may append `prompts/insight.md` context to insight generation
- `governance/policy.py` may load `governance/rules.yml` after RBAC semantics are wired
- `eval/regression/` may include `eval/golden.json` after the schema validator is extended beyond source-table checks

Until then, treat these files as reviewed product/domain metadata, not runtime source of truth.
