import { useEffect, useState } from 'react';
import TopNav from '../components/marketing/TopNav';
import HeroAnimation from '../components/marketing/HeroAnimation';
import HeroStatic from '../components/marketing/HeroStatic';
import ContactSalesModal from '../components/ContactSalesModal';
import { syncPublicSeo } from '../lib/seo';

interface Props {
  onCta?: () => void;
  onSignIn?: () => void;
  initialLang?: 'vi' | 'en';
  initialSection?: 'pricing';
}

const PLACEHOLDER_LOGOS = [
  'Customer logo · coming soon',
  'Customer logo · coming soon',
  'Customer logo · coming soon',
  'Customer logo · coming soon',
  'Customer logo · coming soon',
];

const CAP_STEPS = [
  { num: '01 / Plan', icon: '⌘', titleVi: 'Hiểu ý định', titleEn: 'Read intent', bodyVi: 'Phân loại analytics / tra cứu tài liệu / hybrid; định danh entity (dự án, khách hàng, kỳ).', bodyEn: 'Classifies analytics / document lookup / hybrid; resolves entities (project, customer, period).' },
  { num: '02 / Query', icon: '∑', titleVi: 'Sinh SQL có kiểm soát', titleEn: 'Generate guarded SQL', bodyVi: 'SQL phải pass allowlist schema và validator semantic trước khi chạy — chặn ~80% lỗi LLM.', bodyEn: 'SQL must pass schema allowlist + semantic validator before execution — blocks ~80% of LLM errors.' },
  { num: '03 / Cite', icon: '¶', titleVi: 'Trích dẫn tài liệu', titleEn: 'Cite documents', bodyVi: 'Hybrid BM25 + vector retrieval trên corpus nội bộ — mọi câu trả lời có nguồn rõ ràng.', bodyEn: 'Hybrid BM25 + vector retrieval across your internal corpus — every claim is sourced.' },
  { num: '04 / Insight', icon: '⟂', titleVi: 'Diễn giải kết quả', titleEn: 'Narrate the result', bodyVi: 'Tóm tắt hành văn, KPI cards, biểu đồ phù hợp loại câu hỏi, và hành động gợi ý.', bodyEn: 'Executive summary, KPI cards, charts that fit the question, and suggested next actions.' },
];

const INDUSTRIES = [
  { slug: 'heavy_industry', icon: '🏗', colorClass: 'bg-rail', nameVi: 'Công nghiệp nặng & EPC', nameEn: 'Heavy Industry & EPC', kpi: 15, docs: 8, q: 24, qVi: 'Top 5 dự án doanh thu tháng này?', qEn: 'Top 5 projects by revenue this month?' },
  { slug: 'commerce_logistics', icon: '📦', colorClass: 'bg-emerald-700', nameVi: 'Thương mại & Vận tải', nameEn: 'Commerce & Logistics', kpi: 12, docs: 6, q: 20, qVi: 'SKU nào sắp hết hàng 7 ngày tới?', qEn: 'Which SKUs run out in 7 days?' },
  { slug: 'real_estate_services', icon: '🏢', colorClass: 'bg-violet-700', nameVi: 'Bất động sản & Dịch vụ', nameEn: 'Real Estate & Services', kpi: 10, docs: 7, q: 18, qVi: 'Occupancy khách sạn tuần qua vs cùng kỳ?', qEn: 'Hotel occupancy last week vs YoY?' },
  { slug: 'financial_services', icon: '🏦', colorClass: 'bg-amber-700', nameVi: 'Tài chính & Ngân hàng', nameEn: 'Financial Services', kpi: 14, docs: 9, q: 22, qVi: 'NPL ratio theo chi nhánh quý này?', qEn: 'NPL ratio by branch this quarter?', regulated: true },
];

const SQL_SNIPPET = `-- ORCA generated · validated · executed
SELECT
  p.project_name,
  SUM(f.revenue_recognized) AS revenue,
  AVG(f.margin_pct)         AS margin
FROM   fact_project_finance f
JOIN   dim_project   p  ON p.project_id  = f.project_id
WHERE  f.period_month = DATE_TRUNC('month', NOW())
  AND  p.bu IN (:rbac_filter)
GROUP  BY 1
ORDER  BY revenue DESC
LIMIT  5;`;

