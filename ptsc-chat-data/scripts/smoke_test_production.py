"""
Production Smoke Test — Auth + Stripe Checkout + Billing Portal
===============================================================
Covers: C2.3 (auth flow), C3.2 (checkout), C3.4 (portal)

Usage:
    python scripts/smoke_test_production.py

Requires:
    pip install httpx supabase

Env vars (loaded from .env or passed directly):
    SMOKE_BASE_URL     — backend base URL, e.g. https://api.orca.thegeng.com
    SMOKE_TEST_EMAIL   — email to use for magic link test (must be a real inbox you can access)
    SUPABASE_URL       — your Supabase project URL
    SUPABASE_ANON_KEY  — Supabase anon key
    STRIPE_SECRET_KEY  — Stripe secret key (sk_test_...)
"""

import os
import sys
import json
import time
from pathlib import Path

# Load .env
env_file = Path(__file__).parent.parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())

try:
    import httpx
except ImportError:
    print("❌  Missing httpx — run: pip install httpx")
    sys.exit(1)

# ─── Config ──────────────────────────────────────────────────────────────────

BASE_URL       = os.environ.get("SMOKE_BASE_URL", "https://api.orca.thegeng.com").rstrip("/")
TEST_EMAIL     = os.environ.get("SMOKE_TEST_EMAIL", "")
SUPABASE_URL   = os.environ.get("SUPABASE_URL", "")
SUPABASE_ANON  = os.environ.get("SUPABASE_ANON_KEY", "")
STRIPE_SK      = os.environ.get("STRIPE_SECRET_KEY", "")
APP_API_KEY    = os.environ.get("APP_API_KEY", "")
# JWT token from browser (DevTools → Application → LocalStorage → sb-*-auth-token → access_token)
SMOKE_JWT      = os.environ.get("SMOKE_JWT_TOKEN", "").strip()

TIMEOUT = 15  # seconds

# ─── Helpers ─────────────────────────────────────────────────────────────────

PASS = "✅"
FAIL = "❌"
WARN = "⚠️ "
INFO = "ℹ️ "

results: list[tuple[str, bool, str]] = []

def check(label: str, ok: bool, detail: str = ""):
    symbol = PASS if ok else FAIL
    print(f"  {symbol}  {label}" + (f"\n       {detail}" if detail else ""))
    results.append((label, ok, detail))

def section(title: str):
    print(f"\n{'─'*60}")
    print(f"  {title}")
    print(f"{'─'*60}")

def get(path: str, headers: dict | None = None) -> httpx.Response | None:
    try:
        return httpx.get(f"{BASE_URL}{path}", headers=headers or {}, timeout=TIMEOUT, follow_redirects=True)
    except Exception as e:
        return None

def post(path: str, body: dict, headers: dict | None = None) -> httpx.Response | None:
    try:
        return httpx.post(f"{BASE_URL}{path}", json=body, headers=headers or {}, timeout=TIMEOUT)
    except Exception as e:
        return None

# ─── Phase 1: Health ─────────────────────────────────────────────────────────

section("Phase 1 — Backend Health")

r = get("/api/health")
check("GET /api/health → 200", r is not None and r.status_code in (200, 204),
      f"status={r.status_code if r else 'no response'}")

if r and r.status_code == 200:
    try:
        data = r.json()
        check("Health body has 'status' field", "status" in data, str(data)[:120])
    except Exception:
        check("Health body is valid JSON", False, r.text[:120])

# ─── Phase 2: Billing Catalog ─────────────────────────────────────────────────

section("Phase 2 — Billing Catalog")

r = get("/api/billing/catalog")
check("GET /api/billing/catalog → 200", r is not None and r.status_code == 200,
      f"status={r.status_code if r else 'no response'}")

if r and r.status_code == 200:
    try:
        data = r.json()
        check("Stripe secret key present on server", data.get("stripe_secret_key_present") is True)
        check("Stripe publishable key present on server", data.get("stripe_publishable_key_present") is True)
        configured = data.get("configured_price_count", 0)
        check(f"≥6 prices configured ({configured} found)", configured >= 6,
              "Expected ≥6 (3 plans × 2 cycles USD minimum)")
        catalog = data.get("catalog", [])
        plans = [p["slug"] for p in catalog] if catalog else []
        check("Plans: starter, growth, business present", set(plans) >= {"starter", "growth", "business"},
              f"Found: {plans}")
    except Exception as e:
        check("Billing catalog JSON parse", False, str(e))

