# Activation Keys — Runbook

> **Model**: ORCA Year-1 activation key model (replaces Stripe self-checkout for VN market).  
> **Key format**: `ORCA-{TIER}-{8charBase32}` — e.g. `ORCA-GROWTH-7K3M9P2A`  
> **Tiers**: `starter` (3 seats) · `growth` (10 seats) · `business` (30 seats)

---

## 1  Issuing a Key (CLI)

Run from project root with the backend `.venv` active:

```bash
cd ptsc-chat-data
source .venv/bin/activate    # or .venv/Scripts/activate on Windows

# Issue a Growth key tied to a specific customer email
python scripts/issue_activation_key.py \
    --tier growth \
    --email customer@company.com \
    --issued-by brian \
    --notes "Luxta pilot signed 2026-05-19"

# Issue a Starter key with no email restriction (e.g. conference giveaway)
python scripts/issue_activation_key.py \
    --tier starter \
    --issued-by brian \
    --notes "VN fintech event May 2026"

# Issue a Business key
python scripts/issue_activation_key.py \
    --tier business \
    --email enterprise@corp.vn \
    --issued-by brian
```

Output: the raw key, e.g. `ORCA-GROWTH-3Q7RHXJM`

### Email restriction

- If `--email` is provided, the endpoint enforces that the **redeeming user's email matches exactly** (case-insensitive). Use this for named deals.
- If `--email` is omitted, any authenticated user can redeem the key. Use this for campaign or event keys.
- If a key already exists for that email, the CLI warns but still issues a new key (old key stays valid until redeemed).

---

## 2  Tracking Keys

```bash
# List all issued keys with redemption status
python scripts/issue_activation_key.py --list

# Look up one specific key
python scripts/issue_activation_key.py --lookup ORCA-GROWTH-7K3M9P2A
```

Sample output:
```
ORCA-GROWTH-7K3M9P2A  [✓ REDEEMED]  tier=growth  seats=10
  issued_to=customer@luxta.com  by=brian  at=2026-05-19T04:00:00Z
  redeemed_by=org_abc123 at=2026-05-20T09:14:22Z
  notes=Luxta pilot signed 2026-05-19
```

---

## 3  Tier Feature Matrix

| Feature                    | Starter (3 seats) | Growth (10 seats) | Business (30 seats) |
|----------------------------|:-----------------:|:-----------------:|:-------------------:|
| SQL query (chat)           | ✓                 | ✓                 | ✓                   |
| FNA / financial analysis   | ✗                 | ✓                 | ✓                   |
| Custom templates           | ✗                 | ✓                 | ✓                   |
| Data upload (own data)     | ✗                 | ✓                 | ✓                   |
| Member invite              | ✗                 | ✓                 | ✓                   |
| Analytics / KPI dashboard  | ✗                 | ✓                 | ✓                   |
| Priority support           | ✗                 | ✗                 | ✓                   |
| Dedicated onboarding       | ✗                 | ✗                 | ✓                   |

These features are returned by `TIER_FEATURES` in `backend/activation.py` and included in the `/api/orgs/current/activate` response.

---

## 4  Customer Email Template (VN copy)

```
Subject: Key kích hoạt ORCA Analytics của bạn

Chào [Tên khách hàng],

Cảm ơn bạn đã chọn ORCA Analytics. Dưới đây là key kích hoạt gói [Gói] của bạn:

    [KEY]

Hướng dẫn kích hoạt:
1. Đăng ký tài khoản tại https://app.orca-analytics.vn
2. Sau khi đăng nhập, nhấn nút "Kích hoạt" ở góc trên hoặc chờ banner xuất hiện.
3. Nhập key kích hoạt và nhấn Xác nhận.

Key có hiệu lực ngay lập tức và không hết hạn sau khi đã kích hoạt.
Nếu bạn cần hỗ trợ, vui lòng liên hệ brian@orca-analytics.vn.

Trân trọng,
Đội ngũ ORCA Analytics
```

---

## 5  Redemption Flow (Backend Reference)

1. User signs up → role=`trial`, sample data pre-loaded.
2. Within 14 days OR clicking "Activate": frontend opens **ActivateKeyModal**.
3. User enters key → `POST /api/orgs/current/activate` with `{"key": "ORCA-GROWTH-..."}`.
4. Backend validates format, checks `activation_keys` table, verifies email match.
5. Atomic transaction:
   - `activation_keys.redeemed_at / redeemed_by_org_id / redeemed_by_user_id` set
   - `orgs.tier / orgs.seat_limit / orgs.activated_at / orgs.activation_key` set
   - `org_members.role` updated from `trial` → `admin` for redeeming user
   - Audit log entry written
6. Response includes `tier`, `seat_limit`, `features[]`.
7. Frontend refreshes auth state → admin UI unlocks.

---

## 6  Error Codes

| HTTP | Code              | Cause                                  |
|------|-------------------|----------------------------------------|
| 400  | `invalid_key`     | Key doesn't match expected format      |
| 404  | `key_not_found`   | Key not in DB                          |
| 409  | `already_redeemed`| Key was already used by another org    |
| 403  | `email_mismatch`  | Key was issued to a different email    |

---

## 7  Database Queries (SQLite)

```sql
-- All unredeemed keys
SELECT key, tier, issued_to_email, issued_by, issued_at, notes
FROM activation_keys
WHERE redeemed_at IS NULL
ORDER BY issued_at DESC;

-- All active orgs (activated via key)
SELECT o.id, o.name, o.tier, o.seat_limit, o.activation_key, o.activated_at
FROM orgs o
WHERE o.tier IS NOT NULL AND o.activated_at IS NOT NULL;

-- Keys issued in the last 30 days
SELECT * FROM activation_keys
WHERE issued_at >= datetime('now', '-30 days')
ORDER BY issued_at DESC;
```

---

## 8  Revoking a Key (Manual)

Keys cannot be revoked via CLI (by design — Year 1 simplicity). If a key must be invalidated:

```sql
-- Mark key as redeemed to prevent future use (use a sentinel org_id)
UPDATE activation_keys
SET redeemed_at = datetime('now'),
    redeemed_by_org_id = 'REVOKED',
    notes = 'Revoked: <reason>'
WHERE key = 'ORCA-GROWTH-XXXXXXXX';
```

Contact the engineering team to downgrade an org's tier if already activated.
