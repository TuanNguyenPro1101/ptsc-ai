# Onboarding Backbone Runbook

This runbook covers the non-vendor Fast Track surfaces that are now wired in the existing FastAPI app.

## Template Catalog

- `GET /api/templates/catalog`
- Returns all template slugs discovered under `templates/`
- Includes KPI summaries, starter questions, sample corpus filenames, and landing-page markdown snippets

Use this endpoint to drive:
- onboarding step 4 template cards
- template preview modals
- future industry landing pages in the marketing site

Template lookup now follows the current org in both SQLite and Postgres modes, so a workspace can switch templates without relying on demo-only defaults.

## Org Template Apply

- `POST /api/orgs/current/template`
- Request body:

```json
{
  "template_slug": "commerce_logistics",
  "bootstrap_sample_corpus": false
}
```

Behavior:
- updates `orgs.industry`
- returns the selected template payload immediately
- optionally ingests sample corpus files when `bootstrap_sample_corpus=true` and `ENABLE_RAG=true`

Notes:
- default path is metadata-only, so frontend can finish the wizard before RAG infra is ready
- starter questions are returned in the response but are not yet persisted into a dedicated suggestions table

## Org Profile Update

- `PATCH /api/orgs/current`

Request fields now support:
- `org_name`
- `industry`
- `company_size`
- `country`
- `phone`
- `onboarding_completed`

This is the persistence layer behind the in-app workspace setup panel.

## Custom Definitions

- `GET /api/orgs/current/definitions`
- `PATCH /api/orgs/current/definitions`

Behavior:
- loads template KPI defaults from `templates/<industry>/metrics.yml`
- loads column metadata from `templates/<industry>/data_contract.py`
- merges workspace-specific overrides from `tenant_overrides/<org_id>.yml`
- writes only edited KPI/column fields back to the override file

This is the backbone for onboarding step 6 in the GTM plan:
- KPI label/description/formula overrides
- business descriptions for uploaded-template columns
- future semantic cache invalidation and template-specific query tuning

## Org Usage

- `GET /api/orgs/current/usage`

Returns:
- plan limits for queries, seats, and RAG docs
- current-month query count from `audit_log`
- current seat count from `org_members`
- current RAG doc count when the document store is configured
- `near_limit_dimensions` and `upgrade_recommended` for in-app billing nudges

Current default:
- `trial` falls back to Starter limits until a paid plan is attached

Enforcement now live:
- `POST /api/orgs/current/members` blocks when seat limit is reached
- `POST /api/query` and `POST /api/query/stream` block when monthly query limit is reached
- default demo traffic is not affected unless the request is tied to a provisioned org

## Data Import Preview

- `POST /api/orgs/current/data/import-preview`
- multipart upload with `file`

Behavior:
- reads CSV/XLSX using the current org template
- checks plan-based upload size guardrails
- returns detected tables, row counts, columns, and missing tables
- does not write into tenant data yet

This gives the onboarding/upload step a safe backbone before full import commit wiring.

## Data Import Commit

- `POST /api/orgs/current/data/import`
- multipart upload with `file`

Behavior:
- validates the upload using the current org template and plan guardrails
- builds an org-isolated SQLite mart under `tenant_datasets/<org_id>/`
- updates the org record with the active import batch and active SQLite mart path
- SQLite query traffic for that workspace now resolves against the imported mart automatically

Current limitation:
- live import commit is implemented for SQLite workspaces first
- Postgres tenant import activation is still a future follow-on slice

## External Inputs Still Needed Later

- Supabase project + webhook config for full signup flow
- Stripe Checkout + Portal keys and real price IDs
- Resend or equivalent for invite delivery and lifecycle emails
- Next.js marketing/app shell if we move beyond the current Vite frontend
