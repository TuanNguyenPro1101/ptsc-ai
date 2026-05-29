import { useState } from 'react';
import { AlertCircle, X, KeyRound } from 'lucide-react';
import type { OrgSummaryResponse } from '../types';

const TRIAL_DAYS = 14;
const TRIAL_QUERY_WARNING = 30;
const TRIAL_QUERY_LIMIT = 50;
const PILOT_BYPASS_DISCOUNT = 'PILOT6MO';

function daysSinceCreated(createdAt: string): number {
  const created = new Date(createdAt).getTime();
  const now = Date.now();
  return Math.max(0, Math.floor((now - created) / 86_400_000));
}

function daysRemaining(trialEndsAt: string): number {
  const end = new Date(trialEndsAt).getTime();
  const now = Date.now();
  return Math.max(0, Math.ceil((end - now) / 86_400_000));
}

interface Props {
  org: OrgSummaryResponse;
  onActivateClick?: () => void;
}

export function TrialBanner({ org, onActivateClick }: Props) {
  const [dismissed, setDismissed] = useState(false);

  // Activation key model: show banner for trial-role users (not yet activated)
  const isTrialRole = String(org.role || '').trim().toLowerCase() === 'trial';
  const isActivated = Boolean(org.activation_key || org.activated_at);
  // Activated / paid orgs never see any trial banner (key prompt or countdown).
  if (isActivated || String(org.plan || '').trim().toLowerCase() === 'active') return null;
  if (isTrialRole && !isActivated) {
    const elapsedDays = org.created_at ? daysSinceCreated(org.created_at) : 0;
    const daysLeft = Math.max(0, TRIAL_DAYS - elapsedDays);
    const isExpired = elapsedDays >= TRIAL_DAYS;
    const urgent = isExpired;
    const wrapCls = urgent
      ? 'bg-red-50 border-red-200 text-red-800'
      : 'bg-blue-50 border-blue-200 text-blue-800';
    return (
      <div className={`mx-4 my-2 rounded-lg border px-4 py-2.5 flex items-center gap-3 print:hidden ${wrapCls}`}>
        <AlertCircle className="h-4 w-4 flex-none opacity-70" />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium">
              {isExpired
                ? 'Thời gian dùng thử đã hết — Nhập key kích hoạt để tiếp tục.'
                : `Bạn đang dùng thử ORCA — còn ${daysLeft} ngày`}
            </span>
          </div>
        </div>
        {onActivateClick && (
          <button
            type="button"
            onClick={onActivateClick}
            className="flex-none flex items-center gap-1 rounded-md border border-current px-2.5 py-1 text-xs font-semibold hover:opacity-80 transition-opacity whitespace-nowrap"
          >
            <KeyRound className="h-3.5 w-3.5" />
            Nhập key →
          </button>
        )}
      </div>
    );
  }

  const isTrialing = org.billing_status === 'trialing' || org.billing_status === 'trial';
  const isTrialEnded = org.billing_status === 'trial_ended' || org.plan === 'trial_ended';
  const isPilotEnded = org.plan === 'pilot_ended';
  const hasPilotBypass = String(org.discount_code || '').trim().toUpperCase() === PILOT_BYPASS_DISCOUNT;
  const trialCount = Number(org.trial_query_count || 0);
  const elapsedDays = org.created_at ? daysSinceCreated(org.created_at) : 0;
  const needsCardSoon = isTrialing && !hasPilotBypass && !org.payment_method_added_at && elapsedDays >= 7 && elapsedDays < 11;
  const cardBlocked = isTrialing && !hasPilotBypass && !org.payment_method_added_at && elapsedDays >= 11;
  const queryWarn = isTrialing && !hasPilotBypass && trialCount >= TRIAL_QUERY_WARNING;

  if (dismissed || (!isTrialing && !isTrialEnded && !isPilotEnded && !cardBlocked)) return null;

  const remaining = org.trial_ends_at ? daysRemaining(org.trial_ends_at) : 0;
  const consumedPct = Math.min(100, Math.round(((TRIAL_DAYS - remaining) / TRIAL_DAYS) * 100));

  const urgent = isTrialEnded || isPilotEnded || cardBlocked || remaining === 0;
  const warning = !urgent && (remaining <= 3 || queryWarn || needsCardSoon);

  const wrapCls = urgent
    ? 'bg-red-50 border-red-200 text-red-800'
    : warning
    ? 'bg-amber-50 border-amber-200 text-amber-800'
    : 'bg-blue-50 border-blue-200 text-blue-800';

  const barCls = urgent ? 'bg-red-500' : warning ? 'bg-amber-400' : 'bg-blue-500';

  const headline = isPilotEnded
    ? 'Pilot đã kết thúc — Nâng cấp để tiếp tục truy vấn.'
    : isTrialEnded
    ? 'Thời gian dùng thử đã kết thúc. Thêm phương thức thanh toán để tiếp tục.'
    : cardBlocked
    ? 'Trial đã hết hạn — Thêm card để tiếp tục.'
    : queryWarn
    ? `Bạn đã dùng ${Math.min(trialCount, TRIAL_QUERY_LIMIT)}/${TRIAL_QUERY_LIMIT} câu trial`
    : `Bạn đang dùng thử Growth — còn ${remaining} ngày`;

  const detail = isPilotEnded
    ? 'Bạn vẫn có thể đăng nhập và xem dashboard, nhưng truy vấn mới hiện đang bị khóa.'
    : cardBlocked
    ? 'Bạn cần thêm phương thức thanh toán để tiếp tục truy vấn.'
    : needsCardSoon
    ? 'Vui lòng thêm phương thức thanh toán để tiếp tục sau Day 11.'
    : queryWarn
    ? 'Bạn đang tiến gần giới hạn trial. Sau 50 câu, truy vấn mới sẽ bị chặn.'
    : null;

  return (
    <div className={`mx-4 my-2 rounded-lg border px-4 py-2.5 flex items-center gap-3 print:hidden ${wrapCls}`}>
      <AlertCircle className="h-4 w-4 flex-none opacity-70" />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-bold uppercase tracking-wider opacity-60">Trial</span>
          <span className="text-sm font-medium">{headline}</span>
        </div>
        {detail ? <p className="mt-1 text-xs opacity-85">{detail}</p> : null}
        {!isTrialEnded && !isPilotEnded && !cardBlocked && (
          <div className="mt-1 w-full max-w-xs bg-black/10 rounded-full h-1 overflow-hidden">
            <div className={`h-full rounded-full ${barCls}`} style={{ width: `${consumedPct}%` }} />
          </div>
        )}
      </div>
      {onActivateClick && (
        <button
          type="button"
          onClick={onActivateClick}
          className="flex-none flex items-center gap-1 rounded-md border border-current px-2.5 py-1 text-xs font-semibold hover:opacity-80 transition-opacity whitespace-nowrap"
        >
          <KeyRound className="h-3.5 w-3.5" />
          Nhập key →
        </button>
      )}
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
