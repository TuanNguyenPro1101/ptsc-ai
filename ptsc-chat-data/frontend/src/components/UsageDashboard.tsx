import { X, Download, Info, TrendingUp, Database, Users, Zap } from 'lucide-react';
import {
  RadialBarChart,
  RadialBar,
  ResponsiveContainer,
  Tooltip,
} from 'recharts';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

const TRIAL_QUERY_LIMIT = 50;
const MANUAL_MINUTES_SAVED_PER_QUERY = 30;
const ANALYST_HOURLY_VALUE_USD = 25;

interface Props {
  usage: OrgUsageResponse;
  org: OrgSummaryResponse;
  onClose?: () => void;
  /** Rendered inside the workspace card (hides the standalone header/close). */
  embedded?: boolean;
}

function pct(ratio: number) {
  return Math.min(100, Math.round(ratio * 100));
}

function fmtNum(n: number) {
  return n.toLocaleString('vi-VN');
}

function formatHours(hours: number) {
  return new Intl.NumberFormat('vi-VN', { maximumFractionDigits: hours < 10 ? 1 : 0 }).format(hours);
}

function formatUsd(amount: number) {
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0, style: 'currency', currency: 'USD' }).format(amount);
}

function RadialMeter({ ratio, label, icon, color }: { ratio: number; label: string; icon: React.ReactNode; color: string }) {
  const value = pct(ratio);
  const data = [{ name: label, value, fill: color }];
  const textColor = ratio >= 0.9 ? '#dc2626' : ratio >= 0.8 ? '#d97706' : color;

  return (
    <div className="flex min-h-[136px] min-w-0 flex-col items-center justify-start gap-2">
      <div className="relative h-24 w-24 flex-none">
        <ResponsiveContainer width="100%" height="100%">
          <RadialBarChart cx="50%" cy="50%" innerRadius="65%" outerRadius="100%" startAngle={90} endAngle={-270} data={data} barSize={10}>
            <RadialBar background={{ fill: '#e2e8f0' }} dataKey="value" cornerRadius={6} />
            <Tooltip formatter={(v: number) => [`${v}%`, label]} contentStyle={{ fontSize: 12 }} />
          </RadialBarChart>
        </ResponsiveContainer>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span style={{ color: textColor }} className="text-sm font-bold">{value}%</span>
        </div>
      </div>
      <div className="flex items-center justify-center gap-1 text-center text-xs font-medium text-slate-600">
        {icon}
        <span>{label}</span>
      </div>
    </div>
  );
}

function DisabledMeter({ label, value, caption, icon }: { label: string; value: string; caption: string; icon: React.ReactNode }) {
  return (
    <div className="flex min-h-[136px] min-w-0 flex-col items-center justify-start gap-2">
      <div className="relative flex h-24 w-24 flex-none items-center justify-center rounded-full border-[10px] border-slate-100">
        <span className="text-base font-bold text-slate-400">{value}</span>
      </div>
      <div className="flex items-center justify-center gap-1 text-center text-xs font-medium text-slate-500">
        {icon}
        <span>{label}</span>
      </div>
      <span className="text-center text-[10px] leading-tight text-slate-400">{caption}</span>
    </div>
  );
}

