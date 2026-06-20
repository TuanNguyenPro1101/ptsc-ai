import { useMemo, useState } from 'react';
import type {
  DashboardChartPanel,
  DashboardDrillContext,
  DashboardMetricCard,
  MetricUnit,
  OrgDashboardResponse,
} from '../types';
import { ChartView } from './ChartView';
import {
  AlertTriangle, ArrowUpRight, Clock3, Lock, MessageSquareText, Search,
} from 'lucide-react';

function canRenderChart(chart: DashboardChartPanel): boolean {
  const config = chart.charts[0];
  const yKeys = config?.y_keys || [];
  return yKeys.length > 0 && yKeys.every((key) => !!chart.unit_metadata?.[key]);
}

function formatFreshness(value?: string | null): string {
  if (!value) return 'Chưa có batch commit';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('vi-VN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatCardValue(card: DashboardMetricCard): string {
  const value = card.value;
  const unit = card.unit_metadata;
  if (value == null) return 'Chưa sẵn sàng';
  if (unit?.family === 'currency_vnd') {
    const scale = unit.scale || 1;
    const suffix = unit.unit || 'đồng';
    return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })} ${suffix}`;
  }
  if (unit?.family === 'ratio' || unit?.family === 'percentage') {
    const percentValue = unit.family === 'percentage' || unit.already_scaled ? value : (Math.abs(value) <= 1.5 ? value * 100 : value);
    return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })}%`;
  }
  if (card.metric_id.includes('days') || card.metric_id.includes('outstanding')) {
    return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 1 })} ngày`;
  }
  return value.toLocaleString('vi-VN', { maximumFractionDigits: unit?.precision ?? 1 });
}

function formatDeltaValue(value: number, unit?: MetricUnit | null): string {
  if (unit?.family === 'currency_vnd') {
    const scale = unit.scale || 1;
    return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })} ${unit.unit || 'đồng'}`;
  }
  if (unit?.family === 'ratio' || unit?.family === 'percentage') {
    const percentValue = unit.family === 'percentage' || unit.already_scaled ? value : (Math.abs(value) <= 1.5 ? value * 100 : value);
    return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })}%`;
  }
  return value.toLocaleString('vi-VN', { maximumFractionDigits: unit?.precision ?? 1 });
}

function deltaTone(card: DashboardMetricCard): string {
  if (card.change_abs == null) return 'text-slate-500';
  return card.change_abs >= 0 ? 'text-emerald-700' : 'text-rose-700';
}

function stateBadgeTone(state: DashboardMetricCard['state'] | DashboardChartPanel['state']): string {
  if (state === 'ok') return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  if (state === 'partial') return 'border-amber-200 bg-amber-50 text-amber-700';
  return 'border-slate-200 bg-slate-100 text-slate-600';
}

function stateLabel(state: DashboardMetricCard['state'] | DashboardChartPanel['state']): string {
  if (state === 'ok') return 'Ổn định';
  if (state === 'partial') return 'Một phần';
  return 'Khoá';
}

function entityLine(card: DashboardMetricCard): string | null {
  const entity = card.drill_context?.entity || {};
  const value = entity?.value;
  const label = entity?.label;
  if (!value && !label) return null;
  return [value, label].filter(Boolean).join(' · ');
}

function MiniTable({ chart }: { chart: DashboardChartPanel }) {
  const previewColumns = chart.columns.slice(0, 4);
  const previewRows = chart.rows.slice(0, 4);
  if (!previewColumns.length || !previewRows.length) return null;
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              {previewColumns.map((column) => (
                <th key={column} className="px-3 py-2 text-left font-semibold">
                  {chart.column_labels?.[column] || column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {previewRows.map((row, index) => (
              <tr key={`${chart.chart_id}-${index}`} className="border-t border-slate-100">
                {previewColumns.map((column) => (
                  <td key={column} className="px-3 py-2 text-slate-700">
                    {String(row?.[column] ?? '—')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

interface DashboardViewProps {
  data: OrgDashboardResponse;
  onAskOrca: (question: string) => void;
  onPrepareInvestigation: (context: DashboardDrillContext) => void;
  investigationEnabled?: boolean;
}

export function DashboardView({
  data,
  onAskOrca,
  onPrepareInvestigation,
  investigationEnabled = false,
}: DashboardViewProps) {
  const [savedInvestigationMetric, setSavedInvestigationMetric] = useState<string | null>(null);

  const issueHeadline = useMemo(() => {
    if (!data.data_issue_count) return null;
    const critical = data.issues.filter((item) => item.severity === 'critical').length;
    if (critical > 0) return `${critical} vấn đề critical cần xử lý trước khi tin hoàn toàn vào dashboard.`;
    return `${data.data_issue_count} vấn đề dữ liệu đang ảnh hưởng một phần đến dashboard.`;
  }, [data.data_issue_count, data.issues]);

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6 px-4 py-5 sm:px-6 lg:px-8">
      <section className="overflow-hidden rounded-[28px] border border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(15,118,110,0.12),_transparent_36%),radial-gradient(circle_at_top_right,_rgba(245,158,11,0.10),_transparent_28%),linear-gradient(180deg,#ffffff_0%,#f7fafb_100%)] shadow-panel">
        <div className="grid gap-5 px-6 py-6 lg:grid-cols-[1.4fr_0.8fr] lg:px-8 lg:py-8">
          <div className="space-y-3">
            <div className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white/80 px-3 py-1 text-[11px] font-bold uppercase tracking-[0.18em] text-slate-600">
              Dashboard
              <span className="text-teal-700">Mechanical</span>
            </div>
            <div>
              <h2 className="text-2xl font-bold tracking-tight text-slate-900 lg:text-3xl">
                Curated operating view cho xưởng cơ khí
              </h2>
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
                Mọi KPI bên dưới đều đi qua cùng deterministic metric path với chat. Khi thiếu dữ liệu hoặc đang có `DataIssue`,
                dashboard sẽ báo thẳng là `partial` hoặc `locked` thay vì đoán số.
              </p>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
            <div className="rounded-2xl border border-slate-200 bg-white/90 px-4 py-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <Clock3 className="h-4 w-4 text-teal-700" />
                Freshness
              </div>
              <p className="mt-2 text-lg font-bold text-slate-900">{formatFreshness(data.freshness_ts)}</p>
              <p className="mt-1 text-xs text-slate-500">Từ batch commit mới nhất của workspace.</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white/90 px-4 py-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Data Health
              </div>
              <p className="mt-2 text-lg font-bold text-slate-900">{data.data_issue_count}</p>
              <p className="mt-1 text-xs text-slate-500">
                {issueHeadline || 'Không có vấn đề dữ liệu mở ở thời điểm hiện tại.'}
              </p>
            </div>
          </div>
        </div>
      </section>

      {data.issues.length > 0 && (
        <section className="rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-4 shadow-sm">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
            <AlertTriangle className="h-4 w-4" />
            Data issues đang mở
          </div>
          <div className="mt-3 grid gap-3 lg:grid-cols-3">
            {data.issues.map((issue) => (
              <article key={issue.id} className="rounded-xl border border-amber-200 bg-white px-4 py-3">
                <div className="flex items-start justify-between gap-3">
                  <p className="text-sm font-semibold leading-snug text-slate-900">{issue.title}</p>
                  <span className="rounded-full bg-amber-100 px-2 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-amber-700">
                    {issue.severity}
                  </span>
                </div>
                {issue.likely_cause && (
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">{issue.likely_cause}</p>
                )}
              </article>
            ))}
          </div>
        </section>
      )}

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {data.cards.map((card) => {
          const savedDraft = savedInvestigationMetric === card.metric_id;
          return (
            <article key={card.metric_id} className="rounded-[24px] border border-slate-200 bg-white px-5 py-5 shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-500">{card.label}</p>
                  <h3 className="mt-2 text-3xl font-bold tracking-tight text-slate-900">
                    {formatCardValue(card)}
                  </h3>
                </div>
                <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] ${stateBadgeTone(card.state)}`}>
                  {card.state === 'locked' ? <Lock className="mr-1 inline h-3 w-3" /> : null}
                  {stateLabel(card.state)}
                </span>
              </div>

              <div className="mt-4 space-y-2 text-sm">
                <div className="flex items-center justify-between gap-3">
                  <span className="text-slate-500">{card.comparison_period || 'Ảnh chụp hiện tại'}</span>
                  <span className={`font-semibold ${deltaTone(card)}`}>
                    {card.change_abs == null || card.change_pct == null
                      ? 'Chưa có delta chuẩn'
                      : `${card.change_abs >= 0 ? '+' : ''}${formatDeltaValue(card.change_abs, card.unit_metadata)} · ${card.change_pct >= 0 ? '+' : ''}${(card.change_pct * 100).toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-3 text-xs text-slate-500">
                  <span>{entityLine(card) || 'Toàn workspace'}</span>
                  <span>{formatFreshness(card.freshness_ts)}</span>
                </div>
              </div>

              {card.state_note && (
                <p className="mt-4 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
                  {card.state_note}
                </p>
              )}

              {savedDraft && (
                <p className="mt-3 rounded-xl border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-700">
                  Đã lưu context cho Investigation v1. Nút điều tra đầy đủ sẽ mở sau khi Brief D được merge.
                </p>
              )}

              <div className="mt-4 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => onAskOrca(card.ask_orca_question)}
                  className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-3 py-2 text-sm font-semibold text-white transition-all hover:bg-slate-800"
                >
                  <MessageSquareText className="h-4 w-4" />
                  Hỏi ORCA
                </button>
                <button
                  type="button"
                  onClick={() => {
                    onPrepareInvestigation(card.drill_context);
                    setSavedInvestigationMetric(card.metric_id);
                  }}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition-all hover:border-slate-300 hover:bg-slate-50"
                >
                  {investigationEnabled ? <Search className="h-4 w-4" /> : <ArrowUpRight className="h-4 w-4" />}
                  {investigationEnabled ? 'Điều tra' : 'Lưu context điều tra'}
                </button>
              </div>
            </article>
          );
        })}
      </section>

      <section className="grid gap-4 xl:grid-cols-2">
        {data.charts.map((chart) => {
          const renderable = canRenderChart(chart);
          return (
            <article key={chart.chart_id} className="rounded-[24px] border border-slate-200 bg-white px-5 py-5 shadow-sm">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h3 className="text-lg font-bold text-slate-900">{chart.title}</h3>
                  <p className="mt-1 text-sm text-slate-500">{chart.description}</p>
                </div>
                <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] ${stateBadgeTone(chart.state)}`}>
                  {stateLabel(chart.state)}
                </span>
              </div>

              <div className="mt-4 rounded-2xl border border-slate-100 bg-slate-50/70 p-3">
                {chart.charts[0] && renderable ? (
                  <ChartView
                    config={chart.charts[0]}
                    data={chart.rows}
                    columnLabels={chart.column_labels}
                    unitMetadata={chart.unit_metadata}
                  />
                ) : (
                  <div className="space-y-3">
                    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600">
                      {chart.state_note || 'Chart này đang degrade về table/number vì metric path chưa trả đủ metadata để render an toàn.'}
                    </div>
                    <MiniTable chart={chart} />
                  </div>
                )}
              </div>

              {chart.state_note && renderable && (
                <p className="mt-3 text-xs leading-relaxed text-slate-500">{chart.state_note}</p>
              )}
            </article>
          );
        })}
      </section>
    </div>
  );
}
