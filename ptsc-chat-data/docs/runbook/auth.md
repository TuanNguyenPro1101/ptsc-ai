# Auth Runbook

## Goal

Scaffold Fast Track auth so the backend can accept either:

- legacy internal headers: `X-PTSC-User`, `X-PTSC-Role`, `X-PTSC-Department`, `X-PTSC-Org-Id`
- bearer JWTs signed with HS256 (intended for Supabase Auth)

Current backend support is controlled by:

- `AUTH_ENABLED`
- `AUTH_MODE=header|jwt|hybrid`
- `AUTH_JWT_SECRET`
- `AUTH_JWT_ISSUER`
- `AUTH_JWT_AUDIENCE`

## Recommended staging config

```env
AUTH_ENABLED=true
AUTH_MODE=hybrid
AUTH_JWT_SECRET=<supabase-jwt-secret>
AUTH_JWT_ISSUER=https://<project-ref>.supabase.co/auth/v1
AUTH_JWT_AUDIENCE=authenticated
```

`hybrid` lets the current internal header flow keep working while frontend auth is being introduced.

## JWT claim mapping

The backend maps these claims to the internal request contract:

- `email` or `sub` -> `user_id`
- `user_metadata.role` or `app_metadata.role` -> `role`
- `user_metadata.department` or `app_metadata.department` -> `department`
- `app_metadata.org_id` or `user_metadata.org_id` -> `org_id`

## Debug endpoint

Use:

```bash
curl http://127.0.0.1:8010/api/auth/status
```

Or with bearer token:

```bash
curl http://127.0.0.1:8010/api/auth/status \
  -H "Authorization: Bearer <jwt>"
```

## Post-signup provisioning

The backend now exposes:

- `POST /api/auth/post-signup`

This is the intended webhook/backfill entry point for creating:

- org record
- tenant schema in Postgres
- first org member with role `admin`

Current payload:

```json
{
  "user_id": "user@example.com",
  "email": "user@example.com",
  "org_name": "Acme EPC",
  "org_id": "acme-epc",
  "industry": "heavy_industry",
  "role": "admin",
  "plan": "trial"
}
```

If `PTSC_API_KEY` is set, this endpoint requires that shared key.

## External inputs still needed

- actual Supabase project URL / issuer
- JWT secret
- Google OAuth client
- Microsoft OAuth client
- final claim shape if different from the mapping above
