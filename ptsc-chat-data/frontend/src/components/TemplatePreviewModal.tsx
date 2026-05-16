import { useEffect, useRef } from 'react';
import type { TemplateCatalogEntry } from '../types';

interface Props {
  template: TemplateCatalogEntry;
  isApplied: boolean;
  applying: boolean;
  onSelect: (slug: string) => void;
  onClose: () => void;
}

export default function TemplatePreviewModal({ template, isApplied, applying, onSelect, onClose }: Props) {
  const backdropRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  function handleBackdropClick(e: React.MouseEvent) {
    if (e.target === backdropRef.current) onClose();
  }

  const statusColor = template.status === 'available' ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700';

  return (
    <div
      ref={backdropRef}
      onClick={handleBackdropClick}
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 px-4 backdrop-blur-sm"
    >
      <div className="relative flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-paper shadow-xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-100 px-6 py-5">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${statusColor}`}>
                {template.status}
              </span>
            </div>
            <h2 className="mt-1 text-lg font-bold text-ink">{template.name}</h2>
            <p className="mt-1 text-sm text-slate-500">{template.description}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex-shrink-0 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close"
          >
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <path d="M14 4L4 14M4 4l10 10" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
            </svg>
          </button>
        </div>

        {/* Stats bar */}
        <div className="flex gap-6 border-b border-slate-100 px-6 py-3">
          <Stat value={template.metric_count} label="KPIs" />
          <Stat value={template.sample_doc_count} label="sample docs" />
          <Stat value={template.starter_question_count} label="starter questions" />
        </div>

        {/* Scrollable body */}
        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
          {/* KPIs */}
          {template.metrics.length > 0 && (
            <section>
              <h3 className="mb-3 text-xs font-bold uppercase tracking-widest text-slate-400">KPIs included</h3>
              <div className="grid gap-2 sm:grid-cols-2">
                {template.metrics.map((m) => (
                  <div key={m.name} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
                    <p className="text-sm font-semibold text-ink">{m.label || m.name}</p>
                    {m.description && (
                      <p className="mt-0.5 text-xs text-slate-500 line-clamp-2">{m.description}</p>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Starter questions */}
          {template.starter_questions.length > 0 && (
            <section>
              <h3 className="mb-3 text-xs font-bold uppercase tracking-widest text-slate-400">Starter questions</h3>
              <ul className="space-y-1.5">
                {template.starter_questions.map((q) => (
                  <li key={q} className="flex items-start gap-2 text-sm text-slate-700">
                    <span className="mt-0.5 flex-shrink-0 text-orca-amber">•</span>
                    <span>{q}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Sample corpus files */}
          {template.sample_corpus_files.length > 0 && (
            <section>
              <h3 className="mb-3 text-xs font-bold uppercase tracking-widest text-slate-400">Sample corpus docs</h3>
              <div className="flex flex-wrap gap-2">
                {template.sample_corpus_files.map((f) => (
                  <span key={f} className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600">
                    {f}
                  </span>
                ))}
              </div>
            </section>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-3 border-t border-slate-100 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50"
          >
            Close
          </button>
          <button
            type="button"
            disabled={isApplied || applying}
            onClick={() => { onSelect(template.slug); onClose(); }}
            className="rounded-xl bg-rail px-4 py-2 text-sm font-semibold text-orca-amber transition hover:bg-rail/90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {applying ? 'Applying…' : isApplied ? '✓ Current template' : 'Use this template'}
          </button>
        </div>
      </div>
    </div>
  );
}

function Stat({ value, label }: { value: number; label: string }) {
  return (
    <div className="text-center">
      <p className="text-lg font-bold text-ink">{value}</p>
      <p className="text-[11px] text-slate-500">{label}</p>
    </div>
  );
}
