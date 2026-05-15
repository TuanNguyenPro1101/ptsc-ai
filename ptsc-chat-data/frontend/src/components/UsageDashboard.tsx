import { X, Download, TrendingUp, Database, Users, Zap } from 'lucide-react';
import {
  RadialBarChart,
  RadialBar,
  ResponsiveContainer,
  Tooltip,
} from 'recharts';
import type { OrgUsageResponse } from '../types';

interface Props {
  usage: OrgUsageResponse;
  onClose: () => void;
}

function pct(ratio: number) {
  return Math.min(100, Math.round(ratio * 100));
}

function fmtNum(n: number) {
  return n.toLocaleString('vi-VN');
}

function RadialMeter({ ratio, label, icon, color }: { ratio: number; label: string; icon: React.ReactNode; color: string }) {
  const value = pct(ratio);
  const data = [{ name: label, value, fill: color }];
  const textColor = ratio >= 0.9 ? '#dc2626' : ratio >= 0.8 ? '#d97706' : color;

  return (
    <div className="flex flex-col items-center gap-1">
      <div className="relative w-24 h-24">
        <ResponsiveContainer width="100%" height="100%">
          <RadialBarChart
            cx="50%"
            cy="50%"
            innerRadius="65%"
            outerRadius="100%"
            startAngle={90}
            endAngle={-270}
            data={data}
            barSize={10}
          >
            <RadialBar
              background={{ fill: '#e2e8f0' }}
              dataKey="value"
              cornerRadius={6}
            />
            <Tooltip
              formatter={(v: number) => [`${v}%`, label]}
              contentStyle={{ fontSize: 12 }}
            />
          </RadialBarChart>
        </ResponsiveContainer>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span style={{ color: textColor }} className="text-[11px] font-bold">{value}%</span>
        </div>
      </div>
      <div className="flex items-center gap-1 text-xs text-slate-600">
        {icon}
        <span>{label}</span>
      </div>
    </div>
  );
}

function exportUsageCsv(usage: OrgUsageResponse) {
  const rows = [
    ['Metric', 'Used', 'Limit', 'Utilization %'],
    ['Queries (tháng này)', usage.usage.queries_this_month, usage.limits.monthly_query_limit, pct(usage.utilization.queries_ratio)],
    ['RAG Docs', usage.usage.rag_docs_uploaded, usage.limits.rag_doc_limit, pct(usage.utilization.rag_docs_ratio)],
    ['Seats', usage.usage.seats_used, usage.limits.seat_limit, pct(usage.utilization.seats_ratio)],
    ['Cache hits', usage.usage.cache_hits_this_month, '-', '-'],
    ['Cost saved (USD)', usage.usage.estimated_cost_saved_usd.toFixed(2), '-', '-'],
  ];
  const csv = rows.map(r => r.join(',')).join('\n');
  const blob = new Blob([csv], { type: 'text/csv' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `orca-usage-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export function UsageDashboard({ usage, onClose }: Props) {
  const { limits, utilization, near_limit_dimensions, upgrade_recommended } = usage;
  const u = usage.usage;

  const costSaved = u.estimated_cost_saved_usd;
  const costSavedHours = costSaved > 0 ? (costSaved / 25).toFixed(1) : null;

  return (
    <div className="border border-slate-200 rounded-xl bg-white shadow-sm print:hidden">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-4 w-4 text-cyan-600" />
          <span className="text-sm font-semibold text-slate-800">Tổng quan sử dụng</span>
          {upgrade_recommended && (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-700">
              Nên nâng cấp
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => exportUsageCsv(usage)}
            className="flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 transition-colors"
          >
            <Download className="h-3 w-3" />
            Xuất CSV
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng usage dashboard"
            className="text-slate-400 hover:text-slate-600 transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Radial meters */}
      <div className="grid grid-cols-3 gap-4 px-5 py-4 border-b border-slate-100">
        <RadialMeter
          ratio={utilization.queries_ratio}
          label="Queries"
          icon={<Zap className="h-3 w-3" />}
          color="#0891b2"
        />
        <RadialMeter
          ratio={utilization.rag_docs_ratio}
          label="RAG Docs"
          icon={<Database className="h-3 w-3" />}
          color="#7c3aed"
        />
        <RadialMeter
          ratio={utilization.seats_ratio}
          label="Seats"
          icon={<Users className="h-3 w-3" />}
          color="#059669"
        />
      </div>

      {/* Detail rows */}
      <div className="grid grid-cols-3 gap-px bg-slate-100 text-xs">
        {[
          {
            label: 'Queries tháng này',
            used: fmtNum(u.queries_this_month),
            limit: fmtNum(limits.monthly_query_limit),
            near: near_limit_dimensions.includes('queries'),
          },
          {
            label: 'Tài liệu RAG',
            used: fmtNum(u.rag_docs_uploaded),
            limit: fmtNum(limits.rag_doc_limit),
            near: near_limit_dimensions.includes('rag_docs'),
          },
          {
            label: 'Người dùng',
            used: fmtNum(u.seats_used),
            limit: fmtNum(limits.seat_limit),
            near: near_limit_dimensions.includes('seats'),
          },
        ].map(row => (
          <div key={row.label} className="bg-white px-4 py-2.5">
            <div className={`font-medium ${row.near ? 'text-amber-700' : 'text-slate-700'}`}>{row.label}</div>
            <div className="text-slate-900 font-semibold mt-0.5">
              {row.used} <span className="text-slate-400 font-normal">/ {row.limit}</span>
            </div>
          </div>
        ))}
      </div>

      {/* Cost saved footer */}
      {costSaved > 0 && (
        <div className="px-5 py-3 flex items-center justify-between text-xs text-slate-600">
          <span>
            Cache hits tháng này: <strong className="text-slate-800">{fmtNum(u.cache_hits_this_month)}</strong>
          </span>
          <span className="text-emerald-700 font-medium">
            {costSavedHours
              ? `Ước tính tiết kiệm ~${costSavedHours}h phân tích thủ công ($${costSaved.toFixed(2)})`
              : `Tiết kiệm ước tính: $${costSaved.toFixed(2)}`}
          </span>
        </div>
      )}
    </div>
  );
}
