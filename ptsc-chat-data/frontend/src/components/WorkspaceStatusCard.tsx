import { useEffect, useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import { PersonaSelector } from './PersonaSelector';
import { UsageDashboard } from './UsageDashboard';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

interface WorkspaceStatusCardProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  loading?: boolean;
  error?: string;
}

function formatDate(value?: string | null): string {
  if (!value) return 'Chưa xác định';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString('vi-VN', { year: 'numeric', month: '2-digit', day: '2-digit' });
}

export function WorkspaceStatusCard({ org, usage, loading = false, error = '' }: WorkspaceStatusCardProps) {
  // Auto-collapse on mobile after 5s so the card doesn't fill the screen; users
  // re-open it with the chevron.
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    if (loading || error) return;
    if (typeof window === 'undefined' || !window.matchMedia) return;
    if (!window.matchMedia('(max-width: 639px)').matches) return;
    const timer = window.setTimeout(() => setCollapsed(true), 5000);
    return () => window.clearTimeout(timer);
  }, [loading, error]);

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-500 shadow-sm">
        Đang tải trạng thái workspace...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 shadow-sm">
        {error}
      </div>
    );
  }

  const isTrial =
    String(org.plan || '').trim().toLowerCase() === 'trial' ||
    String(org.role || '').trim().toLowerCase() === 'trial';
  const planLabel = isTrial ? 'Dùng thử' : org.plan;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white/95 px-4 py-2.5 shadow-sm backdrop-blur">
      {/* Header: identity badges (left) + persona + collapse chevron (right) */}
      <div className="flex items-center gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <span className="inline-flex rounded-full bg-slate-900 px-2.5 py-1 text-[11px] font-bold uppercase tracking-[0.14em] text-white">
            {planLabel}
          </span>
          <span className="inline-flex rounded-full bg-cyan-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-cyan-800">
            {org.industry.replace(/_/g, ' ')}
          </span>
          {usage.upgrade_recommended && (
            <span className="inline-flex rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-semibold text-amber-800">
              Sắp chạm giới hạn
            </span>
          )}
          {/* Trial-ends / billing — kept inline, muted */}
          <span className="text-[11px] text-slate-500">
            {isTrial ? 'Dùng thử đến ' : 'Hạn '}
            <span className="font-semibold text-slate-700">{formatDate(org.trial_ends_at)}</span>
            <span className="mx-1 text-slate-300">·</span>
            {org.billing_status || 'trialing'}
          </span>
        </div>
        <div className="flex flex-none items-center gap-1.5">
          {org.industry && <PersonaSelector templateSlug={String(org.industry || '')} />}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? 'Mở rộng chi tiết sử dụng' : 'Thu gọn chi tiết sử dụng'}
            aria-expanded={!collapsed}
            className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
          >
            {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="mt-2 border-t border-slate-100 pt-1">
          <UsageDashboard usage={usage} org={org} embedded />
        </div>
      )}
    </section>
  );
}
