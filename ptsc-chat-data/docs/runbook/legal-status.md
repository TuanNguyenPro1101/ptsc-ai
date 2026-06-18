# Legal Status — ORCA AI

**Last updated:** 2026-06-18
**Decision owner:** Brian Nguyen (PM)

## S-D6 — Legal documents status

**Decision:** Continue using the current draft legal documents for pilot onboarding until external legal counsel provides sign-off. Terms, Privacy, and DPA are published in the live frontend; publication does not constitute counsel approval.

| Document | Status | Location |
|---|---|---|
| Terms of Service | Draft — published for pilots | Live at `/terms`; source: `frontend/public/legal/terms-of-service.md` |
| Privacy Policy | Draft — published for pilots | Live at `/privacy`; source: `frontend/public/legal/privacy-policy.md` |
| Data Processing Agreement | Draft — published for review | Live at `/legal/dpa`; source: `frontend/public/legal/dpa.md` |
| NDA template | Draft — share only with PM approval | Not yet published |

## Pending counsel sign-off checklist

- [ ] ToS: liability limitations, GDPR/PDPA data processor clauses
- [ ] Privacy: NĐ13/2023 Vietnamese personal data protection compliance
- [ ] SLA: uptime commitment wording for pilot contracts
- [ ] DPA: external counsel sign-off before any EU/enterprise customer
- [ ] Standard pilot contract: payment terms, IP ownership, confidentiality

## Review trigger

Counsel sign-off must happen **before** first paying customer invoice is issued. Target: before Sprint 3 ends.

**If counsel requests changes:** update the live pages in the Vite frontend, redeploy, notify active pilot users via email.

## Contact

External counsel: TBD (assign before Sprint 3).
Internal approver: Brian Nguyen (brian.nguyen@thegeng.com).
