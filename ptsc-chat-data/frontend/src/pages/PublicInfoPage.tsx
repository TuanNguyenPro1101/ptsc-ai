import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { BookOpen, Loader2, X } from 'lucide-react';
import TopNav from '../components/marketing/TopNav';
import { syncPublicSeo } from '../lib/seo';

type Lang = 'vi' | 'en';
type LegalSectionKey = 'security' | 'privacy' | 'terms' | 'dpa';

interface Props {
  lang: Lang;
  initialSection?: LegalSectionKey;
  onCta?: () => void;
  onSignIn?: () => void;
}

const DOC_FILES: Record<'privacy' | 'terms' | 'dpa', string> = {
  privacy: '/legal/privacy-policy.md',
  terms: '/legal/terms-of-service.md',
  dpa: '/legal/dpa.md',
};

const SECTION_META: Record<LegalSectionKey, Record<Lang, { eyebrow: string; title: string; summary: string }>> = {
  security: {
    vi: {
      eyebrow: 'Security',
      title: 'Bảo mật & vận hành dữ liệu',
      summary: 'Tenant isolation, audit trail, query guardrails và data residency được thiết kế như baseline của ORCA.',
    },
    en: {
      eyebrow: 'Security',
      title: 'Security & data operations',
      summary: 'Tenant isolation, auditability, query guardrails, and residency controls are part of ORCA by design.',
    },
  },
  terms: {
    vi: {
      eyebrow: 'Terms',
      title: 'Điều khoản sử dụng',
      summary: 'Tóm tắt nguyên tắc dùng sản phẩm, phạm vi trách nhiệm và điều kiện vận hành production.',
    },
    en: {
      eyebrow: 'Terms',
      title: 'Terms of use',
      summary: 'Product-level usage principles, responsibilities, and production operating conditions.',
    },
  },
  privacy: {
    vi: {
      eyebrow: 'Privacy',
      title: 'Quyền riêng tư',
      summary: 'Cách ORCA phân tách tenant, giảm lộ lọt thông tin nhạy cảm và hỗ trợ quy trình export/delete.',
    },
    en: {
      eyebrow: 'Privacy',
      title: 'Privacy',
      summary: 'How ORCA scopes tenant data, reduces sensitive exposure, and supports export/delete workflows.',
    },
  },
  dpa: {
    vi: {
      eyebrow: 'DPA',
      title: 'Data Processing Agreement',
      summary: 'Tài liệu xử lý dữ liệu cho khách hàng production hoặc triển khai enterprise.',
    },
    en: {
      eyebrow: 'DPA',
      title: 'Data Processing Agreement',
      summary: 'The processing agreement for production customers and enterprise deployments.',
    },
  },
};

const SECURITY_BLOCKS: Record<Lang, Array<{ heading: string; body: string }>> = {
  vi: [
    {
      heading: 'Kiểm soát truy cập',
      body: 'Mỗi request được gắn theo tổ chức, người dùng, vai trò và phạm vi truy cập. Các lớp ứng dụng và dữ liệu cùng dùng tenant context để tránh lẫn dữ liệu giữa workspace.',
    },
    {
      heading: 'Minh bạch truy vấn',
      body: 'Các truy vấn analytics đi qua semantic validator và được ghi lại trong audit log. Query mode, trace metadata và quyết định connector đều có thể theo dõi lại.',
    },
    {
      heading: 'Lưu trữ và residency',
      body: 'Triển khai production có thể cấu hình hạ tầng và chính sách lưu trữ phù hợp với yêu cầu residency, retention và kiểm soát nội bộ của từng khách hàng.',
    },
  ],
  en: [
    {
      heading: 'Access control',
      body: 'Each request carries organization, user, role, and scope context. Application and data layers share the same tenant context to prevent workspace bleed-through.',
    },
    {
      heading: 'Query transparency',
      body: 'Analytics queries pass semantic validation and are written to an audit trail. Query mode, trace metadata, and connector decisions remain inspectable.',
    },
    {
      heading: 'Storage and residency',
      body: 'Production deployments can be configured to match customer requirements for residency, retention, and internal control policies.',
    },
  ],
};

function normalizeDocHref(href: string | undefined, publicPrefix: string): string | undefined {
  if (!href) return href;
  if (href.endsWith('terms-of-service.md')) return `${publicPrefix}/legal#terms`;
  if (href.endsWith('privacy-policy.md')) return `${publicPrefix}/legal#privacy`;
  if (href.endsWith('dpa.md')) return `${publicPrefix}/legal#dpa`;
  return href;
}

