import { useEffect, useState } from 'react';
import { BarChart2, ChevronDown, ChevronUp } from 'lucide-react';
import { PersonaSelector } from './PersonaSelector';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

interface WorkspaceStatusCardProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  loading?: boolean;
  error?: string;
  onToggleDetails?: () => void;
  detailsOpen?: boolean;
}

function formatPercent(value: number): string {
  return `${Math.round((Number(value) || 0) * 100)}%`;
}

function formatDate(value?: string | null): string {
  if (!value) return 'Chưa xác định';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString('vi-VN', { year: 'numeric', month: '2-digit', day: '2-digit' });
}

export function WorkspaceStatusCard({
  org,
  usage,
  loading = false,
  error = '',
  onToggleDetails,
  detailsOpen = false,
}: WorkspaceStatusCardProps) {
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
  // Trial entitlement (display-only): 50 queries, no RAG, no member invite.
  const TRIAL_QUERY_LIMIT = 50;
  const queryLimit = isTrial ? TRIAL_QUERY_LIMIT : usage.limits.monthly_query_limit;
  const ragUnavailable = isTrial || Number(usage.limits.rag_doc_limit || 0) === 0;
  const inviteDisabled = isTrial || Number(usage.limits.seat_limit || 0) <= 1;
  const nearLimit = usage.near_limit_dimensions || [];
  const planLabel = isTrial ? 'Dùng thử' : org.plan;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white/95 px-4 py-2.5 shadow-sm backdrop-blur">
      {/* Header: identity badges (left) + controls (right) */}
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
        </div>
        <div className="flex flex-none items-center gap-1.5">
          {org.industry && <PersonaSelector templateSlug={String(org.industry || '')} />}
          {onToggleDetails && (
            <button
              type="button"
              onClick={onToggleDetails}
              aria-pressed={detailsOpen}
              className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                detailsOpen
                  ? 'border-cyan-300 bg-cyan-50 text-cyan-700'
                  : 'border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
              title="Xem chi tiết sử dụng"
            >
              <BarChart2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Chi tiết</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? 'Mở rộng thông tin workspace' : 'Thu gọn thông tin workspace'}
            aria-expanded={!collapsed}
            className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
          >
            {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <>
          <p className="mt-2 text-xs text-slate-500">
            {isTrial ? 'Dùng thử đến ' : 'Trial đến '}
            <span className="font-semibold text-slate-700">{formatDate(org.trial_ends_at)}</span>
            <span className="text-slate-300"> · </span>
            Billing: <span className="font-semibold text-slate-700">{org.billing_status || 'trialing'}</span>
          </p>

          <div className="mt-2.5 grid grid-cols-3 gap-2">
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Truy vấn</p>
              <p className="mt-1 text-lg font-bold text-slate-900">
                {usage.usage.queries_this_month}/{queryLimit}
              </p>
              <p className="text-xs text-slate-600">
                {isTrial
                  ? `Còn ${Math.max(0, queryLimit - usage.usage.queries_this_month)} câu`
                  : `Đã dùng ${formatPercent(usage.utilization.queries_ratio)}`}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Thành viên</p>
              <p className="mt-1 text-lg font-bold text-slate-900">
                {inviteDisabled ? usage.usage.seats_used : `${usage.usage.seats_used}/${usage.limits.seat_limit}`}
              </p>
              <p className="text-xs text-slate-600">
                {inviteDisabled ? 'Không mời thành viên' : `Đã dùng ${formatPercent(usage.utilization.seats_ratio)}`}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Tài liệu RAG</p>
              {ragUnavailable ? (
                <>
                  <p className="mt-1 text-lg font-bold text-slate-400">—</p>
                  <p className="text-xs text-slate-500">Không khả dụng</p>
                </>
              ) : (
                <>
                  <p className="mt-1 text-lg font-bold text-slate-900">
                    {usage.usage.rag_docs_uploaded}/{usage.limits.rag_doc_limit}
                  </p>
                  <p className="text-xs text-slate-600">Đã dùng {formatPercent(usage.utilization.rag_docs_ratio)}</p>
                </>
              )}
            </div>
          </div>

          <div className="mt-2.5 flex flex-col gap-1 border-t border-slate-100 pt-2.5 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
            <p>
              Cache tiết kiệm ước tính{' '}
              <span className="font-semibold text-slate-900">${usage.usage.estimated_cost_saved_usd.toFixed(2)}</span>{' '}
              tháng này.
            </p>
            {nearLimit.length > 0 && (
              <p className="font-medium text-amber-700">Cần theo dõi: {nearLimit.join(', ')}</p>
            )}
          </div>
        </>
      )}
    </section>
  );
}
