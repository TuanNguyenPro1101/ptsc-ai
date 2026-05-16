# ORCA AI — UI Design Port Plan
## From `orca_new_UI.zip` prototype → `ptsc-chat-data/frontend/` production · May 2026

---

## Context

Designer đã giao bộ prototype `orca_new_UI.zip` (27 files, 807 KB) với:
- 5 JSX prototypes (`landing.jsx`, `onboarding.jsx`, `app.jsx`, `app-b.jsx`, `tweaks-panel.jsx`)
- 2 CSS files (`styles.css` + `styles-ext.css`) chứa **104+ design tokens**
- `data.js` mock data theo `QueryResponse` shape
- 8 reference components trong `ref/` (BYTE-IDENTICAL với production hiện tại — chỉ là snapshot, không phải file mới)
- 8 screenshots variants trong `screens/`
- 2 HTML entry (`ORCA Prototype.html`, `ORCA Responsive Preview.html`)

**Stack mismatch:** prototype dùng React 18 UMD + Babel standalone + vanilla CSS; production là Vite + TypeScript + Tailwind. **Không drop-in được** — phải port từng phần.

**Brand decision đã LOCKED:** ORCA Navy palette là default chính thức. Alternates (`deep-ocean`, `mineral`) là designer exploration, **không port vào production**.

**Dependent sprints:** Plan này feeds vào [04-execution-todos.md §Part E](04-execution-todos.md):
- S8 template preview modal — visual spec từ `onboarding.jsx:242` `StepTemplate`
- S12 public signup page — full source spec từ `landing.jsx`
- S13 upload polish — refine từ `onboarding.jsx:281` `StepUpload`
- F1/F2 wizard refactor — `onboarding.jsx` propose 7 steps vs current 6 steps trong `WorkspaceSetupPanel.tsx` (cần PM align)

---

## Source → Target file mapping

| Prototype source | Target in production | Action | Notes |
|---|---|---|---|
| `styles.css` (1509 dòng, 104 tokens) | `frontend/tailwind.config.js` + `frontend/src/index.css` | Extract tokens | Phase 1 — foundation |
| `styles-ext.css` (1637 dòng) | `frontend/src/index.css` (utility classes) | Extract patterns | Phase 1 — utilities |
| `logo-orca.jpg` | `frontend/public/logo-orca.jpg` | Copy | Already in zip; replace existing `logo-ptsc.jpg` |
| `landing.jsx` `TopNav` (lines 9–39) | `frontend/src/components/marketing/TopNav.tsx` | Port + add type | New component |
| `landing.jsx` `HeroDemo` (lines 41–112) | `frontend/src/components/marketing/HeroAnimation.tsx` | Port | Animated demo card cho hero |
| `landing.jsx` `LandingPage` (lines 114–512) | `frontend/src/pages/LandingPage.tsx` | Port full | 6 sections: Hero/Logos/Product/Industries/Trust/Pricing |
| `onboarding.jsx` `OnboardingWizard` (lines 524–569) | Refactor `frontend/src/components/WorkspaceSetupPanel.tsx` | **PM decision needed** | 7 steps vs current 6 steps |
| `onboarding.jsx` `OnboardingSide` (lines 27–55) | New `frontend/src/components/WizardSidebar.tsx` | Port | Steps progress sidebar |
| `onboarding.jsx` step components (lines 56–523) | Refactor existing wizard logic | Apply visual polish | Logic-wise đã có; chỉ cần style alignment |
| `app.jsx` `LeftRail` (lines 53–75) | Possibly refactor existing nav | **Defer** | Current nav OK; designer's chỉ là design polish |
| `app.jsx` `WelcomeView` (lines 335–390) | `frontend/src/components/WelcomeView.tsx` | Port | New component for empty chat state |
| `app.jsx` `AnswerHeader/Summary/KpiStrip/ChartPanel/TablePanel/SourcesPanel/ActionsPanel/TransparencyPanel` | Apply tokens to existing `MessageBubble.tsx`, `ChartView.tsx`, `TableView.tsx`, `RagAnswerCard.tsx`, `InsightView.tsx` | Visual polish only | Logic in current components đã đủ; chỉ cần restyle |
| `app-b.jsx` (variant) | — | **Skip** | Designer exploration — không trong scope |
| `tweaks-panel.jsx` | — | **Skip** | Designer-only tool |
| `data.js` | — | **Skip** | Production gọi real API qua `frontend/src/api.ts` |
| `ref/*.tsx` (8 files) | — | **Do NOT copy** | Là snapshot của production hiện tại — overwrite sẽ revert dev work |
| `screens/*.png` (8 ảnh) | `docs/design-spec/screens/` | Copy as design reference | Future onboarding cho new designers/devs |
| `ORCA Prototype.html` | — | **Keep in zip for review** | Open-in-browser to compare visual fidelity |