export function UsageDashboard({ usage, org, onClose, embedded = false }: Props) {
  const { limits, utilization, near_limit_dimensions, upgrade_recommended } = usage;
  const u = usage.usage;

  const isTrial =
    String(org.plan || '').trim().toLowerCase() === 'trial' ||
    String(org.role || '').trim().toLowerCase() === 'trial';
  const queryLimit = isTrial ? TRIAL_QUERY_LIMIT : limits.monthly_query_limit;
  const queriesRatio = queryLimit > 0 ? Math.min(1, u.queries_this_month / queryLimit) : 0;
  const ragUnavailable = isTrial || Number(limits.rag_doc_limit || 0) === 0;
  const inviteDisabled = isTrial || Number(limits.seat_limit || 0) <= 1;

  const hoursSaved = (u.queries_this_month * MANUAL_MINUTES_SAVED_PER_QUERY) / 60;
  const valueSavedUsd = hoursSaved * ANALYST_HOURLY_VALUE_USD;
  const methodology = `Ước tính bảo thủ: mỗi truy vấn ORCA thay cho khoảng ${MANUAL_MINUTES_SAVED_PER_QUERY} phút tổng hợp, truy vấn, đối chiếu số liệu và viết insight thủ công. Giá trị quy đổi theo ${formatUsd(ANALYST_HOURLY_VALUE_USD)}/giờ phân tích.`;

  function exportUsageCsv() {
    const rows = [
      ['Metric', 'Used', 'Limit', 'Utilization %'],
      ['Queries (tháng này)', u.queries_this_month, queryLimit, pct(queriesRatio)],
      ['RAG Docs', u.rag_docs_uploaded, ragUnavailable ? 'N/A' : limits.rag_doc_limit, ragUnavailable ? '-' : pct(utilization.rag_docs_ratio)],
      ['Seats', u.seats_used, inviteDisabled ? 'N/A' : limits.seat_limit, inviteDisabled ? '-' : pct(utilization.seats_ratio)],
      ['Estimated hours saved', hoursSaved.toFixed(1), '-', '-'],
      ['Estimated value saved (USD)', valueSavedUsd.toFixed(0), '-', '-'],
    ];
    const csv = rows.map((r) => r.join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `orca-usage-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className={embedded ? '' : 'border border-slate-200 rounded-xl bg-white shadow-sm print:hidden'}>
      {!embedded && (
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-cyan-600" />
            <span className="text-sm font-semibold text-slate-800">Tổng quan sử dụng</span>
            {upgrade_recommended && (
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-700">Nên nâng cấp</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={exportUsageCsv} className="flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 transition-colors">
              <Download className="h-3 w-3" />
              Xuất CSV
            </button>
            {onClose && (
              <button type="button" onClick={onClose} aria-label="Đóng usage dashboard" className="text-slate-400 hover:text-slate-600 transition-colors">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      )}

      {/* Radial meters */}
      <div className={`grid grid-cols-3 items-start gap-2 sm:gap-4 ${embedded ? 'pt-2 pb-4' : 'px-5 py-4 border-b border-slate-100'}`}>
        <RadialMeter ratio={queriesRatio} label="Truy vấn" icon={<Zap className="h-3 w-3" />} color="#0891b2" />
        {ragUnavailable ? (
          <DisabledMeter label="RAG Docs" value="—" caption="Không khả dụng" icon={<Database className="h-3 w-3" />} />
        ) : (
          <RadialMeter ratio={utilization.rag_docs_ratio} label="RAG Docs" icon={<Database className="h-3 w-3" />} color="#7c3aed" />
        )}
        {inviteDisabled ? (
          <DisabledMeter label="Thành viên" value={String(u.seats_used)} caption="Không mời thành viên" icon={<Users className="h-3 w-3" />} />
        ) : (
          <RadialMeter ratio={utilization.seats_ratio} label="Thành viên" icon={<Users className="h-3 w-3" />} color="#059669" />
        )}
      </div>

      {/* Detail rows */}
      <div className="grid grid-cols-3 gap-px bg-slate-100 text-xs">
        {[
          { label: 'Truy vấn tháng này', used: fmtNum(u.queries_this_month), limit: fmtNum(queryLimit), near: near_limit_dimensions.includes('queries') },
          { label: 'Tài liệu RAG', used: ragUnavailable ? '—' : fmtNum(u.rag_docs_uploaded), limit: ragUnavailable ? 'N/A' : fmtNum(limits.rag_doc_limit), near: !ragUnavailable && near_limit_dimensions.includes('rag_docs') },
          { label: 'Thành viên', used: fmtNum(u.seats_used), limit: inviteDisabled ? 'N/A' : fmtNum(limits.seat_limit), near: !inviteDisabled && near_limit_dimensions.includes('seats') },
        ].map((row) => (
          <div key={row.label} className="min-h-[68px] bg-white px-4 py-3">
            <div className={`font-medium ${row.near ? 'text-amber-700' : 'text-slate-700'}`}>{row.label}</div>
            <div className="text-slate-900 font-semibold mt-0.5">
              {row.used} <span className="text-slate-400 font-normal">/ {row.limit}</span>
            </div>
          </div>
        ))}
      </div>

      {/* Time/value saved footer with methodology tooltip */}
      <div className="flex flex-col items-start justify-between gap-2 px-2 py-3 text-xs text-slate-600 sm:flex-row sm:items-center sm:gap-3">
        <span className="min-w-0">
          Dựa trên <strong className="text-slate-800">{fmtNum(u.queries_this_month)}</strong> truy vấn tháng này
        </span>
        <span className="inline-flex items-center gap-1 font-medium text-emerald-700 sm:text-right">
          Đã tiết kiệm {formatHours(hoursSaved)} giờ ~ {formatUsd(valueSavedUsd)}
          <span className="group relative inline-flex">
            <Info className="h-3.5 w-3.5 cursor-help text-slate-400 hover:text-slate-600" aria-hidden="true" />
            <span role="tooltip" className="pointer-events-none absolute bottom-full right-0 z-20 mb-1.5 hidden w-64 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] font-normal leading-relaxed text-slate-600 shadow-lg group-hover:block">
              <span className="mb-0.5 block font-semibold text-slate-800">Cách tính</span>
              {methodology}
            </span>
          </span>
        </span>
      </div>
    </div>
  );
}
