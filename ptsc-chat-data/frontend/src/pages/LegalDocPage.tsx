import { useEffect, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import { Loader2 } from 'lucide-react';
import { syncLegalSeo } from '../lib/seo';

type DocKey = 'privacy' | 'terms' | 'dpa';

const DOC_FILES: Record<DocKey, string> = {
  privacy: '/legal/privacy-policy.md',
  terms: '/legal/terms-of-service.md',
  dpa: '/legal/dpa.md',
};

const DOC_TITLES: Record<DocKey, string> = {
  privacy: 'Privacy Policy',
  terms: 'Terms of Service',
  dpa: 'Data Processing Agreement',
};

const DOC_DESCRIPTIONS: Record<DocKey, string> = {
  privacy: 'Full ORCA AI privacy policy for customer and workspace data.',
  terms: 'Full ORCA AI terms of service for customer use.',
  dpa: 'ORCA AI data processing agreement for production deployments.',
};

interface Props {
  doc: DocKey;
}

export default function LegalDocPage({ doc }: Props) {
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    syncLegalSeo(`/legal/${doc}`, `ORCA AI ${DOC_TITLES[doc]}`, DOC_DESCRIPTIONS[doc]);
    setLoading(true);
    setError(false);
    fetch(DOC_FILES[doc])
      .then((r) => {
        if (!r.ok) throw new Error('not found');
        return r.text();
      })
      .then((text) => { setContent(text); setLoading(false); })
      .catch(() => { setError(true); setLoading(false); });
  }, [doc]);

  return (
    <div className="min-h-screen bg-white">
      {/* Minimal nav */}
      <header className="border-b border-slate-200 bg-white sticky top-0 z-10">
        <div className="mx-auto flex max-w-3xl items-center gap-3 px-5 py-3">
          <a href="/" className="flex items-center gap-2 text-slate-900 hover:text-cyan-600 transition-colors">
            <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-7 w-7 rounded-full object-cover" />
            <span className="text-sm font-bold">ORCA Intelligence</span>
          </a>
          <span className="text-slate-300">/</span>
          <span className="text-sm text-slate-500">{DOC_TITLES[doc]}</span>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-5 py-12 pb-24">
        {loading && (
          <div className="flex items-center justify-center py-24">
            <Loader2 className="h-6 w-6 animate-spin text-cyan-500" />
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-700 text-sm">
            Unable to load this document. Please try again or contact{' '}
            <a href="mailto:brian.nguyen@thegeng.com" className="underline">brian.nguyen@thegeng.com</a>.
          </div>
        )}

        {!loading && !error && (
          <div className="legal-prose">
            <ReactMarkdown
              components={{
                h1: ({ children }) => (
                  <h1 className="mt-0 mb-2 text-3xl font-extrabold tracking-tight text-slate-900">{children}</h1>
                ),
                h2: ({ children }) => (
                  <h2 className="mt-10 mb-3 text-xl font-bold text-slate-900 border-b border-slate-100 pb-2">{children}</h2>
                ),
                h3: ({ children }) => (
                  <h3 className="mt-6 mb-2 text-base font-bold text-slate-800">{children}</h3>
                ),
                p: ({ children }) => (
                  <p className="my-3 text-sm leading-7 text-slate-600">{children}</p>
                ),
                ul: ({ children }) => (
                  <ul className="my-3 list-disc pl-5 space-y-1 text-sm text-slate-600">{children}</ul>
                ),
                ol: ({ children }) => (
                  <ol className="my-3 list-decimal pl-5 space-y-1 text-sm text-slate-600">{children}</ol>
                ),
                li: ({ children }) => <li className="leading-6">{children}</li>,
                a: ({ href, children }) => (
                  <a href={href} className="text-cyan-600 hover:underline" target="_blank" rel="noopener noreferrer">
                    {children}
                  </a>
                ),
                strong: ({ children }) => <strong className="font-semibold text-slate-800">{children}</strong>,
                blockquote: ({ children }) => (
                  <blockquote className="my-4 border-l-4 border-cyan-200 pl-4 text-sm text-slate-500 italic">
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
                  <td className="px-4 py-2.5 text-sm text-slate-600 align-top">{children}</td>
                ),
                code: ({ children }) => (
                  <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-mono text-slate-700">{children}</code>
                ),
              }}
            >
              {content}
            </ReactMarkdown>
          </div>
        )}
      </main>

      <footer className="border-t border-slate-200 bg-slate-50 py-4 px-5 text-center text-xs text-slate-400">
        <div className="mx-auto max-w-3xl flex flex-wrap items-center justify-between gap-2">
          <span>© 2026 The Geng Co., Ltd.</span>
          <div className="flex gap-4">
            <a href="/privacy" className="hover:text-slate-700 transition-colors">Privacy Policy</a>
            <a href="/terms" className="hover:text-slate-700 transition-colors">Terms of Service</a>
            <a href="/legal/dpa" className="hover:text-slate-700 transition-colors">DPA</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
