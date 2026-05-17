# Privacy Policy

**Effective Date:** 17 May 2026  
**Last Updated:** 17 May 2026

This Privacy Policy describes how **The Geng Co., Ltd.** ("**The Geng**", "**we**", "**us**", or "**our**") collects, uses, discloses, and protects personal data in connection with **ORCA AI** (available at [https://orca.thegeng.com](https://orca.thegeng.com)) and any related APIs, integrations, or services (collectively, the "**Service**").

We are committed to compliance with the **EU General Data Protection Regulation (GDPR)**, the **Vietnam Personal Data Protection Decree (Decree No. 13/2023/NĐ-CP)**, and other applicable data protection laws.

---

## 1. Who We Are

**The Geng Co., Ltd.**  
Contact: [brian.nguyen@thegeng.com](mailto:brian.nguyen@thegeng.com)  
Website: [https://orca.thegeng.com](https://orca.thegeng.com)

For the purposes of GDPR, The Geng Co., Ltd. acts as a **data controller** with respect to the personal data of individuals who use the Service directly. Where The Geng processes personal data on behalf of a customer organization ("Customer"), The Geng acts as a **data processor** and the Customer acts as the controller. A Data Processing Agreement (DPA) is available upon request and at [https://orca.thegeng.com/legal/dpa](https://orca.thegeng.com/legal/dpa).

---

## 2. Information We Collect

### 2.1 Account Information
When you register or are provisioned an account, we collect:
- Full name and email address
- Organization / company name
- Job role and department
- Authentication credentials (managed via Supabase; passwords are never stored in plaintext)
- Billing information (payment method details handled exclusively by Stripe; The Geng does not store raw card numbers)

### 2.2 Query and Interaction Data
When you use ORCA AI to generate analytics, we process:
- Questions and prompts you submit ("query content")
- Generated SQL queries, chart configurations, and narrative responses
- Documents and datasets uploaded to the Service
- Feedback and ratings you provide on responses

> **PII Masking:** Before query content is forwarded to our AI inference sub-processor (OpenAI), it is automatically scanned and masked for common personal identifiers including Vietnamese national ID numbers (CCCD/CMND), phone numbers, email addresses, and financial identifiers. This is a technical control, not a guarantee of complete PII removal.

### 2.3 Usage and Technical Data
We automatically collect:
- Log data: IP addresses, HTTP method and path, response codes, timestamps
- Device and browser type, operating system
- Feature usage patterns and session duration
- Error reports and performance telemetry

### 2.4 Communication Data
If you contact us for support or via email, we retain the content of those communications.

---

## 3. How We Use Your Information

| Purpose | Legal Basis (GDPR Art. 6) |
|---|---|
| Providing and operating the Service | Performance of contract (Art. 6(1)(b)) |
| Authentication and account security | Legitimate interests (Art. 6(1)(f)) |
| Processing payments and issuing invoices | Legal obligation / contract (Art. 6(1)(b)(c)) |
| Generating AI-powered analytics from your queries | Performance of contract |
| Improving model accuracy and product quality (aggregated, de-identified) | Legitimate interests |
| Security monitoring, fraud prevention, rate limiting | Legitimate interests |
| Sending transactional emails (account creation, invoices, alerts) | Contract / legitimate interests |
| Sending product update or marketing emails | Consent (Art. 6(1)(a)) — opt-out at any time |
| Complying with legal obligations | Legal obligation (Art. 6(1)(c)) |

**Vietnam (Decree 13/2023):** Processing is conducted based on your consent and/or performance of a contract. Sensitive personal data categories defined under Article 9 of Decree 13/2023 are not intentionally collected unless explicitly disclosed and consented to.

---

## 4. Sharing and Disclosure

We do not sell personal data. We share data only as described below.

### 4.1 Service Sub-Processors
To operate the Service, we engage the following sub-processors who process personal data on our behalf:

| Sub-Processor | Role | Location | Privacy Reference |
|---|---|---|---|
| **OpenAI, LLC** | AI language model inference (query processing) | United States | [openai.com/policies/privacy-policy](https://openai.com/policies/privacy-policy) |
| **Supabase, Inc.** | Database hosting, authentication | United States | [supabase.com/privacy](https://supabase.com/privacy) |
| **Railway Corp.** | Application infrastructure hosting | United States | [railway.app/legal/privacy](https://railway.app/legal/privacy) |
| **Stripe, Inc.** | Payment processing | United States | [stripe.com/privacy](https://stripe.com/privacy) |
| **Upstash, Inc.** | Redis caching and rate-limit infrastructure | United States | [upstash.com/privacy](https://upstash.com/privacy) |

### 4.2 Legal Disclosure
We may disclose personal data to government authorities, regulators, or courts if required by applicable law or to protect the rights, property, or safety of The Geng, its users, or the public.

### 4.3 Business Transfers
In connection with a merger, acquisition, or sale of assets, personal data may be transferred to the successor entity, provided the successor upholds equivalent data protection commitments.

### 4.4 With Your Consent
We may share data with third parties for any other purpose with your explicit consent.

---

## 5. Data Retention

| Data Category | Retention Period |
|---|---|
| Account and profile data | Duration of account + 30-day grace period after deletion request, then permanently deleted |
| Query logs and AI interaction history | 90 days (minimum, configurable upward by organization admin) |
| Audit logs | 90 days minimum; organization admin may extend |
| Payment and billing records | 7 years (statutory accounting requirement) |
| Support communications | 3 years from last interaction |
| Technical / server logs | 30 days rolling |

After the applicable retention period, data is securely deleted or irreversibly anonymized.

---

## 6. International Data Transfers

The Geng is headquartered in Vietnam. Our sub-processors are primarily located in the United States. When personal data originating in the European Economic Area (EEA) or the United Kingdom is transferred to these processors, we rely on:

- **EU Standard Contractual Clauses (SCCs)** — Module 2 (Controller → Processor) or Module 3 (Processor → Sub-Processor), as applicable
- Adequacy decisions where available

For transfers from Vietnam, we comply with the international transfer requirements of Decree 13/2023, including ensuring an adequate level of protection in the recipient country.

---

## 7. Your Rights

### 7.1 GDPR Rights (EEA / UK users)
If you are located in the EEA or UK, you have the right to:
- **Access** — obtain a copy of your personal data
- **Rectification** — correct inaccurate or incomplete data
- **Erasure ("right to be forgotten")** — request deletion of your data
- **Restriction** — limit how we process your data
- **Data portability** — receive your data in a machine-readable format
- **Object** — object to processing based on legitimate interests or for direct marketing
- **Withdraw consent** — at any time, without affecting prior processing
- **Lodge a complaint** — with your local supervisory authority (e.g., your national DPA)

### 7.2 Vietnam Rights (Decree 13/2023)
Data subjects in Vietnam have the right to:
- Know what personal data is being processed
- Consent to or withdraw consent for processing
- Access and correct personal data
- Delete personal data
- Restrict processing in specified circumstances
- Receive personal data in a structured format
- Object to automated decision-making

### 7.3 Exercising Your Rights
Submit requests to [brian.nguyen@thegeng.com](mailto:brian.nguyen@thegeng.com). We will respond within **30 days** (GDPR) or within the timeframe required by applicable Vietnamese law. We may need to verify your identity before processing a request.

**For enterprise/organization accounts:** some rights (e.g., data export, deletion) may be exercised through your organization admin via the Service dashboard.

---

## 8. Security

We implement technical and organizational measures appropriate to the risk, including:

- **Encryption in transit:** TLS 1.2+ for all data in transit
- **Authentication:** JWT-based authentication with RS256/ES256 signature verification via Supabase JWKS; multi-factor authentication available for organization administrators
- **Access control:** Role-based access control; principle of least privilege
- **Rate limiting:** Redis-backed rate limiting to prevent abuse
- **PII masking:** Automatic masking of personal identifiers before AI processing
- **Audit logging:** Tamper-evident audit logs with configurable retention
- **Soft-delete with grace period:** Account deletion requests trigger a 30-day recovery window before permanent erasure
- **Vendor security reviews:** Sub-processors are evaluated for SOC 2 Type II, ISO 27001, or equivalent certifications

No system is completely secure. In the event of a personal data breach that is likely to result in high risk to individuals, we will notify affected parties and relevant authorities as required by law (within 72 hours under GDPR; within the period required under Vietnamese law).

---

## 9. Children's Privacy

The Service is not directed to individuals under the age of 18. We do not knowingly collect personal data from children. If you believe we have inadvertently collected data from a minor, please contact us immediately for deletion.

---

## 10. Cookies and Tracking

The Service uses essential cookies for session management and authentication. We do not use third-party advertising trackers. You may control cookies through your browser settings; disabling essential cookies may affect Service functionality.

---

## 11. Changes to This Policy

We may update this Policy from time to time. Material changes will be notified via email or in-app notice at least **14 days** before taking effect. Continued use of the Service after the effective date constitutes acceptance of the updated Policy.

---

## 12. Contact

For privacy-related inquiries, data subject requests, or to obtain our DPA:

**The Geng Co., Ltd.**  
Email: [brian.nguyen@thegeng.com](mailto:brian.nguyen@thegeng.com)  
Website: [https://orca.thegeng.com](https://orca.thegeng.com)
