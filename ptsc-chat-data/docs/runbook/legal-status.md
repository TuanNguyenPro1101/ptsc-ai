# Legal Status — ORCA AI

**Last updated:** 2026-05-18  
**Decision owner:** Brian Nguyen (PM)

## S-D6 — Legal documents status

**Decision:** Continue using the current draft legal documents (Terms of Service, Privacy Policy) for all pilot onboarding until external legal counsel provides sign-off.

| Document | Status | Location |
|---|---|---|
| Terms of Service | Draft — in use for pilots | Not currently published in the live frontend; add under `ptsc-chat-data/frontend/src/` before public self-serve |
| Privacy Policy | Draft — in use for pilots | Not currently published in the live frontend; add under `ptsc-chat-data/frontend/src/` before public self-serve |
| NDA template | Draft — share only with PM approval | Not yet published |

## Pending counsel sign-off checklist

- [ ] ToS: liability limitations, GDPR/PDPA data processor clauses
- [ ] Privacy: NĐ13/2023 Vietnamese personal data protection compliance
- [ ] SLA: uptime commitment wording for pilot contracts
- [ ] DPA (Data Processing Agreement): required before any EU/enterprise customer
- [ ] Standard pilot contract: payment terms, IP ownership, confidentiality

## Review trigger

Counsel sign-off must happen **before** first paying customer invoice is issued. Target: before Sprint 3 ends.

**If counsel requests changes:** update the live pages in the Vite frontend, redeploy, notify active pilot users via email.

## Contact

External counsel: TBD (assign before Sprint 3).
Internal approver: Brian Nguyen (brian.nguyen@thegeng.com).