---

## Phase 1 — Design system extraction (1 day)

**Goal:** Extract tokens từ `styles.css` vào Tailwind config + index.css. Foundation cho mọi port sau.

### P1.1 — Extract palette + typography tokens vào `tailwind.config.js`
**Effort:** 0.5 day **Depends on:** —

Acceptance criteria
- [ ] `tailwind.config.js` extended với theme.colors:
  - `canvas: '#f3efe7'`, `paper: '#ffffff'`, `paper-soft: '#faf7f1'`
  - `rail: '#0c1e33'`, `rail-soft: '#0f2540'`
  - `ink: '#0c1a2c'`, `ink-mid: '#3a4a60'`, `ink-soft: '#6c7a8a'`, `ink-faint: '#98a5b4'`
  - `line: '#e3dccf'`, `line-soft: '#edeadf'`, `line-strong: '#c9bfac'`
  - **Brand accent:** `orca-amber: '#f2c14e'`, `orca-amber-ink: '#3a2a05'`
  - **Semantic:** `cyan: '#0b8da8'` + `cyan-soft: '#cfe9ef'`, `emerald: '#0f8a5b'` + `emerald-soft: '#d3ebdd'`, `coral: '#c44a3f'` + `coral-soft: '#f4d6cd'`, `violet: '#6857c0'` + `violet-soft: '#e0dcf4'`
  - **Data viz scale:** `viz-1` through `viz-6` (#0c1e33 / #0b8da8 / #0f8a5b / #c08a2a / #c44a3f / #6857c0)
- [ ] **Skip dark mode wiring** (per UI-7): include color tokens in config but do NOT add `dark:` variants to components or wire `prefers-color-scheme`
- [ ] `tailwind.config.js` extended với `theme.fontFamily`:
  - `sans: ['Manrope', 'ui-sans-serif', 'system-ui', 'sans-serif']`
  - `serif: ['Newsreader', 'Source Serif Pro', 'IBM Plex Serif', 'serif']`
  - `mono: ['JetBrains Mono', 'ui-monospace', 'SF Mono', 'monospace']`
- [ ] `theme.borderRadius`: `xs: '4px'`, `sm: '6px'`, `md: '10px'`, `lg: '14px'`, `pill: '999px'`
- [ ] `theme.boxShadow`: `card: '0 1px 0 rgba(12,26,44,0.04), 0 8px 24px -18px rgba(12,26,44,0.25)'`, `panel: '0 1px 0 rgba(12,26,44,0.04), 0 24px 48px -36px rgba(12,26,44,0.35)'`
- [ ] Existing components không bị broken (verify với `npm run build` + visual smoke test)

How-to
1. Open `frontend/tailwind.config.js`
2. Add color extensions under `theme.extend.colors`
3. Add fontFamily extensions
4. Add borderRadius + boxShadow
5. Verify: `npm run build` succeeds
6. Spot-check current pages render unchanged (existing classes like `bg-white`, `text-gray-900` still work — we're only ADDING, not overriding)

### P1.2 — Add Google Fonts + base typography
**Effort:** 0.25 day **Depends on:** P1.1

Acceptance criteria
- [ ] `frontend/index.html` `<head>` includes Google Fonts preconnect + stylesheet:
  ```
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;1,6..72,400&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
  ```
- [ ] `frontend/src/index.css` (or new `theme.css`) sets base body font: `font-family: var(--f-sans)` (or Tailwind `font-sans`)
- [ ] `body { background: #f3efe7; color: #0c1a2c; }` → matches canvas/ink tokens

How-to
1. Edit `frontend/index.html` — add preconnect + stylesheet links
2. Optionally use `next/font` style local hosting later for performance (post-MVP)

### P1.3 — Logo replacement
**Effort:** 0.25 day **Depends on:** —

Acceptance criteria
- [x] `frontend/public/logo-orca.jpg` exists (copy from zip)
- [x] Existing references to `logo-ptsc.jpg` updated to `logo-orca.jpg` in components (grep first)
- [x] Favicon updated nếu cần (32×32 PNG version of logo)

How-to
1. `cp /tmp/orca_ui_check/logo-orca.jpg frontend/public/logo-orca.jpg`
2. `grep -rn "logo-ptsc" frontend/src/` → update all references
3. Browser test: refresh page, see new logo

---

## Phase 2 — Landing page (Sprint S12, 2 days)

**Goal:** Port toàn bộ landing page từ `landing.jsx` sang Vite/TS production. Đây là task S12 trong [04-execution-todos.md Part E](04-execution-todos.md).

### P2.1 — TopNav component
**Effort:** 0.5 day **Depends on:** P1

Acceptance criteria
- [ ] New file `frontend/src/components/marketing/TopNav.tsx` (~80 LOC)
- [ ] Props: `{ lang: 'vi' | 'en', setLang, onSignIn, onCta, transparent? }`
- [ ] Layout: brand mark left + nav links center + lang toggle + Sign in + CTA "Bắt đầu" right
- [ ] Nav links: Sản phẩm / Ngành / Minh bạch / Giá / Tài liệu (with EN translations)
- [ ] WCAG: keyboard navigable, aria-current on active lang button
- [ ] Sticky on scroll (or transparent when at top + solid when scrolled)

### P2.2 — HeroAnimation (animated demo card) + static fallback
**Effort:** 0.5 day **Depends on:** P1

Acceptance criteria (per UI-6)
- [x] New file `frontend/src/components/marketing/HeroAnimation.tsx` (~120 LOC) — animated version for desktop
- [x] New file `frontend/src/components/marketing/HeroStatic.tsx` (~30 LOC) — single static screenshot for mobile + reduced-motion users
- [x] Animated version: mock chat conversation user question → ORCA processing → answer with mini chart, auto-cycles 2–3 demo scenarios via `setInterval`
- [x] Mock data hardcoded inline (don't fetch real API on landing)
- [x] Parent `LandingPage` selects: `useMediaQuery('(min-width: 640px) and (prefers-reduced-motion: no-preference)')` → animated, else static
- [x] Static screenshot stored at `frontend/public/hero-demo-static.png` (export from prototype)

### P2.3 — LandingPage with 6 sections
**Effort:** 1 day **Depends on:** P2.1, P2.2

Acceptance criteria
- [ ] New file `frontend/src/pages/LandingPage.tsx` (~400 LOC, may split sub-sections)
- [ ] **Section 1 — Hero** (`#hero`): eyebrow chip + headline + sub + CTA "Bắt đầu thử nghiệm 14 ngày" + "Xem demo" + meta line ("không cần thẻ tín dụng · cài trong 2 phút") + HeroAnimation right side
- [ ] **Section 2 — Logos** (no anchor): "Tin cậy bởi đội F&A và Vận hành tại" + logos row (PTSC, Luxta, ...placeholder cho 5 customers Phase 0)
- [ ] **Section 3 — Product** (`#product`): 4 feature cards (Vietnamese NLP / Hybrid SQL+RAG / Schema validation / Feedback loop)
- [ ] **Section 4 — Industries** (`#industries`): 4 industry cards (Heavy Industry / Commerce / Real Estate / Financial). **Financial card** displays "⚠ Regulated — Contact sales for production use" badge (per UI-5). Click → modal with contact info: <br>• Email: `brian.nguyen@thegeng.com` <br>• Phone: `+84 347 670 303`
- [ ] **Section 2 — Logos** uses 5 placeholder grayscale silhouette logos labeled "Customer logo · coming soon" (per UI-3 — no real customer logos until permission granted)
- [ ] **Section 5 — Trust** (`#trust`): security & compliance bullets (NĐ13, encryption at rest, audit log, PII masking) + link to `/security`
- [ ] **Section 6 — Pricing** (`#pricing`): 3-tier cards mini → CTA "Xem chi tiết" → `/pricing`
- [ ] All anchors smooth-scroll on TopNav click
- [ ] Lighthouse Performance ≥85 (mobile), Accessibility ≥95
- [x] OG meta tags via React Helmet (implemented directly in index.html)
- [ ] Responsive breakpoints: mobile <640px / tablet 640–1024 / desktop >1024px
- [ ] Routing: **`/` (vi default), `/en/` prefix on same domain for EN** (per UI-8). Each page has `<link rel="alternate" hreflang="vi" href="<domain>/...">` + `<link rel="alternate" hreflang="en" href="<domain>/en/...">` + canonical URL
- [x] HeroAnimation respects UI-6: render `<HeroAnimation />` on desktop ≥640px; render static `<HeroStatic />` (PNG/SVG screenshot) on mobile <640px. Both wrapped with `prefers-reduced-motion: reduce` fallback to static globally

How-to
1. Create folder `frontend/src/pages/`, `frontend/src/components/marketing/`
2. Update `App.tsx` routing: add public `/` route accessible without auth
3. Reference `landing.jsx` lines 114–512 for content + structure
4. Copy hero copy verbatim (PM-approved) — change later via i18n
5. Use Tailwind classes; avoid inline styles
6. Test: `npm run dev` → `localhost:5173/` shows landing without login

---

## Phase 3 — Onboarding wizard alignment (2 days)

**Goal:** Reconcile designer's 7-step flow với current 6-step `WorkspaceSetupPanel.tsx`. Đây là tradeoff UX — needs PM align trước khi code.

### P3.0 — UX flow LOCKED at 7 steps (UI-1 resolved)

Per UI-1 decision (Locked Decisions table above), wizard ships **7 steps**:

1. Tài khoản (Email & mật khẩu)
2. Tổ chức (Tên công ty, quy mô)
3. Gói dịch vụ (14 ngày dùng thử)
4. Template ngành (KPI + tài liệu)
5. Upload dữ liệu (Excel hoặc sample)
6. Tùy chỉnh KPI (Override definitions)
7. Câu hỏi đầu tiên (Try ORCA live)

Current `WorkspaceSetupPanel.tsx` has fewer steps (likely 5–6 — devs need to verify exact count). Refactor to 7 per P3.1.

### P3.1 — Refactor `WorkspaceSetupPanel.tsx` to 7-step
**Effort:** 1 day **Depends on:** P3.0 (decision A)

Acceptance criteria
- [x] Wizard supports 7 ordered steps (sidebar + step content area)
- [x] Progress sidebar (left) shows steps with completed/active/pending state
- [x] Step content area (right) renders appropriate step component
- [x] Back/Next buttons
- [ ] URL deep-linking (`/dashboard/onboarding?step=4`) — deferred post-launch
- [ ] State persisted to backend `org.onboarding_progress` — deferred post-launch

### P3.2 — `WizardSidebar` component
**Effort:** 0.5 day **Depends on:** P3.1

Acceptance criteria
- [x] New file `frontend/src/components/WizardSidebar.tsx` (~70 LOC)
- [x] Props: `{ steps: { name, sub }[], activeIndex, completedIndices }`
- [x] Visual: brand mark top, step list with check icon for completed, dot for active, faded text for pending
- [x] Reusable for any wizard (not onboarding-only)

### P3.3 — Apply visual tokens to existing step components
**Effort:** 0.5 day **Depends on:** P1, P3.1

Acceptance criteria
- [ ] Each of 7 step components in `WorkspaceSetupPanel.tsx` (or split files) uses new design tokens (canvas, ink, line, orca-amber)
- [ ] Matches visual fidelity of `onboarding.jsx` lines 56–523 (StepAccount, StepOrg, StepPlan, StepTemplate, StepUpload, StepCustomize, StepFirstQuery)
- [ ] No regression in functionality

How-to
1. Open prototype HTML in browser, navigate each step via TweaksPanel
2. Take screenshot of each step
3. Compare to current step in `WorkspaceSetupPanel.tsx` side-by-side
4. Apply Tailwind classes matching design

---

## Phase 4 — Workspace shell polish (Optional, 1 day, defer to post-launch)

**Goal:** Apply design tokens to existing chat + result components để consistent visual với landing/onboarding. Không thêm logic mới — chỉ restyle.

### P4.1 — WelcomeView component (chat empty state)
**Effort:** 0.5 day **Depends on:** P1

Acceptance criteria
- [ ] New file `frontend/src/components/WelcomeView.tsx` (~100 LOC)
- [ ] Renders when chat has 0 messages — shows: brand mark, suggested questions từ template, "Hỏi ORCA điều gì?" prompt
- [ ] Reference: `app.jsx` lines 335–390 `WelcomeView`
- [ ] Integrated vào main chat panel sau khi user complete onboarding step 7

### P4.2 — Polish existing components với design tokens
**Effort:** 0.5 day **Depends on:** P1

Acceptance criteria
- [ ] `MessageBubble.tsx` — apply `bg-paper-soft`, `border-line`, `text-ink-mid` for meta
- [ ] `ChartView.tsx` — use viz palette (`viz-1` through `viz-6`) for series colors
- [ ] `TableView.tsx` — `border-line-soft` for rows, `bg-paper` for header
- [ ] `RagAnswerCard.tsx` — `bg-paper`, `shadow-card`, citation links use `text-cyan`
- [ ] `InsightView.tsx` — narrative text `font-serif text-ink`
- [ ] No logic changes — only className/style updates
- [ ] Manual visual diff vs `app.jsx` panels (AnswerHeader, KpiStrip, ChartPanel, TablePanel, SourcesPanel)

---

## Effort summary

| Phase | Tasks | Effort | Sprint mapping |
|---|---|---|---|
| Phase 1 | Design system extraction | 1 day | Foundation — do first |
| Phase 2 | Landing page | 2 days | **Sprint S12** in Part E |
| Phase 3 | Onboarding wizard | 2 days | **Sprint S8/S9 + F1/F2 polish** in Part E (also covers F2.3/F2.4) |
| Phase 4 | Workspace polish | 1 day | **Defer to post-launch** (Sprint Phase 4 — Tuần 7–8) |
| **Total** | | **6 days engineering** | |

**Critical sequencing:** Phase 1 must finish before Phase 2/3/4 (other phases depend on tokens existing).

---

## Locked decisions (PM-approved 2026-05-16)

All 8 UX/branding decisions are now locked. Implement per resolution column below; do NOT re-debate during port unless customer feedback explicitly requires re-opening.

| # | Decision | **Resolution** | Rationale |
|---|---|---|---|
| **UI-1** | Onboarding step count | **7 steps** (designer) | SaaS onboarding research (Linear, Notion, Stripe ship 6–8 steps). Each step <30s = optimal. Designer's split (Account vs Org as separate steps) reflects different mental models — user identity vs company setup. Step 7 "First question" isolated → guarantees AHA moment, không skip được. |
| **UI-2** | Hero copy (VN + EN) | **Use designer draft** in `landing.jsx` lines 114–155 verbatim | Designer aligned với brand voice; Marketing có thể iterate post-launch via i18n keys without re-deploy. |
| **UI-3** | Logo customer row | **All placeholder** (5 grayscale silhouette logos labeled "Customer logo · coming soon") | Avoids legal exposure (no customer permission yet for PTSC/Luxta); placeholder signals "early stage" honestly without faking social proof. Replace incrementally as customers grant permission. |
| **UI-4** | Trust section bullets | **NĐ13 + encryption at rest + audit log + PII masking** + link to `/security` page | Matches what's actually shipped (C7.* compliance baseline done per audit); avoid claiming SOC2 (deferred to D6). |
| **UI-5** | Financial "Contact sales" badge | **Yes — show badge + contact-sales modal**. Modal contact info: <br>`brian.nguyen@thegeng.com` · `+84 347 670 303` | Per [03-industry-templates-catalog.md](03-industry-templates-catalog.md) routing. Direct PM contact (no support queue yet) — appropriate for first 20 enterprise inquiries. |
| **UI-6** | Mobile HeroDemo | **Static screenshot on mobile <640px**; animated only on desktop. Respect `prefers-reduced-motion` everywhere. | VN mobile market = many Xiaomi/Realme/Oppo mid-tier devices → animation jank risk. Static = instant LCP, zero jank, WCAG 2.3.3 (animation from interactions) compliant. Animation on desktop preserves "wow" for sales screen-share demos. |
| **UI-7** | Dark mode | **Defer to post-launch** (after 100+ paying customers). Ship light-only. Palette tokens for dark exist but không wire `prefers-color-scheme` Day 1. | B2B SaaS norm: Notion shipped after 4 yrs, Salesforce never, Slack 5 yrs. VN office users rarely request. Doubles UI test surface (every component needs both modes verified). Revisit when growth demands or top-3 customer requests. |
| **UI-8** | Locale routing | **`/en/` prefix on single domain** (`<domain>/`, `<domain>/en/`, `<domain>/en/pricing`...). Hreflang tags + canonical URLs per page. | Simpler infra cho VN-first product (1 Vercel project, 1 SSL, 1 analytics). SEO-equivalent to subdomain per Google. Migration to subdomain easy nếu cần region-specific later. Avoid cookie-only locale (bad for sharing/SEO). |

---

## Verification checklist

After each phase, verify:

```bash
cd ptsc-chat-data/frontend

# Build still passes
npm run build

# Type check clean
npm run typecheck  # (or whatever existing script)

# Lint clean
npm run lint

# Existing tests pass
npm run test:run

# Visual smoke
npm run dev
# Open localhost:5173
# Navigate: /, /signup, /pricing, /dashboard/onboarding (each step)
# Compare side-by-side with /tmp/orca_ui_check/ORCA Prototype.html
```

For each component port:
- [ ] Visual diff vs prototype (open both in browser side-by-side)
- [ ] Mobile responsive (Chrome DevTools 375×667 + 414×896)
- [ ] Keyboard navigation (Tab through all interactive elements)
- [ ] Color contrast (WCAG AA: 4.5:1 for body text, 3:1 for large text) — use axe DevTools

---

## What NOT to do

1. **Don't copy `ref/*.tsx`** vào `frontend/src/components/` — `ref/MessageBubble.tsx` là byte-identical với production hiện tại; overwrite sẽ revert dev work (nguy cơ mất logic).
2. **Don't extract `app-b.jsx`** — chỉ là designer's variant exploration.
3. **Don't port `tweaks-panel.jsx`** — designer's dev tool, không phải production feature.
4. **Don't load `data.js` mock data** vào production — gọi real API qua existing `frontend/src/api.ts`.
5. **Don't enable dark mode + 3 palette switching** mặc dù prototype có — chỉ ship `orca-navy` light mode để giảm test surface (UI-7 default).
6. **Don't change brand colors mid-port** — palette đã LOCKED. Nếu PM đổi sau, làm change theo branch riêng.

---

## Quick links

- Prototype zip (extract để xem): `/Users/zik/Library/Mobile Documents/com~apple~CloudDocs/[local] ORCA AI/orca_new_UI.zip`
- Active sprint: [04-execution-todos.md §Part E](04-execution-todos.md)
- Source-of-truth strategy: [Commercialization Strategy.md](Commercialization%20Strategy.md)
- Industry template content (referenced in P2.3 industry section): [03-industry-templates-catalog.md](03-industry-templates-catalog.md)

---

## Note

Plan này **không bao gồm** việc setup Next.js. Phase 2 + 3 ship trên existing Vite app per Sprint S12 decision. Khi cần SEO mạnh hơn (post-launch, sau 30+ paying customers), revisit C6 Next.js migration trong full plan.
