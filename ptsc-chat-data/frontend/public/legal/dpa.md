# Data Processing Agreement (DPA)

**Version:** 1.0  
**Effective Date:** 17 May 2026

This Data Processing Agreement ("**DPA**") is entered into between:

- **Controller:** The Customer entity identified in the applicable Order Form or account registration ("**Controller**" or "**Customer**"); and  
- **Processor:** **The Geng Co., Ltd.**, a company registered under the laws of Vietnam, operating ORCA AI ("**Processor**" or "**The Geng**").

This DPA forms part of, and is incorporated into, the ORCA AI Terms of Service ("**Agreement**") between the parties. In the event of any conflict between this DPA and the Agreement, this DPA shall prevail with respect to the processing of personal data.

---

## 1. Definitions

**"Applicable Data Protection Law"** means all laws and regulations applicable to the processing of Personal Data under this DPA, including (as applicable):
- EU General Data Protection Regulation 2016/679 ("**GDPR**") and its UK equivalent ("**UK GDPR**");
- Vietnam Decree No. 13/2023/NĐ-CP on Personal Data Protection ("**Decree 13**");
- Any other national or regional privacy law applicable to a party's activities.

**"Personal Data"** means any information relating to an identified or identifiable natural person that is processed by the Processor on behalf of the Controller in connection with the Service.

**"Processing"** has the meaning given in Applicable Data Protection Law and includes any operation performed on Personal Data (collection, storage, retrieval, use, disclosure, deletion, etc.).

**"Data Subject"** means the natural person to whom Personal Data relates.

**"Sub-Processor"** means any third party engaged by the Processor to process Personal Data on behalf of the Controller.

**"Security Incident"** means a confirmed breach of security leading to accidental or unlawful destruction, loss, alteration, unauthorized disclosure of, or access to, Personal Data.

**"SCCs"** means the Standard Contractual Clauses for the transfer of personal data to third countries as adopted by the European Commission Decision 2021/914.

---

## 2. Scope and Nature of Processing

**2.1 Role of the Parties.** The Controller determines the purposes and means of processing Personal Data. The Processor processes Personal Data only on behalf of and under the documented instructions of the Controller.

**2.2 Subject Matter.** The Processor processes Personal Data solely to provide the ORCA AI Service as described in the Agreement, including:
- Hosting and operating the Service infrastructure;
- Processing user queries and generating AI-assisted analytics;
- Maintaining audit logs and access controls;
- Providing customer support.

**2.3 Duration.** Processing continues for the duration of the Agreement and, thereafter, until all Personal Data is returned or deleted in accordance with Section 9.

**2.4 Detailed Description.** A detailed description of the processing activities, categories of data, and data subjects is set out in **Annex I**.

---

## 3. Obligations of the Processor

The Processor shall:

**3.1 Instructions.** Process Personal Data only on documented instructions from the Controller (including as set out in the Agreement and this DPA). If the Processor is required by applicable law to process Personal Data for another purpose, it shall inform the Controller before such processing unless prohibited by law on grounds of public interest.

**3.2 Confidentiality.** Ensure that all personnel authorized to process Personal Data are bound by appropriate confidentiality obligations.

**3.3 Security.** Implement and maintain the technical and organizational security measures set out in **Annex II** and as required by Article 32 GDPR and Decree 13.

**3.4 Sub-Processors.** Not engage Sub-Processors except as set out in Section 4.

**3.5 Assistance.** Assist the Controller in fulfilling its obligations to respond to Data Subject requests (Section 6) and to comply with its security, breach notification, impact assessment, and prior consultation obligations (Sections 7–8).

**3.6 Deletion or Return.** Upon termination or expiry of the Agreement, or upon written request, delete or return Personal Data as set out in Section 9.

**3.7 Audit.** Make available to the Controller all information necessary to demonstrate compliance with this DPA and to allow and contribute to audits as set out in Section 10.

**3.8 Notification of Unlawful Instructions.** Immediately inform the Controller if, in the Processor's opinion, an instruction violates Applicable Data Protection Law.

---

## 4. Sub-Processors

**4.1 Authorization.** The Controller grants general authorization for the Processor to engage the Sub-Processors listed in **Annex III**.

