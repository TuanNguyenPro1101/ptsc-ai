# ORCA Public Fast Track - UI Scope Freeze Report

Ngày: 2026-05-17
Domain public: `orca.thegeng.com`
Mục tiêu: chuẩn bị public Fast Track với UI v1 đủ sạch, đủ tin cậy, đủ nhẹ để mở demo/lead-gen công khai.

## 1. Kết luận PM

Khuyến nghị freeze UI scope v1 cho public Fast Track.

Từ thời điểm này đến lúc public, chỉ nên nhận:
- Bug/blocker ảnh hưởng truy cập public, query demo, onboarding, pricing, legal, mobile layout.
- Copy fix nhỏ nếu làm giảm rủi ro claim sai.
- Asset/SEO metadata fix nếu phục vụ chia sẻ domain public.

Không nên nhận thêm feature UI mới trong đợt Fast Track, vì phần public funnel và app shell đã đủ cho mục tiêu mở demo nhanh. Các hạng mục security/env/API key hardening được PM chủ động defer và không nằm trong scope UI freeze này.

## 2. Scope Đã Hoàn Tất

### Public Website

- Port định hướng UI từ designer package `orca_new_UI.zip` vào frontend hiện tại theo hướng ORCA generic, không còn phụ thuộc PTSC như brand chính.
- Landing page đã có hero, trust bar, feature/role/use-case sections, pricing anchor, FAQ và CTA public.
- Public routes đã có SEO metadata/canonical/hreflang cho domain `orca.thegeng.com`.
- Pricing route/direct anchor đã được kiểm tra lại để không bị nav che section khi truy cập trực tiếp.
- Legal/info pages đã có tone production-safe hơn, tránh cảm giác "pre-launch incomplete".
- Footer và nav đã loại bỏ các link chết/không phù hợp cho public v1.

### Mobile UX

- Hero mobile đã gọn hơn, CTA không chiếm quá nhiều chiều cao viewport.
- Pricing/security/public sections đã qua visual QA trên mobile emulation.
- Body không còn khóa overflow ở mức HTML, giảm rủi ro scroll/focus issue trên mobile.
- Mobile nav copy được localize và nhất quán hơn.

### App Shell / Product Experience

- App shell đã được tách lazy load để landing không kéo toàn bộ analytics app ngay từ lần tải đầu.
- Result panel, table, chart, wizard/sidebar, message bubble được align lại theo ORCA visual tokens.
- Chart/table palette chuyển sang hệ màu ORCA, giảm cảm giác prototype rời rạc.
- CSV export filename đổi về generic `orca-data.csv`.
- Workspace setup/onboarding giữ đủ 7 bước cần thiết cho public onboarding.

### Assets / Brand

- Thay logo public cũ dung lượng lớn bằng asset tối ưu:
  - `/assets/logo-orca-512.png`
  - `/assets/orca-og.png`
- Open Graph image và app icon đã trỏ về asset ORCA mới.
- Không dùng logo/customer claim chưa có quyền xác thực cho public v1.

### Performance / Bundle

- App analytics shell đã lazy split khỏi public entry.
- Landing/public entry nhẹ hơn đáng kể so với trước khi tách shell.
- Còn warning bundle `vendor-recharts` > 500 KB, nhưng nằm ở đường app/result chart lazy path, không còn là blocker cho public landing Fast Track.

## 3. Scope Cố Ý Không Làm Trong V1

- Security/env/API key hardening: PM defer.
- SOC 2, ISO, real customer logo, customer count, revenue claim: chưa dùng vì chưa đủ bằng chứng public-safe.
- Dark mode/full theme system: không cần cho Fast Track.
- Designer-only utilities như tweaks panel/prototype data snapshot: không port vì không phục vụ runtime product.
- Overwrite reference screenshot/baseline chính thức: chưa làm, vì đợt này ưu tiên audit và visual QA thủ công.
- Recharts deep optimization: để sau public nếu cần cải thiện app-runtime bundle.

## 4. Verification Gate

Frontend:
- `npm run build`: pass.
- `npm run test:run`: pass, 60 tests.
- `git diff --check -- ptsc-chat-data/frontend`: pass.
- Visual QA bằng Chrome/CDP screenshots:
  - Landing mobile.
  - Pricing mobile.
  - Security mobile.
  - Pricing desktop direct route.

Backend/demo regression liên quan public Fast Track:
- `.venv/bin/python scripts/verify_demo_9q_local.py`: pass, 9/9.
- `.venv/bin/python -m pytest tests/backend -q`: pass, 696 passed, 23 skipped.