const TRUST_BADGES = [
  { icon: '📋', labelVi: 'NĐ13 tuân thủ', labelEn: 'NĐ13 compliant' },
  { icon: '🔐', labelVi: 'Mã hóa dữ liệu at-rest', labelEn: 'Encryption at rest' },
  { icon: '📜', labelVi: 'Audit log 1 năm', labelEn: '1-year audit log' },
  { icon: '🛡', labelVi: 'PII masking tự động', labelEn: 'Auto PII masking' },
];

const PLANS = [
  {
    badge: { vi: 'KHỞI ĐỘNG', en: 'STARTER' },
    name: 'Starter',
    desc: { vi: 'Team nhỏ, 1 nguồn dữ liệu.', en: 'Small team, 1 data source.' },
    price: '$149',
    altVi: '~3.95 triệu ₫ · 3 seat',
    altEn: '~3.95M VND · 3 seats',
    featuresVi: ['3 seat · 500 câu hỏi/tháng', '1 nguồn (Excel/CSV)', '10 tài liệu RAG', 'Log 7 ngày · email support'],
    featuresEn: ['3 seats · 500 queries/month', '1 data source (Excel/CSV)', '10 RAG documents', '7-day log · email support'],
    featured: false,
  },
  {
    badge: { vi: 'PHỔ BIẾN', en: 'POPULAR' },
    name: 'Growth',
    desc: { vi: 'Đa team, đa nguồn, có RAG sâu.', en: 'Multi-team, multi-source, deep RAG.' },
    price: '$499',
    altVi: '~13.22 triệu ₫ · 10 seat',
    altEn: '~13.22M VND · 10 seats',
    featuresVi: ['10 seat · 2,000 câu hỏi/tháng', '5 nguồn + Postgres/DWH', '100 tài liệu RAG', 'Log 90 ngày · chat support', 'Feedback loop · semantic cache'],
    featuresEn: ['10 seats · 2,000 queries/month', '5 sources + Postgres/DWH', '100 RAG documents', '90-day log · chat support', 'Feedback loop · semantic cache'],
    featured: true,
  },
  {
    badge: { vi: 'DOANH NGHIỆP', en: 'BUSINESS' },
    name: 'Business',
    desc: { vi: 'Đầy đủ nguồn, KPI custom, white-label.', en: 'Unlimited sources, custom KPIs, white-label.' },
    price: '$1,499',
    altVi: '~39.72 triệu ₫ · 30 seat',
    altEn: '~39.72M VND · 30 seats',
    featuresVi: ['30 seat · 10,000 câu hỏi/tháng', 'Unlimited nguồn + API push', 'Unlimited tài liệu RAG', 'Log 1 năm · CSM riêng', 'KPI custom · white-label'],
    featuresEn: ['30 seats · 10,000 queries/month', 'Unlimited sources + API push', 'Unlimited RAG docs', '1-year log · dedicated CSM', 'Custom KPIs · white-label'],
    featured: false,
  },
];