**4.2 New Sub-Processors.** The Processor shall give the Controller at least **30 days' written notice** before engaging a new Sub-Processor or making material changes to an existing Sub-Processor's role. The Controller may object to a new Sub-Processor on reasonable data protection grounds within 14 days of notice. If the parties cannot resolve the objection, the Controller may terminate the relevant part of the Service with a pro-rata refund.

**4.3 Sub-Processor Obligations.** The Processor shall impose on each Sub-Processor data protection obligations equivalent to those in this DPA through a written contract.

**4.4 Liability.** The Processor remains fully liable to the Controller for the performance of a Sub-Processor's obligations.

---

## 5. Technical and Organizational Security Measures

The Processor implements the measures described in **Annex II**, which are designed to ensure a level of security appropriate to the risk, including:

- Encryption of Personal Data in transit (TLS 1.2+) and at rest (AES-256);
- Access control: role-based access with least-privilege principle; JWT-based authentication;
- PII masking before transmission to AI inference systems;
- Rate limiting and anomaly detection to prevent unauthorized access;
- Audit logging with tamper-evidence controls;
- Regular vulnerability assessments and dependency scanning;
- Business continuity and incident response procedures.

The Processor may update security measures over time, provided the overall level of protection is not materially diminished.

---

## 6. Data Subject Rights

The Processor shall promptly (and in any event within **5 business days**) notify the Controller of any Data Subject request it receives that relates to Personal Data processed under this DPA. The Processor shall not respond to such a request on the Controller's behalf unless expressly authorized to do so.

The Processor shall provide reasonable technical assistance to the Controller to facilitate the Controller's compliance with Data Subject rights (access, rectification, erasure, restriction, portability, and objection) at the Controller's reasonable cost.

---

## 7. Personal Data Breach Notification

**7.1** The Processor shall notify the Controller without undue delay, and in any event **within 48 hours** of becoming aware of a confirmed Security Incident involving Personal Data processed under this DPA.

**7.2** The notice shall include (to the extent available at the time):
- Nature of the Security Incident, including categories and approximate number of Data Subjects and records affected;
- Contact details of the Processor's data protection contact;
- Likely consequences of the incident;
- Measures taken or proposed to address the incident.

**7.3** The Processor shall cooperate with the Controller's investigation and remediation efforts and shall provide further information as it becomes available.

**7.4** Notification under this Section does not constitute an admission of fault or liability.

---

## 8. Data Protection Impact Assessments

The Processor shall provide reasonable assistance to the Controller if the Controller is required to carry out a data protection impact assessment (DPIA) or prior consultation with a supervisory authority in respect of processing under this DPA.

---

## 9. Data Return and Deletion

**9.1** Upon expiry or termination of the Agreement, or upon the Controller's written request, the Processor shall (at the Controller's election):
- Return all Personal Data to the Controller in a commonly used, machine-readable format; or
- Securely delete all Personal Data,

within **30 days** of the request or termination date.

**9.2** Where the Processor is required by applicable law to retain certain Personal Data beyond this period, the Processor shall inform the Controller of the legal basis and the categories of data retained, and shall continue to protect such data in accordance with this DPA.

**9.3** The Processor shall provide written confirmation of deletion upon request.

---

## 10. Audit Rights

**10.1** Upon at least **30 days' written notice**, the Controller may conduct (or appoint an independent auditor to conduct) an audit of the Processor's data processing activities under this DPA, subject to:
- Reasonable confidentiality obligations;
- Audits being limited to once per 12-month period (except following a confirmed Security Incident);
- The Controller bearing its own costs.

**10.2** As an alternative to a direct audit, the Processor shall provide, upon request, its most recent relevant third-party audit report (e.g., SOC 2 Type II) where available under confidentiality.

---

## 11. International Transfers

**11.1 EEA/UK Transfers.** Where Personal Data originating in the EEA or UK is transferred to Sub-Processors located outside the EEA/UK, such transfers are governed by SCCs (Module 3: Processor-to-Sub-Processor) or an equivalent transfer mechanism recognized under Applicable Data Protection Law.

**11.2 Vietnam Transfers.** Transfers of Personal Data from Vietnam to third countries shall comply with Chapter V of Decree 13/2023, including any applicable cross-border transfer conditions.