Ghi chú:
- Browser in-app plugin không expose đủ tool trong phiên làm việc, nên visual QA được thực hiện bằng Chrome headless/CDP. Screenshot tạm nằm tại `/tmp/orca-visual-qa`.
- Các warning backend hiện là deprecation/library warnings, không phải lỗi regression.

## 5. Quyết Định Cần Giữ

- Domain canonical public là `https://orca.thegeng.com`.
- UI v1 chuyển sang ORCA generic, không còn dùng PTSC như customer-facing primary brand.
- Public claims chỉ dùng các claim an toàn ở mức product capability/compliance posture; không dùng chứng nhận hoặc khách hàng chưa xác thực.
- Từ sau freeze, mọi thay đổi UI nên được phân loại rõ: blocker, copy-risk fix, hoặc post-Fast-Track backlog.

## 6. Backlog Sau Public Fast Track

- Hoàn tất security/env/API key hardening theo guide riêng khi PM mở lại scope.
- Làm visual regression baseline chính thức cho landing/pricing/app shell.
- Tối ưu sâu `vendor-recharts` nếu app analytics load trở thành vấn đề thực tế.
- Bổ sung production analytics/lead tracking sau khi domain public ổn định.
- Chuẩn hóa brand kit ORCA nếu designer tiếp tục cung cấp component spec mới.

## 7. QA Release Validation - 2026-05-17

### QA Kết Luận

Trạng thái QA UI scope: **Conditional pass, cần xử lý/accept 2 release risk trước public**.

Public marketing funnel đã render được trên production build/preview, routes public trả 200, SEO canonical cho landing/pricing/security/terms đúng domain `orca.thegeng.com`. Tuy nhiên mobile landing/pricing còn horizontal scroll và app shell cần xác nhận deployment `/api` proxy hoặc API base behavior trước khi public demo thật.

### Môi Trường Kiểm Thử

- Build: `npm run build`.
- Server: `npm run preview -- --host 127.0.0.1 --port 4173`.
- Browser QA: Chrome headless/CDP.
- Screenshot evidence:
  - `/tmp/orca-ui-qa-20260517-cdp/landing-mobile.png`
  - `/tmp/orca-ui-qa-20260517-cdp/landing-desktop.png`
  - `/tmp/orca-ui-qa-20260517-cdp/pricing-mobile.png`
  - `/tmp/orca-ui-qa-20260517-cdp/pricing-desktop.png`
  - `/tmp/orca-ui-qa-20260517-cdp/security-mobile.png`
  - `/tmp/orca-ui-qa-20260517-cdp/terms-mobile.png`
  - `/tmp/orca-ui-qa-20260517-cdp/signup-mobile.png`
  - `/tmp/orca-ui-qa-20260517-cdp/app-desktop.png`
  - `/tmp/orca-ui-qa-20260517-cdp/security-mobile-menu-open.png`

### Test Matrix

| Area | Result | Evidence / Notes |
| --- | --- | --- |
| Build production | PASS | `npm run build` pass. Warning `vendor-recharts` > 500 KB vẫn còn, đã ghi nhận non-blocker vì chart path lazy. |
| Public route smoke | PASS | `/`, `/pricing`, `/security`, `/privacy`, `/terms`, `/legal/privacy`, `/legal/terms`, `/legal/dpa`, `/signup`, `/app` trả HTTP 200 trên preview. |
| Public assets | PASS | `/assets/logo-orca-512.png` và `/assets/orca-og.png` trả HTTP 200. |
| SEO canonical public pages | PASS | Landing/pricing/security/terms trỏ đúng `https://orca.thegeng.com`. |
| Landing desktop | PASS | Render ổn ở 1440px, không horizontal overflow. |
| Landing mobile | RISK | Render hero/CTA ổn, nhưng document có horizontal scroll do section SQL trust block. |
| Pricing direct route | RISK | Scroll đến pricing section hoạt động, nhưng kế thừa horizontal scroll mobile từ landing page. |
| Security mobile | PASS | Layout sạch, menu mobile mở/đóng được, không overflow. |
| Terms mobile | PASS | Layout sạch, legal summary đọc được, không overflow. |
| Signup mobile | PASS/RISK | Form render tốt; thiếu canonical/OG riêng cho route signup. |
| App shell desktop | RISK | UI shell render, nhưng preview báo `Not Found` do `/api` không có backend/proxy trong môi trường preview. |
| Mobile nav | PASS/RISK | Menu mobile hiển thị đủ Product/Industries/Trust/Pricing/Security/Login/Try; chưa có language toggle trên mobile. |
| Copy claim scan | RISK | Marketing không còn PTSC visible, nhưng logo placeholder và một số legal doc vẫn cần copy/legal review trước public. |