# ─── Phase 3: Auth Status (unauthenticated) ───────────────────────────────────

section("Phase 3 — Auth Status (unauthenticated)")

r = get("/api/auth/status")
check("GET /api/auth/status → 200", r is not None and r.status_code == 200)

if r and r.status_code == 200:
    try:
        data = r.json()
        check("authenticated=false when no token sent", data.get("authenticated") is False,
              str(data)[:120])
        check("auth_enabled field present", "auth_enabled" in data)
        check("auth_mode field present", "auth_mode" in data)
    except Exception as e:
        check("Auth status JSON parse", False, str(e))

# ─── Phase 4: Checkout Session (Stripe sandbox) ───────────────────────────────

section("Phase 4 — Stripe Checkout Session (sandbox, requires JWT)")

if not SMOKE_JWT:
    print(f"  {WARN}  SMOKE_JWT_TOKEN not set — skipping authenticated checkout test.")
    print(f"       To run this phase:")
    print(f"       1. Log in at https://orca.thegeng.com/signup")
    print(f"       2. DevTools → Application → Local Storage → https://orca.thegeng.com")
    print(f"       3. Find key 'sb-ucxtibcyfzxmehjkqive-auth-token' → copy access_token value")
    print(f"       4. Re-run: SMOKE_JWT_TOKEN='<token>' python3 scripts/smoke_test_production.py")
else:
    print(f"  {INFO} JWT provided — testing checkout endpoint")
    auth_headers = {"Authorization": f"Bearer {SMOKE_JWT}"}
    checkout_body = {
        "plan": "starter",
        "currency": "USD",
        "cycle": "monthly",
        "start_trial": True,
        "success_url": "https://orca.thegeng.com/dashboard/billing?checkout=success",
        "cancel_url": "https://orca.thegeng.com/pricing",
    }
    r = post("/api/orgs/current/billing/checkout-session", checkout_body, headers=auth_headers)
    check("POST /api/orgs/current/billing/checkout-session → 200",
          r is not None and r.status_code == 200,
          f"status={r.status_code if r else 'no response'}" + (f"\n       body={r.text[:300]}" if r and r.status_code != 200 else ""))

    if r and r.status_code == 200:
        try:
            data = r.json()
            checkout_url = data.get("checkout_url")
            mode = data.get("mode", "unknown")
            check("Response mode is 'live' (Stripe connected)", mode == "live",
                  f"mode='{mode}' — if 'config_required', STRIPE_SECRET_KEY missing on Railway")
            if checkout_url:
                check("checkout_url returned (Stripe hosted URL)",
                      checkout_url.startswith("https://checkout.stripe.com"),
                      checkout_url[:80])
                print(f"\n  {INFO}  *** OPEN IN BROWSER ***")
                print(f"       {checkout_url}")
                print(f"       Test card: 4242 4242 4242 4242 | Exp: 12/29 | CVC: 123 | ZIP: 10001")
                print(f"       After success → check Railway logs for: 'process_billing_event'")
            else:
                check("checkout_url present", False, str(data)[:300])
        except Exception as e:
            check("Checkout session JSON parse", False, str(e))

# ─── Phase 5: Stripe Webhook (sanity check) ───────────────────────────────────

section("Phase 5 — Stripe Webhook endpoint reachable")

# Send a fake (unsigned) request — should get 400 (signature invalid), not 404
r = post("/api/billing/webhook", {"type": "ping", "data": {}})
webhook_reachable = r is not None and r.status_code in (200, 400, 422)
check("POST /api/billing/webhook endpoint reachable",
      webhook_reachable,
      f"status={r.status_code if r else 'no response'} "
      f"({'400 = endpoint exists, signature rejected ✓' if r and r.status_code == 400 else ''})")

