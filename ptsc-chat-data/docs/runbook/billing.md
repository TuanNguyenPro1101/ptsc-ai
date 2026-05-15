# Billing Runbook

## Goal

Prepare the repo for Stripe-backed self-serve billing without blocking on live credentials.

Current backend support:

- pricing catalog endpoint: `GET /api/billing/catalog`
- plan selection endpoint: `POST /api/orgs/current/billing/selection`
- checkout session scaffold: `POST /api/orgs/current/billing/checkout-session`
- portal session scaffold: `POST /api/orgs/current/billing/portal-session`
- env placeholders for Stripe keys and price IDs
- 14-day trial configurable via `BILLING_TRIAL_DAYS`

## Default catalog in code

The backend catalog currently follows the GTM doc defaults:

- Starter: `$149/mo`, `$1,432/yr`, `3,654,000 VND/mo`, `35,078,000 VND/yr`
- Growth: `$499/mo`, `$4,790/yr`, `12,234,000 VND/mo`, `117,448,000 VND/yr`
- Business: `$1,499/mo`, `$14,390/yr`, `36,732,000 VND/mo`, `352,659,000 VND/yr`

These are served even before Stripe is configured, so frontend work can continue.

## Env placeholders

```env
BILLING_TRIAL_DAYS=14
STRIPE_PUBLISHABLE_KEY=
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
STRIPE_PRICE_STARTER_USD_MONTHLY=
STRIPE_PRICE_STARTER_USD_YEARLY=
STRIPE_PRICE_STARTER_VND_MONTHLY=
STRIPE_PRICE_STARTER_VND_YEARLY=
STRIPE_PRICE_GROWTH_USD_MONTHLY=
STRIPE_PRICE_GROWTH_USD_YEARLY=
STRIPE_PRICE_GROWTH_VND_MONTHLY=
STRIPE_PRICE_GROWTH_VND_YEARLY=
STRIPE_PRICE_BUSINESS_USD_MONTHLY=
STRIPE_PRICE_BUSINESS_USD_YEARLY=
STRIPE_PRICE_BUSINESS_VND_MONTHLY=
STRIPE_PRICE_BUSINESS_VND_YEARLY=
```

## Verification

```bash
curl http://127.0.0.1:8010/api/billing/catalog
```

The response includes:

- whether publishable/secret/webhook secrets are present
- whether the Stripe SDK is currently wired (`stripe_sdk_present`)
- how many Stripe price IDs are already configured
- the full plan catalog

## New scaffold behavior

### Plan selection

`POST /api/orgs/current/billing/selection`

Use this to bind onboarding step 3 before live payments exist. It:

- updates `org.plan`
- updates `org.billing_currency`
- keeps `billing_status=trialing` for trial-based onboarding
- makes plan enforcement use the selected tier immediately

### Checkout session scaffold

`POST /api/orgs/current/billing/checkout-session`

Today this returns a production-shaped payload:

- selected plan/price
- resolved success/cancel URLs
- a stable scaffold `session_id`
- `missing_config` list when Stripe keys or price IDs are absent
- `preview_payload` showing what should be sent to Stripe later

This is intentionally honest: no fake live checkout URL is returned until Stripe SDK + credentials are present.

### Portal session scaffold

`POST /api/orgs/current/billing/portal-session`

Returns:

- resolved return URL
- `missing_config` such as `stripe_customer_id`
- a preview payload for the future Stripe customer portal call

## External inputs still needed

- Stripe account
- live/test API keys
- created product/price IDs
- final tax/VAT setup
- dunning/refund policy decisions if they differ from the GTM defaults