### Findings

#### QA-UI-001 - P1 - Mobile horizontal scroll trên landing/pricing

Quan sát:
- Ở viewport mobile 390px, `document.body.scrollWidth` khoảng 488px.
- Nguồn overflow nằm ở section `MINH BẠCH HOÀN TOÀN`, cụ thể block SQL/pre trong grid trust.
- Screenshot CSS viewport 390px có horizontal scrollbar ở đáy trang.

Impact:
- Làm UI public mất độ polished trên mobile.
- Có thể gây crop hero/CTA hoặc cảm giác trang bị lệch khi user vô tình pan ngang.

Khuyến nghị:
- Fix trước public hoặc accept rất có chủ đích.
- Hướng fix: giới hạn `pre`/SQL container bằng `max-w-full min-w-0 overflow-x-auto`, đảm bảo parent grid không làm tăng document width, và kiểm lại `documentElement.scrollWidth <= innerWidth` ở 375/390px.

#### QA-DEPLOY-001 - P1 - App shell cần xác nhận `/api` proxy trước public

Quan sát:
- Trên Vite preview thuần, `/app` render app shell nhưng xuất hiện alert `Not Found`.
- Nguyên nhân là frontend gọi `/api` trước; nếu `/api` trả 404 từ static frontend host, request không fallback sang candidate API khác.
- Repo có `scripts/serve_public_demo.py` hỗ trợ proxy `/api` sang backend, nhưng preview/nginx frontend standalone không proxy API.

Impact:
- Nếu `orca.thegeng.com` deploy frontend và backend khác origin mà không reverse proxy `/api`, demo app có thể không dùng được.

Khuyến nghị:
- Trước public, PM/dev phải chọn một trong hai hướng:
  - Deploy cùng origin và reverse proxy `https://orca.thegeng.com/api/*` sang backend.
  - Hoặc sửa API candidate order/fallback để `VITE_API_BASE_URL` được ưu tiên và tiếp tục thử khi `/api` trả 404.

Ghi chú:
- Integrated backend smoke chưa chạy được vì backend local yêu cầu `OPENAI_API_KEY`; hạng mục env/API key đang được PM defer.

#### QA-CONTENT-001 - P2 - Logo strip placeholder tạo cảm giác chưa production

Quan sát:
- Landing hiển thị headline “Tin cậy bởi đội F&A và Vận hành tại” nhưng bên dưới là `Customer logo · coming soon`.

Impact:
- Không sai về pháp lý vì không claim khách hàng thật, nhưng gây cảm giác landing chưa hoàn thiện.

Khuyến nghị:
- Trước public nên đổi section này sang positioning không cần logo, ví dụ “Thiết kế cho đội F&A và Vận hành”, hoặc ẩn logo strip đến khi có logo thật.

#### QA-SEO-001 - P2 - Signup/app chưa có canonical/OG route-specific

Quan sát:
- `/signup` và `/app` dùng default metadata, không có canonical/OG absolute route-specific.
- Public pages chính đã pass.

Impact:
- Không chặn public nếu không index app/signup, nhưng signup là funnel route nên nên có metadata sạch.

Khuyến nghị:
- Thêm SEO metadata cho `/signup`; cân nhắc `noindex` hoặc metadata riêng cho `/app`.

#### QA-COPY-001 - P2 - Legal docs còn nhắc SOC 2/ISO trong ngữ cảnh public

Quan sát:
- Marketing UI không claim SOC 2/ISO.
- Public legal markdown vẫn có các dòng nhắc `SOC 2 Type II`, `ISO 27001` ở privacy/DPA trong ngữ cảnh vendor/sub-processor hoặc “where available”.

Impact:
- Có thể chấp nhận nếu đây là wording pháp lý có kiểm soát, nhưng nên review trước public để tránh bị hiểu là ORCA đã có chứng nhận.

Khuyến nghị:
- Legal/copy review trước public. Nếu chưa có chứng nhận, wording nên rõ là “where available from subprocessors” hoặc loại bỏ khỏi public legal v1.

#### QA-UX-001 - P2 - Mobile nav chưa có language toggle

Quan sát:
- Desktop nav có VI/EN toggle.
- Mobile menu không có VI/EN toggle.

Impact:
- Không chặn bản tiếng Việt, nhưng nếu public bilingual thì mobile user không chuyển ngôn ngữ được từ nav.

Khuyến nghị:
- Thêm VI/EN toggle vào mobile menu hoặc defer nếu Fast Track public chỉ nhắm tiếng Việt.

#### QA-TECH-001 - P3 - Generic cleanup chưa hoàn toàn ở frontend config/header

