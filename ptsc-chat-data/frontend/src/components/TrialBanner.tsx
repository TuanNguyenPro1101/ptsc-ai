import { useState } from 'react';
import { AlertCircle, X } from 'lucide-react';
import type { OrgSummaryResponse } from '../types';

const TRIAL_DAYS = 14;

function daysRemaining(trialEndsAt: string): number {
  const end = new Date(trialEndsAt).getTime();
  const now = Date.now();
  return Math.max(0, Math.ceil((end - now) / 86_400_000));
}

interface Props {
  org: OrgSummaryResponse;
}

export function TrialBanner({ org }: Props) {
  const [dismissed, setDismissed] = useState(false);

  const isTrialing = org.billing_status === 'trialing' || org.billing_status === 'trial';
  const isExpired = org.billing_status === 'trial_ended' || org.plan === 'trial_ended';

  if (dismissed || (!isTrialing && !isExpired)) return null;

  const remaining = org.trial_ends_at ? daysRemaining(org.trial_ends_at) : 0;
  const consumedPct = Math.min(100, Math.round(((TRIAL_DAYS - remaining) / TRIAL_DAYS) * 100));

  const urgent = isExpired || remaining === 0;
  const warning = !urgent && remaining <= 3;

  const wrapCls = urgent
    ? 'bg-red-50 border-red-200 text-red-800'
    : warning
    ? 'bg-amber-50 border-amber-200 text-amber-800'
    : 'bg-blue-50 border-blue-200 text-blue-800';

  const barCls = urgent ? 'bg-red-500' : warning ? 'bg-amber-400' : 'bg-blue-500';

  const headline = isExpired
    ? 'Thời gian dùng thử đã kết thúc. Thêm phương thức thanh toán để tiếp tục.'
    : `Bạn đang dùng thử Growth — còn ${remaining} ngày`;

  return (
    <div className={`mx-4 my-2 rounded-lg border px-4 py-2.5 flex items-center gap-3 print:hidden ${wrapCls}`}>
      <AlertCircle className="h-4 w-4 flex-none opacity-70" />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-bold uppercase tracking-wider opacity-60">Trial</span>
          <span className="text-sm font-medium">{headline}</span>
        </div>
        {!isExpired && (
          <div className="mt-1 w-full max-w-xs bg-black/10 rounded-full h-1 overflow-hidden">
            <div className={`h-full rounded-full ${barCls}`} style={{ width: `${consumedPct}%` }} />
          </div>
        )}
      </div>
      <a
        href="/dashboard/billing/upgrade"
        className="flex-none rounded-md border border-current px-2.5 py-1 text-xs font-semibold hover:opacity-80 transition-opacity whitespace-nowrap"
      >
        Thêm thanh toán
      </a>
      <button
        type="button"
        onClick={() => setDismissed(true)}
        aria-label="Ẩn thông báo dùng thử"
        className="flex-none opacity-50 hover:opacity-90 transition-opacity"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
