import { useState } from 'react';
import { Search, X } from 'lucide-react';
import { InvestigationCard } from './InvestigationCard';

interface Props {
  metric: string;
  period: string;
  /** Only render when the result is fully loaded (latency_ms > 0). */
  ready?: boolean;
}

export function InvestigationTrigger({ metric, period, ready = true }: Props) {
  const [open, setOpen] = useState(false);

  // Don't render until the result is complete
  if (!ready) return null;

  if (open) {
    return (
      <div className="relative">
        <button
          type="button"
          onClick={() => setOpen(false)}
          aria-label="Đóng điều tra nguyên nhân"
          className="absolute right-2 top-2 z-10 rounded-full p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
        >
          <X className="h-4 w-4" />
        </button>
        <InvestigationCard defaultMetric={metric} defaultPeriod={period} />
      </div>
    );
  }

  return (
    // Floating bubble — fixed to bottom-right of the result panel scroll area
    <div className="sticky bottom-4 flex justify-end pr-2 pointer-events-none">
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Điều tra nguyên nhân"
        className="pointer-events-auto inline-flex items-center gap-2 rounded-full border border-blue-200 bg-white px-4 py-2.5 text-sm font-semibold text-blue-700 shadow-lg ring-1 ring-blue-100 transition-all hover:bg-blue-50 hover:shadow-xl active:scale-95 print:hidden"
      >
        <Search className="h-4 w-4 flex-none" />
        Điều tra nguyên nhân
      </button>
    </div>
  );
}
