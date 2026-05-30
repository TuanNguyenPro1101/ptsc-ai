/**
 * StatusBar — consolidates TrialBanner + UpgradeBanner + OfflineBanner
 * into a single smart status strip. Shows at most one message at a time,
 * prioritised: offline > trial-expired > upgrade-near-limit > trial-active.
 */
import { useState } from 'react';
import { AlertCircle, KeyRound, TrendingUp, WifiOff, X } from 'lucide-react';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

const TRIAL_DAYS = 14;
const PILOT_BYPASS = 'PILOT6MO';

function daysSince(iso?: string | null): number {
  if (!iso) return 0;
  const ms = Date.now() - new Date(iso).getTime();
  return Math.max(0, Math.floor(ms / 86_400_000));
}

function daysUntil(iso?: string | null): number {
  if (!iso) return 0;
  const ms = new Date(iso).getTime() - Date.now();
  return Math.max(0, Math.ceil(ms / 86_400_000));
}

interface Props {
  org?: OrgSummaryResponse | null;
  usage?: OrgUsageResponse | null;
  isOffline?: boolean;
  snapshotAt?: string | null;
  isChecking?: boolean;
  onRetry?: () => void;
  onActivate?: () => void;
}

type Variant = 'offline' | 'error' | 'warning' | 'info';

interface StatusMessage {
  variant: Variant;
  icon: React.ReactNode;
  text: string;
  detail?: string;
  cta?: { label: string; onClick: () => void };
  dismissible?: boolean;
}

export function StatusBar({ org, usage, isOffline, snapshotAt, isChecking, onRetry, onActivate }: Props) {
  const [dismissed, setDismissed] = useState<string | null>(null);

  const msg = resolveMessage({ org, usage, isOffline, snapshotAt, isChecking, onRetry, onActivate });
  if (!msg) return null;

  const key = msg.text.slice(0, 40);
  if (dismissed === key) return null;

  const variantCls: Record<Variant, string> = {
    offline: 'border-amber-200 bg-amber-50 text-amber-800',
    error:   'border-red-200 bg-red-50 text-red-800',
    warning: 'border-amber-200 bg-amber-50 text-amber-800',
    info:    'border-blue-200 bg-blue-50 text-blue-800',
  };

  return (
    <div
      role="status"
      aria-live="polite"
      className={`mx-3 my-2 flex items-center gap-3 rounded-lg border px-3.5 py-2 text-sm print:hidden transition-all ${variantCls[msg.variant]}`}
    >
      <span className="flex-none opacity-70">{msg.icon}</span>
      <div className="flex-1 min-w-0">
        <span className="font-medium">{msg.text}</span>
        {msg.detail && <span className="ml-1.5 text-xs opacity-80">{msg.detail}</span>}
      </div>
      {msg.cta && (
        <button
          type="button"
          onClick={msg.cta.onClick}
          className="flex-none flex items-center gap-1 rounded-md border border-current px-2.5 py-1 text-xs font-semibold hover:opacity-80 active:scale-95 transition-all whitespace-nowrap"
        >
          <KeyRound className="h-3 w-3" />
          {msg.cta.label}
        </button>
      )}
      {msg.dismissible && (
        <button
          type="button"
          onClick={() => setDismissed(key)}
          aria-label="Ẩn thông báo"
          className="flex-none opacity-50 hover:opacity-90 transition-opacity p-0.5 rounded hover:bg-black/10"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

function resolveMessage(props: Props): StatusMessage | null {
  const { org, usage, isOffline, snapshotAt, isChecking, onRetry, onActivate } = props;

  // 1. Offline — highest priority
  if (isOffline) {
    const snapshotLabel = snapshotAt
      ? `Snapshot lúc ${new Date(snapshotAt).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })}`
      : 'Đang dùng cache';
    return {
      variant: 'offline',
      icon: <WifiOff className="h-4 w-4" />,
      text: 'Backend tạm thời không khả dụng',
      detail: snapshotLabel,
      cta: onRetry ? { label: isChecking ? 'Đang thử...' : 'Thử lại', onClick: onRetry } : undefined,
    };
  }

  if (!org) return null;

  const isActivated = Boolean(org.activation_key || org.activated_at);
  const isTrialRole = String(org.role || '').toLowerCase() === 'trial';
  const hasPilotBypass = String(org.discount_code || '').toUpperCase() === PILOT_BYPASS;
  const isPilotEnded = org.plan === 'pilot_ended';
  const isTrialEnded = org.billing_status === 'trial_ended' || org.plan === 'trial_ended';

  // 2. Trial-role (activation key model)
  if (isTrialRole && !isActivated) {
    const elapsed = daysSince(org.created_at);
    const daysLeft = Math.max(0, TRIAL_DAYS - elapsed);
    const expired = elapsed >= TRIAL_DAYS;
    return {
      variant: expired ? 'error' : 'info',
      icon: <AlertCircle className="h-4 w-4" />,
      text: expired
        ? 'Thời gian dùng thử đã hết'
        : `Dùng thử — còn ${daysLeft} ngày`,
      detail: expired ? 'Nhập key kích hoạt để tiếp tục.' : undefined,
      cta: onActivate ? { label: 'Nhập key →', onClick: onActivate } : undefined,
      dismissible: !expired,
    };
  }

  // 3. Pilot / trial ended
  if (isPilotEnded || isTrialEnded) {
    return {
      variant: 'error',
      icon: <AlertCircle className="h-4 w-4" />,
      text: isPilotEnded ? 'Pilot đã kết thúc' : 'Thời gian dùng thử đã kết thúc',
      detail: 'Nâng cấp để tiếp tục truy vấn.',
      cta: onActivate ? { label: 'Nâng cấp →', onClick: onActivate } : undefined,
    };
  }

  // 4. Stripe trial — card blocked
  const isTrialing = org.billing_status === 'trialing' || org.billing_status === 'trial';
  if (isTrialing && !hasPilotBypass && !org.payment_method_added_at) {
    const elapsed = daysSince(org.created_at);
    if (elapsed >= 11) {
      return {
        variant: 'error',
        icon: <AlertCircle className="h-4 w-4" />,
        text: 'Trial đã hết hạn — Thêm card để tiếp tục.',
        cta: onActivate ? { label: 'Nâng cấp →', onClick: onActivate } : undefined,
      };
    }
    if (elapsed >= 7) {
      return {
        variant: 'warning',
        icon: <AlertCircle className="h-4 w-4" />,
        text: `Dùng thử — còn ${daysUntil(org.trial_ends_at)} ngày`,
        detail: 'Thêm phương thức thanh toán trước Day 11.',
        dismissible: true,
      };
    }
  }

  // 5. Near-limit upgrade nudge
  if (usage?.near_limit_dimensions?.length) {
    const dim = usage.near_limit_dimensions[0];
    const dimLabel: Record<string, string> = {
      queries: `${usage.usage.queries_this_month}/${usage.limits.monthly_query_limit} queries`,
      rag_docs: `${usage.usage.rag_docs_uploaded}/${usage.limits.rag_doc_limit} tài liệu`,
      seats: `${usage.usage.seats_used}/${usage.limits.seat_limit} seats`,
    };
    return {
      variant: 'warning',
      icon: <TrendingUp className="h-4 w-4" />,
      text: 'Sắp đạt giới hạn gói',
      detail: dimLabel[dim] ?? '',
      cta: onActivate ? { label: 'Nâng cấp →', onClick: onActivate } : undefined,
      dismissible: true,
    };
  }

  return null;
}
