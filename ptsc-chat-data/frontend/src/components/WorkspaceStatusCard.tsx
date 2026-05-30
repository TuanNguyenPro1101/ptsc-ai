import { useState } from 'react';
import { ChevronDown, ChevronUp, BarChart3 } from 'lucide-react';
import { PersonaSelector } from './PersonaSelector';
import { UsageDashboard } from './UsageDashboard';
import { Badge } from './ui/badge';
import { Skeleton } from './ui/skeleton';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

interface WorkspaceStatusCardProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  loading?: boolean;
  error?: string;
  personaStorageKey?: string;
  onManage?: () => void;
}

function formatDate(value?: string | null): string {
  if (!value) return 'Chưa xác định';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString('vi-VN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  });
}

export function WorkspaceStatusCard({
  org,
  usage,
  loading = false,
  error = '',
  personaStorageKey,
}: WorkspaceStatusCardProps) {
  const [collapsed, setCollapsed] = useState(true);

  if (loading) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm">
        <Skeleton className="h-2 w-2 rounded-full" />
        <Skeleton className="h-3 w-32" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
        {error}
      </div>
    );
  }

  const isTrial =
    String(org.plan || '').toLowerCase() === 'trial' ||
    String(org.role || '').toLowerCase() === 'trial';
  // Đã activate bằng key → không còn là trial dù billing_status vẫn là "trialing"
  const isActivated = Boolean(org.activation_key || org.activated_at);
  const effectivelyTrial = isTrial && !isActivated;
  const planLabel = isActivated
    ? (org.tier ? org.tier.charAt(0).toUpperCase() + org.tier.slice(1) : 'Active')
    : effectivelyTrial ? 'Trial' : (org.plan || 'Free');
  const queryLimit = effectivelyTrial ? 50 : usage.limits.monthly_query_limit;
  const queryUsed = usage.usage.queries_this_month;
  const usagePct = queryLimit > 0 ? Math.min(100, Math.round((queryUsed / queryLimit) * 100)) : 0;
  const nearLimit = usagePct >= 80;

  return (
    <section className="rounded-xl border border-slate-200 bg-white/95 px-3 py-2 shadow-sm backdrop-blur">
      {/* Compact single row */}
      <div className="flex items-center gap-2">
        {/* Plan badge — shadcn Badge */}
        <Badge variant={effectivelyTrial ? 'info' : 'default'} className="flex-none text-[10px] tracking-wider uppercase">
          {planLabel}
        </Badge>

        {/* Persona selector */}
        {org.industry && (
          <div className="flex min-w-0 flex-1 items-center gap-1">
            <span className="hidden text-[10px] font-semibold uppercase tracking-wider text-slate-400 sm:inline">
              Góc nhìn
            </span>
            <PersonaSelector
              templateSlug={String(org.industry || '')}
              storageKey={personaStorageKey}
            />
          </div>
        )}

        {/* Usage mini bar */}
        {collapsed && (
          <div className="flex-none flex items-center gap-1.5">
            <div className="hidden sm:flex items-center gap-1">
              <BarChart3 className="h-3 w-3 text-slate-400" />
              <span
                className={`text-[10px] font-semibold tabular-nums ${
                  nearLimit ? 'text-amber-600' : 'text-slate-500'
                }`}
              >
                {queryUsed}/{queryLimit}
              </span>
            </div>
            {/* Mini progress bar */}
            <div className="hidden sm:block w-12 h-1 rounded-full bg-slate-100 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  nearLimit ? 'bg-amber-400' : 'bg-cyan-400'
                }`}
                style={{ width: `${usagePct}%` }}
              />
            </div>
          </div>
        )}

        <button
          type="button"
          onClick={() => setCollapsed((v) => !v)}
          aria-label={collapsed ? 'Mở rộng chi tiết sử dụng' : 'Thu gọn chi tiết sử dụng'}
          aria-expanded={!collapsed}
          className="flex-none rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 active:scale-95 transition-all"
        >
          {collapsed ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronUp className="h-3.5 w-3.5" />
          )}
        </button>
      </div>

      {/* Expanded detail */}
      {!collapsed && (
        <div className="mt-2 border-t border-slate-100 pt-2 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-slate-500">
              {isActivated ? (
                org.pilot_expires_at ? (
                  <>Hạn pilot <span className="font-semibold text-slate-700">{formatDate(org.pilot_expires_at)}</span></>
                ) : org.activated_at ? (
                  <>Kích hoạt lúc <span className="font-semibold text-slate-700">{formatDate(org.activated_at)}</span></>
                ) : (
                  <span className="text-emerald-600 font-medium">Đã kích hoạt</span>
                )
              ) : effectivelyTrial ? (
                <>Dùng thử đến <span className="font-semibold text-slate-700">{formatDate(org.trial_ends_at)}</span></>
              ) : (
                <>Hạn <span className="font-semibold text-slate-700">{formatDate(org.trial_ends_at)}</span></>
              )}
            </span>
          </div>
          <UsageDashboard usage={usage} org={org} embedded />
        </div>
      )}
    </section>
  );
}