export default function LandingPage({ onCta, initialLang = 'vi', initialSection }: Props) {
  const [lang, setLang] = useState<'vi' | 'en'>(initialLang);
  const [prefersStatic, setPrefersStatic] = useState(false);
  const [activeCapStep, setActiveCapStep] = useState(0);
  const [showEnterpriseContact, setShowEnterpriseContact] = useState(false);
  const handleCta = onCta ?? (() => {});
  const handleEnterpriseContact = () => setShowEnterpriseContact(true);
  const publicPrefix = lang === 'en' ? '/en' : '';

  useEffect(() => {
    setLang(initialLang);
  }, [initialLang]);

  useEffect(() => {
    const mq = window.matchMedia('(max-width: 639px), (prefers-reduced-motion: reduce)');
    setPrefersStatic(mq.matches);
    const handler = (e: MediaQueryListEvent) => setPrefersStatic(e.matches);
    mq.addEventListener('change', handler);
    return () => mq.removeEventListener('change', handler);
  }, []);

  useEffect(() => {
    if (!initialSection) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(initialSection);
      if (!target) return;
      const navOffset = 72;
      const top = target.getBoundingClientRect().top + window.scrollY - navOffset;
      window.scrollTo({ top: Math.max(0, top), behavior: 'instant' as ScrollBehavior });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [initialSection]);

  useEffect(() => {
    syncPublicSeo(initialSection === 'pricing' ? 'pricing' : 'home', lang);
  }, [initialSection, lang]);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (mq.matches) {
      setActiveCapStep(0);
      return;
    }

    const timer = window.setInterval(() => {
      setActiveCapStep((current) => (current + 1) % CAP_STEPS.length);
    }, 1800);

    return () => window.clearInterval(timer);
  }, []);

  return (
    <div className="min-h-screen bg-canvas font-sans text-ink">
      <TopNav lang={lang} setLang={setLang} onCta={handleCta} />

      {/* ── HERO ── */}
      <section className="mx-auto flex max-w-7xl flex-col items-center gap-10 px-5 py-12 sm:py-16 lg:flex-row lg:gap-16 lg:py-28">
        <div className="flex-1 text-center lg:text-left">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            {lang === 'vi' ? 'FAST TRACK · SELF-SERVE PILOT' : 'FAST TRACK · SELF-SERVE PILOT'}
          </div>
          <h1 className="mx-auto mt-3 max-w-3xl text-[2.55rem] font-extrabold leading-[1.08] tracking-tight text-ink sm:text-5xl lg:mx-0 lg:text-6xl">
            {lang === 'vi' ? (
              <>Hỏi dữ liệu bằng <em className="not-italic text-orca-amber">tiếng Việt</em>.</>
            ) : (
              <>Ask your data in <em className="not-italic text-orca-amber">plain language</em>.</>
            )}
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-base leading-relaxed text-slate-600 lg:mx-0 lg:text-lg">
            {lang === 'vi'
              ? 'Trả lời sẵn sàng cho phòng họp HĐQT. ORCA hiểu KPI riêng của ngành bạn, schema dữ liệu, và toàn bộ tài liệu nội bộ — không có hallucination ẩn.'
              : 'Boardroom-ready answers in seconds. ORCA understands your industry KPIs, your data schema, and every internal document — no hidden hallucinations.'}
          </p>
          <div className="mx-auto mt-8 grid w-full max-w-sm gap-3 sm:flex sm:max-w-none sm:flex-wrap sm:items-center sm:justify-center lg:mx-0 lg:justify-start">
            <button
              onClick={handleCta}
              className="rounded-xl bg-rail px-6 py-3 text-sm font-bold text-orca-amber shadow-md transition hover:bg-rail/90"
            >
              {lang === 'vi' ? 'Bắt đầu dùng thử 14 ngày' : 'Start 14-day trial'} →
            </button>
            <button
              type="button"
              onClick={() => document.getElementById('trust')?.scrollIntoView({ block: 'start' })}
              className="rounded-xl border border-slate-200 bg-white px-6 py-3 text-sm font-semibold text-slate-700 transition hover:border-slate-300"
            >
              {lang === 'vi' ? 'Xem demo 3 phút' : 'Watch 3-min demo'}
            </button>
          </div>
          <div className="mt-5 flex flex-wrap justify-center gap-4 text-xs text-slate-500 lg:justify-start">
            <span>✓ <strong>{lang === 'vi' ? 'Không cần thẻ tín dụng' : 'No credit card'}</strong></span>
            <span>✓ <strong>NĐ13</strong> · {lang === 'vi' ? 'data residency VN' : 'VN data residency'}</span>
            <span>✓ <strong>{lang === 'vi' ? '30 phút' : '30 min'}</strong> {lang === 'vi' ? 'đến câu hỏi đầu tiên' : 'to first question'}</span>
          </div>
        </div>
        <div className="w-full max-w-md flex-shrink-0">
          {prefersStatic ? <HeroStatic lang={lang} /> : <HeroAnimation lang={lang} />}
        </div>
      </section>

      {/* ── LOGO STRIP (UI-3: all placeholder) ── */}
      <div className="border-y border-slate-100 bg-white py-6">
        <div className="mx-auto max-w-7xl px-5">
          <p className="mb-4 text-center text-[11px] font-semibold uppercase tracking-widest text-slate-400">
            {lang === 'vi' ? 'Được thiết kế cho các team ra quyết định bằng dữ liệu' : 'Built for teams that make decisions with data'}
          </p>
          <div className="flex flex-wrap items-center justify-center gap-6">
            {PLACEHOLDER_LOGOS.map((label, i) => (
              <div key={i} className="flex h-10 w-36 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-[10px] text-slate-400">
                {label}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ── HOW IT WORKS ── */}
      <section className="mx-auto max-w-7xl px-5 py-20" id="product">
        <p className="text-center text-[11px] font-bold uppercase tracking-widest text-slate-400">
          {lang === 'vi' ? 'CÁCH ORCA TRẢ LỜI' : 'HOW ORCA ANSWERS'}
        </p>
        <h2 className="mt-2 text-center text-3xl font-bold text-ink sm:text-4xl">
          {lang === 'vi' ? 'Bốn việc, một câu trả lời.' : 'Four steps, one trustworthy answer.'}
        </h2>
        <p className="mx-auto mt-3 max-w-2xl text-center text-base text-slate-600">
          {lang === 'vi'
            ? 'Mỗi truy vấn đi qua pipeline 4 stage. Không phải hộp đen — bạn có thể mở từng bước.'
            : 'Every question runs through a 4-stage pipeline. Not a black box — you can inspect every step.'}
        </p>
        <div className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {CAP_STEPS.map((step, index) => {
            const isActive = activeCapStep === index;
            return (
            <div
              key={step.num}
              aria-current={isActive ? 'step' : undefined}
              className={`rounded-2xl border p-6 transition duration-500 ${
                isActive
                  ? 'border-rail bg-rail text-paper shadow-xl -translate-y-1'
                  : 'border-slate-200 bg-white'
              }`}
            >
              <p className={`text-[10px] font-bold uppercase tracking-widest ${isActive ? 'text-orca-amber/80' : 'text-slate-400'}`}>{step.num}</p>
              <div className="mt-3 text-3xl">{step.icon}</div>
              <h3 className={`mt-3 text-base font-bold ${isActive ? 'text-paper' : 'text-ink'}`}>
                {lang === 'vi' ? step.titleVi : step.titleEn}
              </h3>
              <p className={`mt-2 text-sm leading-relaxed ${isActive ? 'text-slate-300' : 'text-slate-600'}`}>
                {lang === 'vi' ? step.bodyVi : step.bodyEn}
              </p>
            </div>
            );
          })}
        </div>
      </section>

      {/* ── INDUSTRIES ── */}
      <section className="bg-white px-5 py-20" id="industries">
        <div className="mx-auto max-w-7xl">
          <p className="text-center text-[11px] font-bold uppercase tracking-widest text-slate-400">
            {lang === 'vi' ? 'TEMPLATE NGÀNH' : 'INDUSTRY TEMPLATES'}
          </p>
          <h2 className="mt-2 text-center text-3xl font-bold text-ink sm:text-4xl">
            {lang === 'vi' ? 'Bắt đầu với một template — chạy được trong 30 phút.' : 'Start with a template — running in 30 minutes.'}
          </h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-base text-slate-600">
            {lang === 'vi'
              ? 'Mỗi template đến kèm schema, 10–15 KPI mặc định, 6–8 tài liệu mẫu, và bộ câu hỏi gợi ý.'
              : 'Each template ships with schema, 10–15 default KPIs, 6–8 sample documents, and starter questions.'}
          </p>
          <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {INDUSTRIES.map((ind) => (
              <div key={ind.slug} className="relative rounded-2xl border border-slate-200 bg-canvas p-5">
                {ind.regulated && (
                  <div className="absolute right-3 top-3 rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-amber-700">
                    ⚠ Regulated
                  </div>
                )}
                <div className={`flex h-12 w-12 items-center justify-center rounded-xl ${ind.colorClass} text-2xl`}>
                  {ind.icon}
                </div>
                <h3 className="mt-3 text-base font-bold text-ink">{lang === 'vi' ? ind.nameVi : ind.nameEn}</h3>
                <div className="mt-2 flex gap-3 text-xs text-slate-500">
                  <span><strong>{ind.kpi}</strong> KPI</span>
                  <span><strong>{ind.docs}</strong> docs</span>
                  <span><strong>{ind.q}</strong> {lang === 'vi' ? 'câu' : 'q'}</span>
                </div>
                <p className="mt-3 rounded-lg bg-white px-2.5 py-2 text-[12px] italic text-slate-500">
                  "{lang === 'vi' ? ind.qVi : ind.qEn}"
                </p>
                {ind.regulated && (
                  <button
                    type="button"
                    onClick={handleEnterpriseContact}
                    className="mt-2 text-left text-[11px] font-semibold text-amber-700 underline underline-offset-2"
                  >
                    {lang === 'vi' ? '⚠ Regulated — Liên hệ sales để triển khai production' : '⚠ Regulated — Contact sales for production use'}
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── VS CHATGPT ── */}
      <section className="mx-auto max-w-7xl px-5 py-20">
        <p className="text-center text-[11px] font-bold uppercase tracking-widest text-slate-400">
          {lang === 'vi' ? 'TẠI SAO KHÔNG DÙNG CHATGPT?' : 'WHY NOT JUST CHATGPT?'}
        </p>
        <h2 className="mt-2 text-center text-3xl font-bold text-ink sm:text-4xl">
          {lang === 'vi' ? 'Generic LLM không biết KPI của bạn. ORCA biết.' : "Generic LLMs don't know your KPIs. ORCA does."}
        </h2>
        <div className="mt-10 grid gap-6 lg:grid-cols-2">
          {/* ChatGPT */}
          <div className="rounded-2xl border border-slate-200 bg-white p-6">
            <p className="text-[11px] font-bold uppercase tracking-widest text-slate-400">ChatGPT / Copilot</p>
            <h3 className="mt-1 text-lg font-bold text-slate-700">
              {lang === 'vi' ? 'Hỏi xong vẫn không an tâm.' : "An answer that doesn't ground itself."}
            </h3>
            <ul className="mt-4 space-y-2">
              {(lang === 'vi'
                ? ['Không biết schema riêng — phải paste mỗi lần', 'Không hiểu KPI tiếng Việt + ngành', 'Tự tin nói sai về số liệu (hallucination)', 'Không có trích dẫn tài liệu nội bộ', 'Không có RBAC, audit log, residency']
                : ["Doesn't know your schema — paste it every time", "Doesn't understand VN-language industry KPIs", 'Confidently makes up numbers (hallucinations)', 'No internal-doc citations', 'No RBAC, audit log, or data residency']
              ).map((item) => (
                <li key={item} className="flex items-start gap-2 text-sm text-slate-600">
                  <span className="mt-0.5 text-red-400">✗</span>
                  {item}
                </li>
              ))}
            </ul>
          </div>
          {/* ORCA */}
          <div className="rounded-2xl border border-rail bg-rail p-6 text-paper">
            <p className="text-[11px] font-bold uppercase tracking-widest text-orca-amber/70">ORCA</p>
            <h3 className="mt-1 text-lg font-bold text-paper">
              {lang === 'vi' ? 'Trả lời như một analyst tin cậy.' : 'Answers like a trusted analyst.'}
            </h3>
            <ul className="mt-4 space-y-2">
              {(lang === 'vi'
                ? ['Schema + KPI semantic layer riêng cho tenant', 'Pipeline VN-native · entity resolution + alias', 'Schema validator chặn ~80% lỗi trước khi chạy', 'Hybrid BM25 + vector RAG, trích dẫn rõ', 'RBAC row-level, audit 1 năm, host VN']
                : ['Per-tenant schema + KPI semantic layer', 'VN-native pipeline · entity resolution + alias', 'Schema validator blocks ~80% of errors before exec', 'Hybrid BM25 + vector RAG, traceable citations', 'Row-level RBAC, 1-year audit, VN hosting']
              ).map((item) => (
                <li key={item} className="flex items-start gap-2 text-sm text-slate-300">
                  <span className="mt-0.5 text-orca-amber">✓</span>
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* ── TRUST + SQL ── */}
      <section className="bg-white px-5 py-20" id="trust">
        <div className="mx-auto max-w-7xl">
          <p className="text-center text-[11px] font-bold uppercase tracking-widest text-slate-400">
            {lang === 'vi' ? 'MINH BẠCH HOÀN TOÀN' : 'FULLY TRANSPARENT'}
          </p>
          <h2 className="mt-2 text-center text-3xl font-bold text-ink sm:text-4xl">
            {lang === 'vi' ? 'Mọi câu trả lời đều mở ra được — đến tận SQL.' : 'Every answer is inspectable — down to the SQL.'}
          </h2>
          <p className="mx-auto mt-3 max-w-2xl text-center text-base text-slate-600">
            {lang === 'vi'
              ? 'Bấm "How I got this" và xem chi tiết pipeline: intent, plan, SQL chạy, dữ liệu trả về, tài liệu trích dẫn, latency và cost từng stage.'
              : 'Hit "How I got this" to see the pipeline: intent, plan, SQL executed, rows returned, citations, per-stage latency and cost.'}
          </p>

          <div className="mt-10 grid min-w-0 gap-8 lg:grid-cols-2">
            <pre className="min-w-0 max-w-full overflow-x-auto rounded-2xl border border-slate-200 bg-slate-950 p-5 text-[12px] leading-relaxed text-slate-300">
              {SQL_SNIPPET}
            </pre>
            <div className="flex min-w-0 flex-col justify-center gap-6">
              {[
                { key: '⌘ INTENT', val: 'analytics_query · ranking · 0.94 conf' },
                { key: '∑ PLAN', val: 'kpi:revenue_recognized · dim:project · grain:month · limit:5' },
                { key: '¶ SOURCES (RAG)', val: lang === 'vi' ? '3 trích dẫn · hợp đồng Lan Đỏ + báo cáo vận hành T4' : '3 citations · Lan Do contract + April operations report' },
                { key: '⟂ TRACE', val: 'latency 1,840ms · 2,240 tok · $0.0042\nmodels: nano + mini · cache miss\nrbac: bu ∈ {EPC, O&G Svc, O&M}' },
              ].map(({ key, val }) => (
                <div key={key}>
                  <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{key}</p>
                  <p className="mt-1 whitespace-pre-wrap break-words font-mono text-[13px] text-ink">{val}</p>
                </div>
              ))}
            </div>
          </div>

          {/* Trust badges (UI-4: NĐ13 + encryption + audit + PII) */}
          <div className="mt-10 grid grid-cols-2 gap-4 sm:grid-cols-4">
            {TRUST_BADGES.map((b) => (
              <div key={b.labelEn} className="flex flex-col items-center gap-2 rounded-xl border border-slate-100 bg-canvas p-4 text-center">
                <span className="text-2xl">{b.icon}</span>
                <p className="text-xs font-semibold text-slate-700">{lang === 'vi' ? b.labelVi : b.labelEn}</p>
              </div>
            ))}
          </div>
          <p className="mt-4 text-center text-xs text-slate-500">
            <a href={`${publicPrefix}/security`} className="underline hover:text-ink">
              {lang === 'vi' ? 'Xem chi tiết bảo mật →' : 'Full security details →'}
            </a>
          </p>
        </div>
      </section>

      {/* ── PRICING ── */}
      <section className="mx-auto max-w-7xl px-5 py-20" id="pricing">
        <p className="text-center text-[11px] font-bold uppercase tracking-widest text-slate-400">
          {lang === 'vi' ? 'GIÁ MINH BẠCH' : 'TRANSPARENT PRICING'}
        </p>
        <h2 className="mt-2 text-center text-3xl font-bold text-ink sm:text-4xl">
          {lang === 'vi' ? 'Tính theo seat, có overage. Không tier ẩn.' : 'Per seat with overage. No hidden tiers.'}
        </h2>
        <p className="mx-auto mt-3 max-w-xl text-center text-base text-slate-600">
          {lang === 'vi'
            ? 'Tất cả gói kèm 14 ngày dùng thử, không cần thẻ. Trả theo năm tiết kiệm 20%.'
            : 'All plans include a 14-day trial, no credit card. Annual billing saves 20%.'}
        </p>

        <div className="mt-10 grid gap-6 lg:grid-cols-3">
          {PLANS.map((plan) => (
            <div
              key={plan.name}
              className={`flex flex-col rounded-2xl border p-6 ${plan.featured ? 'border-orca-amber bg-rail text-paper shadow-xl' : 'border-slate-200 bg-white'}`}
            >
              <div className={`mb-3 text-[10px] font-bold uppercase tracking-widest ${plan.featured ? 'text-orca-amber/70' : 'text-slate-400'}`}>
                {lang === 'vi' ? plan.badge.vi : plan.badge.en}
              </div>
              <h3 className={`text-xl font-bold ${plan.featured ? 'text-paper' : 'text-ink'}`}>{plan.name}</h3>
              <p className={`mt-1 text-sm ${plan.featured ? 'text-slate-400' : 'text-slate-600'}`}>
                {lang === 'vi' ? plan.desc.vi : plan.desc.en}
              </p>
              <div className="mt-5">
                <span className={`text-4xl font-extrabold ${plan.featured ? 'text-orca-amber' : 'text-ink'}`}>{plan.price}</span>
                <span className={`text-sm ${plan.featured ? 'text-slate-400' : 'text-slate-500'}`}>/mo</span>
              </div>
              <p className={`mt-0.5 text-xs ${plan.featured ? 'text-slate-400' : 'text-slate-500'}`}>
                {lang === 'vi' ? plan.altVi : plan.altEn}
              </p>
              <ul className="mt-5 flex-1 space-y-2">
                {(lang === 'vi' ? plan.featuresVi : plan.featuresEn).map((f) => (
                  <li key={f} className={`flex items-start gap-2 text-sm ${plan.featured ? 'text-slate-300' : 'text-slate-600'}`}>
                    <span className={`mt-0.5 ${plan.featured ? 'text-orca-amber' : 'text-emerald-500'}`}>✓</span>
                    {f}
                  </li>
                ))}
              </ul>
              <button
                onClick={plan.name === 'Business' ? handleEnterpriseContact : handleCta}
                className={`mt-6 w-full rounded-xl py-2.5 text-sm font-bold transition ${
                  plan.featured
                    ? 'bg-orca-amber text-rail hover:bg-orca-amber/90'
                    : 'border border-slate-200 bg-white text-ink hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                {plan.name === 'Business'
                  ? (lang === 'vi' ? 'Liên hệ' : 'Talk to sales')
                  : (lang === 'vi' ? 'Bắt đầu dùng thử' : 'Start trial')}
                {plan.featured && ' →'}
              </button>
            </div>
          ))}
        </div>

        <div className="mt-6 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-sm text-slate-600">
          {lang === 'vi' ? (
            <>Ngân hàng / Bảo hiểm / Chứng khoán? → <button type="button" onClick={handleEnterpriseContact} className="font-semibold text-ink underline">Liên hệ team Enterprise</button> · cần data residency, audit, và compliance riêng.</>
          ) : (
            <>Banking / Insurance / Securities? → <button type="button" onClick={handleEnterpriseContact} className="font-semibold text-ink underline">Contact Enterprise</button> · for data residency, audit, and compliance.</>
          )}
        </div>
      </section>

      {/* ── CLOSING CTA ── */}
      <div className="bg-rail px-5 py-20">
        <div className="mx-auto flex max-w-7xl flex-col gap-12 lg:flex-row lg:items-center">
          <div className="flex-1 text-center lg:text-left">
            <h2 className="text-3xl font-extrabold text-paper sm:text-4xl">
              {lang === 'vi' ? (<>Câu hỏi đầu tiên trong <em className="not-italic text-orca-amber">30 phút</em>.</>) : (<>Your first answer in <em className="not-italic text-orca-amber">30 minutes</em>.</>)}
            </h2>
            <p className="mt-4 max-w-lg text-base text-slate-400">
              {lang === 'vi'
                ? 'Bấm vào, chọn ngành của bạn, upload Excel — ORCA lo phần còn lại. Không cần data engineer, không cần training.'
                : 'Sign up, pick your industry, upload an Excel — ORCA takes care of the rest. No data engineer, no training required.'}
            </p>
            <div className="mt-6 flex flex-wrap gap-3 justify-center lg:justify-start">
              <button
                onClick={handleCta}
                className="rounded-xl bg-orca-amber px-6 py-3 text-sm font-bold text-rail transition hover:bg-orca-amber/90"
              >
                {lang === 'vi' ? 'Bắt đầu dùng thử' : 'Start your trial'} →
              </button>
              <button onClick={handleEnterpriseContact} className="rounded-xl border border-white/20 px-6 py-3 text-sm font-semibold text-white transition hover:bg-white/10">
                {lang === 'vi' ? 'Đặt demo cùng team' : 'Book a demo'}
              </button>
            </div>
          </div>
          <div className="flex flex-col gap-5 lg:w-64">
            {[
              { k: lang === 'vi' ? 'Dùng thử self-serve' : 'Self-serve trial', v: '14', s: lang === 'vi' ? 'ngày' : 'days' },
              { k: lang === 'vi' ? 'Template sẵn sàng' : 'Ready templates', v: '3', s: lang === 'vi' ? 'ngành' : 'industries' },
              { k: lang === 'vi' ? 'Đến câu hỏi đầu tiên' : 'To first question', v: '30', s: lang === 'vi' ? 'phút' : 'min' },
            ].map((stat) => (
              <div key={stat.k} className="rounded-xl border border-white/10 bg-white/5 px-4 py-3">
                <p className="text-[11px] text-slate-400">{stat.k}</p>
                <p className="mt-0.5 text-2xl font-extrabold text-orca-amber">{stat.v}<small className="text-sm font-normal"> {stat.s}</small></p>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ── FOOTER ── */}
      <footer className="border-t border-slate-100 bg-paper px-5 py-12">
        <div className="mx-auto grid max-w-7xl gap-8 sm:grid-cols-2 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <div className="flex items-center">
              <img
                src="/assets/logo-orca-wordmark.png"
                alt="ORCA Intelligence"
                className="h-12 w-auto"
                width="208"
                height="48"
              />
            </div>
            <p className="mt-3 max-w-xs text-sm text-slate-500">
              {lang === 'vi'
                ? 'Analytics copilot cho mọi team cần hỏi dữ liệu, kiểm chứng nguồn, và ra quyết định nhanh hơn.'
                : 'Analytics copilot for teams that need to ask data questions, verify sources, and make faster decisions.'}
            </p>
          </div>
          {[
            { title: { vi: 'Sản phẩm', en: 'Product' }, links: [{ vi: 'Tính năng', en: 'Features', href: '#product' }, { vi: 'Template ngành', en: 'Industry templates', href: '#industries' }, { vi: 'Giá', en: 'Pricing', href: `${publicPrefix}/pricing` }, { vi: 'Bảo mật', en: 'Security', href: `${publicPrefix}/security` }] },
            { title: { vi: 'Triển khai', en: 'Deploy' }, links: [{ vi: 'Dùng thử 14 ngày', en: '14-day trial', href: `${publicPrefix}/signup` }, { vi: 'Tài chính regulated', en: 'Regulated finance', href: '#industries' }, { vi: 'Demo pipeline', en: 'Pipeline demo', href: '#trust' }, { vi: 'Liên hệ Enterprise', en: 'Contact Enterprise', href: 'mailto:brian.nguyen@thegeng.com' }] },
            { title: { vi: 'Pháp lý', en: 'Legal' }, links: [{ vi: 'Điều khoản', en: 'Terms', href: `${publicPrefix}/terms` }, { vi: 'Quyền riêng tư', en: 'Privacy', href: `${publicPrefix}/privacy` }, { vi: 'DPA', en: 'DPA', href: '/legal/dpa' }, { vi: 'Bảo mật', en: 'Security', href: `${publicPrefix}/security` }] },
          ].map((col) => (
            <div key={col.title.en}>
              <h5 className="mb-3 text-xs font-bold uppercase tracking-widest text-slate-400">
                {lang === 'vi' ? col.title.vi : col.title.en}
              </h5>
              <div className="flex flex-col gap-2">
                {col.links.map((link) => (
                  <a key={link.en} href={link.href} className="text-sm text-slate-500 transition hover:text-ink">
                    {lang === 'vi' ? link.vi : link.en}
                  </a>
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="mx-auto mt-10 flex max-w-7xl items-center justify-between border-t border-slate-100 pt-6 text-xs text-slate-400">
          <span>© 2026 ORCA AI · {lang === 'vi' ? 'Thành phố Hồ Chí Minh' : 'Ho Chi Minh City'}</span>
          <span>{lang === 'vi' ? 'Xây dựng cho team tăng trưởng nhanh' : 'Built for fast-growing teams'}</span>
        </div>
      </footer>
      {showEnterpriseContact && (
        <ContactSalesModal
          templateName={lang === 'vi' ? 'Enterprise / regulated industries' : 'Enterprise / regulated industries'}
          onClose={() => setShowEnterpriseContact(false)}
        />
      )}
    </div>
  );
}