Quan sát:
- Code frontend còn `VITE_PTSC_*` và `X-PTSC-*` headers trong `src/api.ts`.
- Không visible trong public UI.

Impact:
- Không chặn UI public, nhưng chưa đồng bộ hoàn toàn với hướng ORCA generic/scale fast track.

Khuyến nghị:
- Đưa vào backend/API naming cleanup sau public hoặc cùng workstream security/env khi PM mở lại.

### QA Sign-Off Đề Xuất

PM nên quyết định:
- **Fix trước public:** QA-UI-001 và QA-DEPLOY-001.
- **Có thể accept/defer:** QA-CONTENT-001, QA-SEO-001, QA-COPY-001, QA-UX-001, QA-TECH-001.
- **Không mở thêm feature UI mới** cho đến khi hai P1 trên được xử lý hoặc được risk-accepted bằng văn bản.

## 8. QA Follow-Up Fixes - 2026-05-17

### PM / Dev Decisions Captured

- QA-DEPLOY-001: **Option B accepted**.
  - Frontend: `orca.thegeng.com` on Vercel.
  - Backend: `api.orca.thegeng.com` on Railway.
  - Required Vercel env: `VITE_API_BASE_URL=https://api.orca.thegeng.com/api`.
  - Required backend CORS: `CORS_ORIGINS` includes `https://orca.thegeng.com`.
- Logo placeholder: **risk accepted / no code change** for this pass.
  - Note: QA finding referred to the customer-logo strip text `Customer logo · coming soon`, not ORCA brand assets. PM/dev chose skip.
- `/app` SEO: **deferred** because app shell is not a public SEO target.
- SOC 2 / ISO wording: **deferred** after dev review; wording is contextual and does not claim ORCA/The Geng certification.

### Fixes Implemented

- QA-UI-001 fixed:
  - Trust SQL block no longer expands document width on mobile.
  - Post-fix check at 390px: landing/pricing `scrollWidth` no longer exceeds viewport.
- QA-DEPLOY-001 support for Option B:
  - Frontend now prioritizes configured `VITE_API_BASE_URL` before same-origin `/api`.
  - This matches separate API domain architecture and avoids preview/static-host `/api` 404 blocking the real API domain.
- QA-SEO-001 partially fixed:
  - `/signup` now sets route-specific title: `Sign in - ORCA AI`.
  - `/signup` sets `robots=noindex,nofollow`.
  - `/signup` canonical: `https://orca.thegeng.com/signup`.
- QA-UX-001 fixed:
  - Mobile nav now includes VI/EN toggle.
- QA-TECH-001 partially fixed:
  - Frontend env/header naming moved to generic `VITE_APP_*` and `X-App-*`.
  - Backend defaults moved to `X-App-User`, `X-App-Role`, `X-App-Department`, `X-App-Org-Id`.
  - Backend keeps legacy `X-PTSC-*` fallback for compatibility with old tests/environments; frontend no longer emits `X-PTSC-*`.
  - `.env.example`, `.env.public-demo`, and local `.env` naming updated from `PTSC_API_KEY` to `APP_API_KEY`.

### Post-Fix QA Evidence

Frontend:
- `npm run build`: pass.
- `npm run test:run`: pass, 60 tests.
- Post-fix Chrome/CDP screenshots:
  - `/tmp/orca-ui-qa-20260517-postfix/landing-mobile.png`
  - `/tmp/orca-ui-qa-20260517-postfix/pricing-mobile.png`
  - `/tmp/orca-ui-qa-20260517-postfix/signup-mobile.png`
  - `/tmp/orca-ui-qa-20260517-postfix/security-mobile-menu.png`

Post-fix browser metrics:
- Landing mobile 390px: `scrollW=384`, `bodyW=384`.
- Pricing mobile 390px: `scrollW=384`, `bodyW=384`.
- Signup mobile: title `Sign in - ORCA AI`, robots `noindex,nofollow`.
- Security mobile menu: visible `VI` and `EN` controls.

Backend/demo:
- Targeted backend auth/header regression: pass, 5 tests.
- `.venv/bin/python scripts/verify_demo_9q_local.py`: pass, 9/9.
- `.venv/bin/python -m pytest tests/backend -q`: pass, 696 passed, 23 skipped.

### Updated QA Status

Trạng thái sau follow-up: **UI scope ready for public Fast Track, pending deployment env verification**.

Trước public, PM/dev chỉ cần verify ngoài code:
- Vercel `VITE_API_BASE_URL=https://api.orca.thegeng.com/api`.
- Railway backend `CORS_ORIGINS` includes `https://orca.thegeng.com`.
- Confirm `api.orca.thegeng.com/api/health` responds from production.
