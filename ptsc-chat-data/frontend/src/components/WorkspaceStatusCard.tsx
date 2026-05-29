import { useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import { PersonaSelector } from './PersonaSelector';
import { UsageDashboard } from './UsageDashboard';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

interface WorkspaceStatusCardProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  loading?: boolean;
  error?: string;
  personaStorageKey?: string;
  /** Open the Workspace Hub modal (replaces the old "Mở setup" link). */
  onManage?: () => void;
}

function formatDate(value?: string | null): string {
  if (!value) return 'Chưa xác định';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString('vi-VN', { year: 'numeric', month: '2-digit', day: '2-digit' });
}

export function WorkspaceStatusCard({ org, usage, loading = false, error = '', personaStorageKey, onManage }: WorkspaceStatusCardProps) {
  const [collapsed, setCollapsed] = useState(true);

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
  const queryLimit = isTrial ? 50 : usage.limits.monthly_query_limit;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white/95 px-3 py-2 shadow-sm backdrop-blur sm:px-4 sm:py-2.5">
      {/* Header: badges (left) + compact query count + collapse chevron (right) */}
      <div className="flex items-center gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          <span className="inline-flex rounded-full bg-slate-900 px-2.5 py-1 text-[11px] font-bold uppercase tracking-[0.12em] text-white">
            {planLabel}
          </span>
          <span className="hidden rounded-full bg-cyan-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.1em] text-cyan-800 sm:inline-flex">
            {org.industry.replace(/_/g, ' ')}
          </span>
          {usage.upgrade_recommended && (
            <span className="inline-flex rounded-full bg-amber-100 px-2 py-1 text-[10px] font-semibold text-amber-800">
              Sắp giới hạn
            </span>
          )}
          {collapsed && (
            <span className="text-xs font-medium text-slate-500">
              {usage.usage.queries_this_month}/{queryLimit} truy vấn
            </span>
          )}
        </div>
        {onManage && (
          <button
            type="button"
            onClick={onManage}
            className="inline-flex items-center rounded-lg border border-cyan-200 bg-cyan-50 px-2.5 py-1 text-[11px] font-semibold text-cyan-800 transition-colors hover:bg-cyan-100"
          >
            Quản lý workspace
          </button>
        )}
        <button
          type="button"
          onClick={() => setCollapsed((v) => !v)}
          aria-label={collapsed ? 'Mở rộng chi tiết sử dụng' : 'Thu gọn chi tiết sử dụng'}
          aria-expanded={!collapsed}
          className="flex-none rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
        >
          {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
        </button>
      </div>

      {/* Persona is always visible (not gated behind the collapse) so the
          analysis lens stays discoverable. */}
      {org.industry && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">Góc nhìn</span>
          <PersonaSelector templateSlug={String(org.industry || '')} storageKey={personaStorageKey} />
        </div>
      )}

      {!collapsed && (
        <div className="mt-2 border-t border-slate-100 pt-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] text-slate-500">
              {isTrial ? 'Dùng thử đến ' : 'Hạn '}
              <span className="font-semibold text-slate-700">{formatDate(org.trial_ends_at)}</span>
              <span className="mx-1 text-slate-300">·</span>
              {org.billing_status || 'trialing'}
            </span>
          </div>
          <UsageDashboard usage={usage} org={org} embedded />
        </div>
      )}
    </section>
  );
}