**11.3** The Processor shall maintain a record of all cross-border transfers and shall make it available to the Controller upon request.

---

## 12. Term and Termination

This DPA shall remain in effect for as long as the Processor processes Personal Data on behalf of the Controller under the Agreement. This DPA terminates automatically upon termination or expiry of the Agreement, subject to the survival of provisions relating to Security Incidents, audit, and deletion obligations.

---

## Annex I — Description of Processing Activities

| Element | Details |
|---|---|
| **Subject matter** | AI-assisted business analytics and data querying |
| **Duration** | Duration of the Agreement |
| **Nature of processing** | Collection, storage, retrieval, use, analysis, transmission, deletion |
| **Purpose** | Providing the ORCA AI Service (natural-language analytics, SQL generation, visualization, audit logging) |
| **Categories of Personal Data** | • User account data: name, email, role, department<br>• Query content: natural-language questions (may incidentally contain personal identifiers)<br>• Usage logs: IP addresses, session timestamps, feature interactions<br>• Billing data: invoice records (not raw payment credentials) |
| **Special categories** | None intentionally collected. Query content is automatically scanned and masked for sensitive identifiers before AI processing. |
| **Categories of Data Subjects** | Employees, contractors, and authorized users of the Controller organization |
| **Frequency of transfer** | Continuous (real-time during Service use) |
| **Retention** | Per the Processor's retention schedule in the Privacy Policy; configurable by Controller admin for audit logs (minimum 90 days) |

---

## Annex II — Technical and Organizational Measures

### Access Control
- Role-based access control (RBAC) with least-privilege enforcement
- JWT-based authentication using RS256/ES256 verified against Supabase JWKS
- Multi-factor authentication (TOTP) available for organization administrators
- Automatic session expiry; no long-lived unauthenticated tokens

### Cryptography
- All data in transit encrypted with TLS 1.2 or higher
- Database encryption at rest via Supabase (AES-256)
- Passwords never stored; managed via Supabase Auth (bcrypt)

### PII and Data Minimization
- Automatic regex-based PII detection and masking applied to query content before forwarding to AI inference providers
- Covered identifiers: Vietnamese national ID (CCCD/CMND), phone numbers, email addresses, IBAN, tax codes

### Logging and Monitoring
- Tamper-evident audit logs for all privileged operations
- Redis-backed rate limiting to detect and block abusive access patterns
- Application-level error logging (no personal data in log messages by design)

### Incident Response
- Documented incident response procedure; designated contacts
- Security Incident notification within 48 hours to Controller
- Post-incident review for significant events

### Vulnerability Management
- Dependency scanning on each CI/CD build (Gitleaks for secret detection)
- Regular security reviews of third-party dependencies
- No hardcoded secrets; all credentials managed via environment variables

### Organizational Measures
- Confidentiality obligations for all personnel with access to Personal Data
- Data protection training for engineering and support staff
- Vendor (Sub-Processor) assessment before engagement

### Business Continuity
- Database backups via Supabase (point-in-time recovery)
- Multi-region failover capability (configurable)
- Tested recovery procedures for infrastructure failures

---

## Annex III — Approved Sub-Processors

| Sub-Processor | Entity | Country | Processing Activity | Safeguards |
|---|---|---|---|---|
| **OpenAI, LLC** | OpenAI, LLC | United States | AI language model inference (query processing, SQL generation) | SCCs; OpenAI Enterprise Data Processing Addendum |
| **Supabase, Inc.** | Supabase, Inc. | United States | PostgreSQL database hosting, authentication, row-level security | SCCs; SOC 2 Type II |
| **Railway Corp.** | Railway Corp. | United States | Application hosting, container orchestration | SCCs |
| **Stripe, Inc.** | Stripe, Inc. | United States | Payment processing (no raw payment data stored by Processor) | SCCs; PCI-DSS Level 1 |
| **Upstash, Inc.** | Upstash, Inc. | United States | Redis-compatible in-memory data store (rate limiting, session caching) | SCCs |

The Processor shall update this Annex upon engaging new Sub-Processors in accordance with Section 4.2.

---

*For questions about this DPA or to execute a countersigned copy, contact: [brian.nguyen@thegeng.com](mailto:brian.nguyen@thegeng.com)*

*© 2026 The Geng Co., Ltd.*
