import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

interface WorkspaceStatusCardProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  loading?: boolean;
  error?: string;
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

export function WorkspaceStatusCard({ org, usage, loading = false, error = '' }: WorkspaceStatusCardProps) {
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

  const nearLimit = usage.near_limit_dimensions || [];

  return (
    <section className="rounded-2xl border border-slate-200 bg-white/95 px-4 py-4 shadow-sm backdrop-blur">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex rounded-full bg-slate-900 px-2.5 py-1 text-[11px] font-bold uppercase tracking-[0.14em] text-white">
              {org.plan}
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
          <h3 className="mt-2 text-base font-bold text-slate-900">{org.org_name}</h3>
          <p className="mt-1 text-sm text-slate-600">
            Billing: <span className="font-semibold text-slate-800">{org.billing_status || 'trialing'}</span>
            {' · '}
            Trial đến <span className="font-semibold text-slate-800">{formatDate(org.trial_ends_at)}</span>
          </p>
        </div>

        <div className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-3 lg:min-w-[420px]">
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Queries</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {usage.usage.queries_this_month}/{usage.limits.monthly_query_limit}
            </p>
            <p className="text-xs text-slate-600">Đã dùng {formatPercent(usage.utilization.queries_ratio)}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Seats</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {usage.usage.seats_used}/{usage.limits.seat_limit}
            </p>
            <p className="text-xs text-slate-600">Đã dùng {formatPercent(usage.utilization.seats_ratio)}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">RAG Docs</p>
            <p className="mt-1 text-lg font-bold text-slate-900">
              {usage.usage.rag_docs_uploaded}/{usage.limits.rag_doc_limit}
            </p>
            <p className="text-xs text-slate-600">Đã dùng {formatPercent(usage.utilization.rag_docs_ratio)}</p>
          </div>
        </div>
      </div>

      <div className="mt-3 flex flex-col gap-2 border-t border-slate-100 pt-3 text-sm text-slate-600 lg:flex-row lg:items-center lg:justify-between">
        <p>
          Cache tiết kiệm ước tính <span className="font-semibold text-slate-900">${usage.usage.estimated_cost_saved_usd.toFixed(2)}</span> tháng này.
        </p>
        {nearLimit.length > 0 && (
          <p className="font-medium text-amber-700">
            Cần theo dõi: {nearLimit.join(', ')}
          </p>
        )}
      </div>
    </section>
  );
}
