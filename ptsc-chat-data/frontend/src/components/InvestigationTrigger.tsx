import { useState, useEffect } from 'react';
import { Search, X } from 'lucide-react';
import { InvestigationCard } from './InvestigationCard';

interface Props {
  metric: string;
  period: string;
  autoRunBlockedMessage?: string | null;
  /** Only render when the result is fully loaded (latency_ms > 0). */
  ready?: boolean;
}

export function InvestigationTrigger({ metric, period, autoRunBlockedMessage, ready = true }: Props) {
  const [open, setOpen] = useState(false);

  // Close on Escape or before-print event
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    const onPrint = () => setOpen(false);
    document.addEventListener('keydown', onKey);
    window.addEventListener('orca:before-print', onPrint);
    return () => {
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('orca:before-print', onPrint);
    };
  }, [open]);

  // Lock body scroll when modal open
  useEffect(() => {
    if (open) {
      document.body.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
    }
    return () => { document.body.style.overflow = ''; };
  }, [open]);

  if (!ready) return null;

  return (
    <>
      {/* Floating bubble — sticky bottom-right of scroll area */}
      <div className="sticky bottom-4 flex justify-end pr-2 pointer-events-none print:hidden">
        <button
          type="button"
          onClick={() => setOpen(true)}
          aria-label="Điều tra nguyên nhân"
          className="pointer-events-auto inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white px-4 py-2.5 text-sm font-semibold text-blue-700 shadow-lg ring-1 ring-blue-100 transition-all hover:bg-blue-50 hover:shadow-xl active:scale-95"
        >
          <Search className="h-4 w-4 flex-none" />
          Điều tra nguyên nhân
        </button>
      </div>

      {/* Modal overlay */}
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 print:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Điều tra nguyên nhân"
        >
          {/* Backdrop */}
          <div
            className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm"
            onClick={() => setOpen(false)}
            aria-hidden="true"
          />

          {/* Panel */}
          <div className="relative z-10 w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl bg-white shadow-2xl">
            {/* Header */}
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
              <div className="flex items-center gap-2">
                <Search className="h-4 w-4 text-blue-600" />
                <h2 className="text-sm font-bold text-slate-900">Điều tra nguyên nhân</h2>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Đóng"
                className="rounded-full p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Content */}
            <div className="p-5">
              <InvestigationCard
                defaultMetric={metric}
                defaultPeriod={period}
                autoRunBlockedMessage={autoRunBlockedMessage}
              />
            </div>
          </div>
        </div>
      )}
    </>
  );
}