function MarkdownDoc({ content, publicPrefix }: { content: string; publicPrefix: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        h1: ({ children }) => (
          <h3 className="mt-0 mb-3 text-2xl font-extrabold tracking-tight text-slate-900">{children}</h3>
        ),
        h2: ({ children }) => (
          <h4 className="mt-10 mb-3 border-b border-slate-100 pb-2 text-lg font-bold text-slate-900">{children}</h4>
        ),
        h3: ({ children }) => (
          <h5 className="mt-6 mb-2 text-base font-bold text-slate-800">{children}</h5>
        ),
        p: ({ children }) => (
          <p className="my-3 text-sm leading-7 text-slate-600">{children}</p>
        ),
        ul: ({ children }) => (
          <ul className="my-3 list-disc space-y-1 pl-5 text-sm text-slate-600">{children}</ul>
        ),
        ol: ({ children }) => (
          <ol className="my-3 list-decimal space-y-1 pl-5 text-sm text-slate-600">{children}</ol>
        ),
        li: ({ children }) => <li className="leading-6">{children}</li>,
        a: ({ href, children }) => {
          const resolvedHref = normalizeDocHref(href, publicPrefix);
          const isExternal = Boolean(resolvedHref && /^(https?:|mailto:)/.test(resolvedHref));
          return (
            <a
              href={resolvedHref}
              className="text-cyan-600 hover:underline"
              target={isExternal ? '_blank' : undefined}
              rel={isExternal ? 'noopener noreferrer' : undefined}
            >
              {children}
            </a>
          );
        },
        strong: ({ children }) => <strong className="font-semibold text-slate-800">{children}</strong>,
        blockquote: ({ children }) => (
          <blockquote className="my-4 border-l-4 border-cyan-200 pl-4 text-sm italic text-slate-500">
            {children}
          </blockquote>
        ),
        hr: () => <hr className="my-8 border-slate-200" />,
        table: ({ children }) => (
          <div className="my-4 overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-sm">{children}</table>
          </div>
        ),
        thead: ({ children }) => <thead className="bg-slate-50">{children}</thead>,
        tbody: ({ children }) => <tbody className="divide-y divide-slate-100">{children}</tbody>,
        tr: ({ children }) => <tr>{children}</tr>,
        th: ({ children }) => (
          <th className="px-4 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            {children}
          </th>
        ),
        td: ({ children }) => (
          <td className="px-4 py-2.5 align-top text-sm text-slate-600">{children}</td>
        ),
        code: ({ children }) => (
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-mono text-slate-700">{children}</code>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

const TOC_ITEMS: Array<{ key: LegalSectionKey; labelVi: string; labelEn: string }> = [
  { key: 'security', labelVi: 'Bảo mật',             labelEn: 'Security' },
  { key: 'terms',    labelVi: 'Điều khoản',           labelEn: 'Terms' },
  { key: 'privacy',  labelVi: 'Quyền riêng tư',       labelEn: 'Privacy' },
  { key: 'dpa',      labelVi: 'DPA',                  labelEn: 'DPA' },
];

function FloatingToc({ lang, publicPrefix }: { lang: Lang; publicPrefix: string }) {
  const [open, setOpen] = useState(false);
  const [visible, setVisible] = useState(false);
  const [active, setActive] = useState<LegalSectionKey | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  // Show after scrolling past the hero (~300px)
  useEffect(() => {
    const onScroll = () => setVisible(window.scrollY > 300);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // Track active section via IntersectionObserver
  useEffect(() => {
    const els = TOC_ITEMS.map(({ key }) => document.getElementById(key)).filter(Boolean) as HTMLElement[];
    if (!els.length) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((e) => e.isIntersecting);
        if (visible.length) setActive(visible[0].target.id as LegalSectionKey);
      },
      { rootMargin: '-20% 0px -60% 0px' },
    );
    els.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  if (!visible) return null;

  return (
    <div ref={panelRef} className="fixed bottom-6 right-5 z-50 flex flex-col items-end gap-2 print:hidden">
      {open && (
        <div className="mb-1 w-52 rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden animate-in fade-in slide-in-from-bottom-2 duration-150">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              {lang === 'vi' ? 'Mục lục' : 'On this page'}
            </span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
              aria-label="Đóng"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <nav className="py-1.5">
            {TOC_ITEMS.map(({ key, labelVi, labelEn }) => (
              <a
                key={key}
                href={`${publicPrefix}/legal#${key}`}
                onClick={() => setOpen(false)}
                className={`flex items-center gap-2.5 px-4 py-2 text-sm transition-colors ${
                  active === key
                    ? 'bg-slate-900 text-white font-medium'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`}
              >
                {active === key && <span className="h-1.5 w-1.5 rounded-full bg-amber-400 flex-none" />}
                {lang === 'vi' ? labelVi : labelEn}
              </a>
            ))}
          </nav>
        </div>
      )}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={lang === 'vi' ? 'Mục lục trang' : 'Page contents'}
        className={`flex h-11 w-11 items-center justify-center rounded-full shadow-lg transition-all active:scale-95 ${
          open ? 'bg-slate-700 text-white' : 'bg-slate-900 text-white hover:bg-slate-700'
        }`}
      >
        <BookOpen className="h-4.5 w-4.5" />
      </button>
    </div>
  );
}

export default function PublicInfoPage({ lang, initialSection, onCta }: Props) {
  const [docs, setDocs] = useState<Record<'privacy' | 'terms' | 'dpa', string>>({
    privacy: '',
    terms: '',
    dpa: '',
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const publicPrefix = lang === 'en' ? '/en' : '';
  const sectionFromHash = typeof window !== 'undefined' ? window.location.hash.replace('#', '') as LegalSectionKey | '' : '';
  const targetSection = sectionFromHash || initialSection;
  const handleLangChange = (nextLang: Lang) => {
    const prefix = nextLang === 'en' ? '/en' : '';
    const hash = targetSection ? `#${targetSection}` : '';
    window.location.href = `${prefix}/legal${hash}`;
  };

  useEffect(() => {
    syncPublicSeo('legal', lang);
  }, [lang]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(false);

    Promise.all([
      fetch(DOC_FILES.terms).then((response) => {
        if (!response.ok) throw new Error('terms');
        return response.text();
      }),
      fetch(DOC_FILES.privacy).then((response) => {
        if (!response.ok) throw new Error('privacy');
        return response.text();
      }),
      fetch(DOC_FILES.dpa).then((response) => {
        if (!response.ok) throw new Error('dpa');
        return response.text();
      }),
    ])
      .then(([terms, privacy, dpa]) => {
        if (cancelled) return;
        setDocs({ terms, privacy, dpa });
        setLoading(false);
      })
      .catch(() => {
        if (cancelled) return;
        setError(true);
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!targetSection) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(targetSection);
      if (!target) return;
      const navOffset = 72;
      const top = target.getBoundingClientRect().top + window.scrollY - navOffset;
      window.scrollTo({ top: Math.max(0, top), behavior: 'instant' as ScrollBehavior });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [targetSection, loading]);

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <TopNav lang={lang} setLang={handleLangChange} onCta={onCta ?? (() => {})} />
      <main className="mx-auto max-w-6xl px-5 py-16">
        <div className="max-w-3xl">
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">
            {lang === 'vi' ? 'PHÁP LÝ ORCA' : 'ORCA LEGAL'}
          </p>
          <h1 className="mt-3 text-4xl font-extrabold tracking-tight text-ink sm:text-5xl">
            {lang === 'vi' ? 'Bảo mật, quyền riêng tư và điều khoản trên một trang.' : 'Security, privacy, and terms in one place.'}
          </h1>
          <p className="mt-5 text-base leading-relaxed text-slate-600">
            {lang === 'vi'
              ? 'Trang này gom toàn bộ tài liệu pháp lý và bảo mật của ORCA để team dữ liệu, IT và procurement có thể review nhanh trước khi kickoff hoặc triển khai production.'
              : 'This page brings ORCA legal and security material into one review flow for data, IT, and procurement teams before kickoff or production deployment.'}
          </p>
        </div>

        <div className="mt-10 grid gap-5 md:grid-cols-2 xl:grid-cols-4">
          {(['security', 'terms', 'privacy', 'dpa'] as LegalSectionKey[]).map((key) => {
            const copy = SECTION_META[key][lang];
            return (
              <a
                key={key}
                href={`${publicPrefix}/legal#${key}`}
                className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-0.5 hover:border-slate-300"
              >
                <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{copy.eyebrow}</p>
                <h2 className="mt-2 text-lg font-bold text-slate-900">{copy.title}</h2>
                <p className="mt-3 text-sm leading-7 text-slate-600">{copy.summary}</p>
              </a>
            );
          })}
        </div>

        <section id="security" className="mt-14 scroll-mt-24">
          <div className="max-w-3xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{SECTION_META.security[lang].eyebrow}</p>
            <h2 className="mt-2 text-3xl font-bold text-ink">{SECTION_META.security[lang].title}</h2>
            <p className="mt-3 text-base leading-relaxed text-slate-600">{SECTION_META.security[lang].summary}</p>
          </div>
          <div className="mt-8 grid gap-5 md:grid-cols-3">
            {SECURITY_BLOCKS[lang].map((section) => (
              <section key={section.heading} className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                <h3 className="text-lg font-bold text-slate-900">{section.heading}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-600">{section.body}</p>
              </section>
            ))}
          </div>
        </section>

        {loading && (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-6 w-6 animate-spin text-cyan-500" />
          </div>
        )}

        {error && (
          <div className="mt-10 rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
            Unable to load legal documents right now. Please try again or contact{' '}
            <a href="mailto:brian.nguyen@thegeng.com" className="underline">brian.nguyen@thegeng.com</a>.
          </div>
        )}

        {!loading && !error && (
          <div className="mt-14 space-y-8">
            <section id="terms" className="scroll-mt-24 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
              <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{SECTION_META.terms[lang].eyebrow}</p>
              <div className="mt-3">
                <MarkdownDoc content={docs.terms} publicPrefix={publicPrefix} />
              </div>
            </section>

            <section id="privacy" className="scroll-mt-24 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
              <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{SECTION_META.privacy[lang].eyebrow}</p>
              <div className="mt-3">
                <MarkdownDoc content={docs.privacy} publicPrefix={publicPrefix} />
              </div>
            </section>

            <section id="dpa" className="scroll-mt-24 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
              <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-400">{SECTION_META.dpa[lang].eyebrow}</p>
              <div className="mt-3">
                <MarkdownDoc content={docs.dpa} publicPrefix={publicPrefix} />
              </div>
            </section>
          </div>
        )}
      </main>
      <FloatingToc lang={lang} publicPrefix={publicPrefix} />
    </div>
  );
}
