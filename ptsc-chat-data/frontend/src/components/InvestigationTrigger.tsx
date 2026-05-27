import { useState } from 'react';
import { InvestigationCard } from './InvestigationCard';

interface Props {
  metric: string;
  period: string;
}

export function InvestigationTrigger({ metric, period }: Props) {
  const [open, setOpen] = useState(false);

  if (open) {
    return <InvestigationCard defaultMetric={metric} defaultPeriod={period} />;
  }

  return (
    <div className="flex justify-start">
      <button
        onClick={() => setOpen(true)}
        className="px-4 py-2 text-sm font-medium text-blue-700 bg-blue-50 border border-blue-200 rounded-lg hover:bg-blue-100 transition-colors"
      >
        🔍 Điều tra nguyên nhân
      </button>
    </div>
  );
}