r2 = post("/api/webhooks/stripe", {"type": "ping", "data": {}})
check("POST /api/webhooks/stripe alias reachable",
      r2 is not None and r2.status_code in (200, 400, 422),
      f"status={r2.status_code if r2 else 'no response'}")

# ─── Phase 6: Portal Session ─────────────────────────────────────────────────

section("Phase 6 — Stripe Portal Session (requires JWT + completed checkout)")

if not SMOKE_JWT:
    print(f"  {WARN}  SMOKE_JWT_TOKEN not set — skipping. Run after completing checkout (Phase 4).")
else:
    auth_headers = {"Authorization": f"Bearer {SMOKE_JWT}"}
    r = post("/api/orgs/current/billing/portal-session",
             {"return_url": "https://orca.thegeng.com/dashboard/billing"},
             headers=auth_headers)

    if r and r.status_code == 200:
        data = r.json()
        portal_url = data.get("portal_url") or data.get("url")
        check("Portal session URL returned", bool(portal_url), str(data)[:200])
        if portal_url:
            print(f"\n  {INFO}  Open portal in browser: {portal_url}")
    elif r and r.status_code == 400:
        body = r.text[:300]
        no_customer = "customer" in body.lower() or "stripe" in body.lower()
        check("Portal → 400 (expected if checkout not completed yet)", no_customer,
              f"{body} — complete Stripe checkout first, then re-run")
    else:
        check("Portal session endpoint reachable (with JWT)", r is not None,
              f"status={r.status_code if r else 'no response'}")

# ─── Phase 7: Supabase Auth (if credentials available) ───────────────────────

section("Phase 7 — Supabase Auth (magic link)")

if not SUPABASE_URL or not SUPABASE_ANON:
    print(f"  {WARN}  SUPABASE_URL / SUPABASE_ANON_KEY not configured — skipping")
elif not TEST_EMAIL:
    print(f"  {WARN}  Set SMOKE_TEST_EMAIL=your@email.com to test magic link flow")
    print(f"       Or test manually:")
    print(f"       1. Open https://orca.thegeng.com/signup")
    print(f"       2. Enter your email → click 'Gửi magic link'")
    print(f"       3. Open email → click magic link → should land on workspace")
    print(f"       4. Open DevTools → Application → Local Storage → look for sb-*-auth-token")
    print(f"       5. Copy the access_token → paste below in Phase 7b to test authenticated API")
else:
    try:
        import httpx as _hx
        # Trigger magic link (OTP)
        r = _hx.post(
            f"{SUPABASE_URL}/auth/v1/otp",
            json={"email": TEST_EMAIL},
            headers={"apikey": SUPABASE_ANON, "Content-Type": "application/json"},
            timeout=10,
        )
        check(f"Magic link sent to {TEST_EMAIL}",
              r.status_code in (200, 204),
              f"status={r.status_code} — check inbox, click link, then re-run with JWT")
    except Exception as e:
        check("Supabase OTP request", False, str(e))

# ─── Summary ─────────────────────────────────────────────────────────────────

section("Summary")

passed = sum(1 for _, ok, _ in results if ok)
total = len(results)
failed_items = [(label, detail) for label, ok, detail in results if not ok]

print(f"\n  {PASS} Passed: {passed}/{total}")

if failed_items:
    print(f"  {FAIL} Failed ({len(failed_items)}):")
    for label, detail in failed_items:
        print(f"       • {label}")
        if detail:
            print(f"         {detail[:100]}")

print(f"""
{'─'*60}
MANUAL STEPS still required:
  A. Magic link auth (Phase 7): open /signup → enter email → click link in inbox
  B. Stripe checkout (Phase 4): open the checkout_url printed above → use test card:
       Card: 4242 4242 4242 4242  Exp: 12/29  CVC: 123
  C. Stripe webhook: after checkout, check Railway logs for:
       "process_billing_event: customer.subscription.created"
  D. Billing portal (Phase 6): run again after checkout to get portal URL
  E. Google OAuth: click "Đăng nhập với Google" on /signup → verify redirect works
{'─'*60}
""")

sys.exit(0 if not failed_items else 1)
