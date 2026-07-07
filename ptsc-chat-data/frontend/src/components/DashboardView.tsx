import { useMemo, useState } from 'react';
import type {
  DashboardDrillContext,
  DashboardChartPanel,
  DataIssueRecord,
  DashboardMetricCard,
  MetricUnit,
  OrgDashboardResponse,
} from '../types';
import { ChartView } from './ChartView';
import {
  AlertTriangle, Clock3, Lock, MessageSquareText, Search, Sparkles, TrendingDown, TrendingUp,
} from 'lucide-react';

// Domain grouping for the 9 mechanical KPIs — visual hierarchy per ops-dashboard best practice,
// so the partner scans by area (production / delivery / commercial) instead of a flat 9-grid.
const CARD_GROUPS: { title: string; subtitle: string; metricIds: string[] }[] = [
  {
    title: 'Sản xuất & Hiệu suất',
    subtitle: 'Hiệu suất thiết bị, sản lượng, dừng máy, chất lượng',
    metricIds: ['oee', 'production_yield', 'downtime_hours_by_reason', 'defect_rate'],
  },
  {
    title: 'Giao hàng',
    subtitle: 'Mức độ giao hàng đúng hẹn',
    metricIds: ['otd_pct'],
  },
  {
    title: 'Thương mại & Tài chính',
    subtitle: 'Doanh thu, biên lợi nhuận, công nợ, tồn kho',
    metricIds: ['sales_revenue', 'gross_margin_by_sku', 'ar_days_outstanding', 'inventory_on_hand_days'],
  },
];

const CHART_GROUPS: { title: string; subtitle: string; chartIds: string[] }[] = [
  {
    title: 'Operations Cockpit',
    subtitle: 'OEE, downtime, lỗi và bám kế hoạch vận hành',
    chartIds: ['oee_trend', 'oee_by_machine', 'downtime_pareto', 'defect_by_line', 'defect_by_product', 'production_line_output'],
  },
  {
    title: 'Commercial Cockpit',
    subtitle: 'Doanh thu theo kênh và chất lượng doanh thu theo SKU',
    chartIds: ['sales_channel_mom', 'revenue_margin_by_sku'],
  },
];

function canRenderChart(chart: DashboardChartPanel): boolean {
  const config = chart.charts[0];
  const yKeys = config?.y_keys || [];
  return yKeys.length > 0 && yKeys.every((key) => !!chart.unit_metadata?.[key]);
}

function formatFreshness(value?: string | null): string {
  if (!value) return 'Chưa có dữ liệu import';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('vi-VN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  });
}

function formatCardValue(card: DashboardMetricCard): string {
  const value = card.value;
  const unit = card.unit_metadata;
  if (value == null) return '—';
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

// Metrics where a DECREASE is the good outcome — delta colour follows good/bad, not the raw sign.
const LOWER_IS_BETTER = new Set([
  'defect_rate', 'downtime_hours_by_reason', 'ar_days_outstanding', 'inventory_on_hand_days',
]);

function changeIsGood(card: DashboardMetricCard): boolean {
  const increased = (card.change_abs ?? 0) >= 0;
  return LOWER_IS_BETTER.has(card.metric_id) ? !increased : increased;
}

function deltaTone(card: DashboardMetricCard): string {
  if (card.change_abs == null) return 'text-slate-500';
  return changeIsGood(card) ? 'text-emerald-700' : 'text-rose-700';
}

// Absolute change, signed, in the metric's own unit — for a %-metric that's percentage POINTS
// ("điểm"), never "%" (the relative % is shown separately).
function formatAbsDelta(card: DashboardMetricCard): string {
  const value = card.change_abs ?? 0;
  const sign = value >= 0 ? '+' : '−';
  const unit = card.unit_metadata;
  const mag = Math.abs(value);
  if (unit?.family === 'ratio' || unit?.family === 'percentage') {
    const points = unit.family === 'percentage' || unit.already_scaled ? mag : (mag <= 1.5 ? mag * 100 : mag);
    return `${sign}${points.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} điểm`;
  }
  return `${sign}${formatDeltaValue(mag, unit)}`;
}

// Relative change as an unsigned magnitude (the arrow + colour carry the direction).
function formatRelMagnitude(card: DashboardMetricCard): string {
  const pct = Math.abs((card.change_pct ?? 0) * 100);
  return `${pct.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`;
}

function stateBadgeTone(state: DashboardMetricCard['state'] | DashboardChartPanel['state']): string {
  if (state === 'ok') return 'border-emerald-200 bg-emerald-50 text-emerald-700';
  if (state === 'partial') return 'border-amber-200 bg-amber-50 text-amber-700';
  return 'border-slate-200 bg-slate-100 text-slate-600';
}

function stateLabel(state: DashboardMetricCard['state'] | DashboardChartPanel['state']): string {
  if (state === 'ok') return 'Đủ dữ liệu';
  if (state === 'partial') return 'Thiếu một phần';
  return 'Cần thêm dữ liệu';
}

function stateTooltip(state: DashboardMetricCard['state'] | DashboardChartPanel['state']): string {
  if (state === 'ok') return 'Đủ dữ liệu: ORCA đủ dữ liệu để tính chỉ số này.';
  if (state === 'partial') return 'Thiếu một phần: ORCA tính được chỉ số nhưng đang thiếu một phần dữ liệu hoặc có vấn đề chất lượng cần kiểm tra.';
  return 'Cần thêm dữ liệu: ORCA chưa có đủ dữ liệu để tính chỉ số này một cách đáng tin cậy.';
}

function entityLine(card: DashboardMetricCard): string | null {
  const entity = card.drill_context?.entity || {};
  const value = entity?.value;
  const label = entity?.label;
  if (!value && !label) return null;
  return [value, label].filter(Boolean).join(' · ');
}

function investigateCtaLabel(metricId: string): string {
  if (metricId === 'sales_revenue') return 'Tìm nguyên nhân giảm doanh thu';
  if (metricId === 'oee') return 'Xem máy/ca kéo OEE xuống';
  if (metricId === 'defect_rate') return 'Xem công đoạn kéo tỷ lệ lỗi lên';
  if (metricId === 'downtime_hours_by_reason') return 'Xem lý do dừng máy';
  if (metricId === 'production_yield') return 'Xem lệch sản lượng';
  if (metricId === 'otd_pct') return 'Xem lý do giao hàng trễ';
  if (metricId === 'gross_margin_by_sku') return 'Xem SKU kéo biên xuống';
  if (metricId === 'ar_days_outstanding') return 'Xem khách hàng kéo công nợ lên';
  if (metricId === 'inventory_on_hand_days') return 'Xem SKU kéo tồn kho lên';
  return 'Điều tra KPI này';
}

function formatIssueScope(issue: DataIssueRecord): string | null {
  const scope = issue.scope || {};
  const parts = [
    scope.table ? `Bảng ${String(scope.table)}` : null,
    scope.field ? `trường ${String(scope.field)}` : null,
    scope.period ? `kỳ ${String(scope.period)}` : null,
    scope.entity ? `đối tượng ${String(scope.entity)}` : null,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(' · ') : null;
}

function buildIssueHelpQuestion(issue: DataIssueRecord): string {
  const affected = issue.affected_kpis?.length ? `KPI ảnh hưởng: ${issue.affected_kpis.join(', ')}.` : '';
  const scope = formatIssueScope(issue) ? `Phạm vi: ${formatIssueScope(issue)}.` : '';
  const samples = issue.sample_values?.length ? `Mẫu lỗi: ${issue.sample_values.join(', ')}.` : '';
  const cause = issue.likely_cause ? `Khả năng nguyên nhân: ${issue.likely_cause}.` : '';
  const steps = issue.remediation_steps?.length ? `Các bước đã gợi ý: ${issue.remediation_steps.join('; ')}.` : '';
  return `Hãy hướng dẫn cách xử lý vấn đề dữ liệu này cho dashboard: ${issue.title}. ${affected} ${scope} ${samples} ${cause} ${steps}`.replace(/\s+/g, ' ').trim();
}

function hasRecheckAction(issue: DataIssueRecord): boolean {
  return Array.isArray(issue.actions) && issue.actions.some((item) => item?.type === 'recheck');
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
  onInvestigate: (drillContext: DashboardDrillContext) => void;
  onRunRecheck?: () => Promise<void>;
  canRunRecheck?: boolean;
  investigatingMetric?: string | null;
}

function MetricCard({
  card, onAskOrca, onInvestigate, investigating,
}: {
  card: DashboardMetricCard;
  onAskOrca: (q: string) => void;
  onInvestigate: (drillContext: DashboardDrillContext) => void;
  investigating: boolean;
}) {
  const hasDelta = card.change_abs != null && card.change_pct != null;
  const positive = (card.change_abs ?? 0) >= 0;
  return (
    <article className="flex flex-col rounded-[20px] border border-slate-200 bg-white px-5 py-5 shadow-sm transition-shadow hover:shadow-panel">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-semibold text-slate-500">{card.label}</p>
        <span className="group/state relative shrink-0 cursor-help">
          <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] ${stateBadgeTone(card.state)}`}>
            {card.state === 'locked' ? <Lock className="mr-1 inline h-3 w-3" /> : null}
            {stateLabel(card.state)}
          </span>
          <span className="pointer-events-none absolute right-0 top-full z-20 mt-1 hidden w-56 rounded-lg bg-slate-900 px-3 py-2 text-[11px] font-normal normal-case leading-snug tracking-normal text-white shadow-lg group-hover/state:block">
            {stateTooltip(card.state)}
          </span>
        </span>
      </div>

      <h3 className="mt-2 text-3xl font-bold tracking-tight text-slate-900">{formatCardValue(card)}</h3>

      <div className="mt-3 flex items-center justify-between gap-3 text-sm">
        <span className="text-xs text-slate-500">{card.comparison_period || 'Ảnh chụp hiện tại'}</span>
        {hasDelta ? (
          <span className="inline-flex items-baseline gap-1.5">
            <span className={`inline-flex items-center gap-1 font-semibold ${deltaTone(card)}`}>
              {positive ? <TrendingUp className="h-3.5 w-3.5" /> : <TrendingDown className="h-3.5 w-3.5" />}
              {formatRelMagnitude(card)}
            </span>
            <span className="text-xs text-slate-400">({formatAbsDelta(card)})</span>
          </span>
        ) : (
          <span className="text-xs text-slate-400">Chưa có so sánh kỳ trước</span>
        )}
      </div>

      <div className="mt-1 flex items-center justify-between gap-3 text-[11px] text-slate-400">
        <span>{entityLine(card) || 'Toàn workspace'}</span>
        {card.freshness_ts ? <span>{formatFreshness(card.freshness_ts)}</span> : null}
      </div>

      {card.state_note && (
        <p className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
          {card.state_note}
        </p>
      )}

      <div className="mt-auto flex flex-wrap gap-2 pt-4">
        <button
          type="button"
          onClick={() => onAskOrca(card.ask_orca_question)}
          disabled={!card.ask_orca_question}
          className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-3 py-2 text-sm font-semibold text-white transition-all hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <MessageSquareText className="h-4 w-4" />
          Hỏi ORCA
        </button>
        {card.investigation_supported ? (
          <button
            type="button"
            onClick={() => onInvestigate(card.drill_context)}
            disabled={investigating}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition-all hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
          >
            <Search className="h-4 w-4" />
            {investigating ? 'Đang điều tra…' : investigateCtaLabel(card.metric_id)}
          </button>
        ) : null}
      </div>
    </article>
  );
}

export function DashboardView({
  data,
  onAskOrca,
  onInvestigate,
  onRunRecheck,
  canRunRecheck = false,
  investigatingMetric,
}: DashboardViewProps) {
  const [recheckingIssueId, setRecheckingIssueId] = useState<string | null>(null);
  const [recheckError, setRecheckError] = useState('');
  const cardsById = useMemo(() => {
    const map = new Map<string, DashboardMetricCard>();
    for (const card of data.cards) map.set(card.metric_id, card);
    return map;
  }, [data.cards]);

  const groupedIds = useMemo(() => new Set(CARD_GROUPS.flatMap((group) => group.metricIds)), []);
  const ungrouped = useMemo(
    () => data.cards.filter((card) => !groupedIds.has(card.metric_id)),
    [data.cards, groupedIds],
  );
  const chartGroups = useMemo(
    () => CHART_GROUPS.map((group) => ({
      ...group,
      charts: group.chartIds
        .map((chartId) => data.charts.find((chart) => chart.chart_id === chartId))
        .filter(Boolean) as DashboardChartPanel[],
    })).filter((group) => group.charts.length > 0),
    [data.charts],
  );

  const issueHeadline = useMemo(() => {
    if (!data.data_issue_count) return null;
    const critical = data.issues.filter((item) => item.severity === 'critical').length;
    if (critical > 0) return `${critical} vấn đề nghiêm trọng cần xử lý trước khi tin hoàn toàn vào dashboard.`;
    return `${data.data_issue_count} vấn đề dữ liệu đang ảnh hưởng một phần đến dashboard.`;
  }, [data.data_issue_count, data.issues]);

  const renderCard = (card: DashboardMetricCard) => (
    <MetricCard
      key={card.metric_id}
      card={card}
      onAskOrca={onAskOrca}
      onInvestigate={onInvestigate}
      investigating={investigatingMetric === card.metric_id}
    />
  );

  const handleRecheck = async (issue: DataIssueRecord) => {
    if (!onRunRecheck) return;
    setRecheckingIssueId(issue.id);
    setRecheckError('');
    try {
      await onRunRecheck();
    } catch (error) {
      setRecheckError(error instanceof Error ? error.message : 'Không thể chạy recheck lúc này.');
    } finally {
      setRecheckingIssueId(null);
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6 px-4 py-5 sm:px-6 lg:px-8">
      <section className="overflow-hidden rounded-[28px] border border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(15,118,110,0.12),_transparent_36%),radial-gradient(circle_at_top_right,_rgba(245,158,11,0.10),_transparent_28%),linear-gradient(180deg,#ffffff_0%,#f7fafb_100%)] shadow-panel">
        <div className="grid gap-5 px-6 py-6 lg:grid-cols-[1.4fr_0.8fr] lg:px-8 lg:py-8">
          <div className="space-y-3">
            <div className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white/80 px-3 py-1 text-[11px] font-bold uppercase tracking-[0.18em] text-slate-600">
              Tổng quan
              <span className="text-teal-700">Cơ khí</span>
            </div>
            <div>
              <h2 className="text-2xl font-bold tracking-tight text-slate-900 lg:text-3xl">
                Bảng điều hành xưởng cơ khí
              </h2>
              {data.ai_summary ? (
                <div className="mt-2 max-w-2xl">
                  {data.ai_summary_source === 'ai' ? (
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.16em] text-teal-700">
                      <Sparkles className="h-3.5 w-3.5" />
                      Tóm tắt bởi AI
                    </div>
                  ) : (
                    <div className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">
                      Tóm tắt nhanh
                    </div>
                  )}
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-700">{data.ai_summary}</p>
                </div>
              ) : (
                <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
                  Mọi KPI bên dưới đi qua cùng một metric path xác định với chat — số trên dashboard luôn khớp số khi hỏi.
                  Khi thiếu dữ liệu hoặc đang có vấn đề chất lượng, dashboard báo thẳng &ldquo;thiếu một phần&rdquo; hoặc &ldquo;cần thêm dữ liệu&rdquo; thay vì đoán số.
                </p>
              )}
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
            <div className="rounded-2xl border border-slate-200 bg-white/90 px-4 py-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <Clock3 className="h-4 w-4 text-teal-700" />
                Dữ liệu cập nhật
              </div>
              <p className="mt-2 text-lg font-bold text-slate-900">{formatFreshness(data.freshness_ts)}</p>
              <p className="mt-1 text-xs text-slate-500">Theo lần import gần nhất của workspace.</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white/90 px-4 py-4 shadow-sm">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Chất lượng dữ liệu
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
            Vấn đề dữ liệu đang mở
          </div>
          {recheckError && (
            <p className="mt-2 text-xs text-rose-700">{recheckError}</p>
          )}
          <div className="mt-3 grid gap-3 lg:grid-cols-3">
            {data.issues.map((issue) => (
              <article key={issue.id} className="rounded-xl border border-amber-200 bg-white px-4 py-3">
                <div className="flex items-start justify-between gap-3">
                  <p className="text-sm font-semibold leading-snug text-slate-900">{issue.title}</p>
                  <span className="shrink-0 rounded-full bg-amber-100 px-2 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-amber-700">
                    {issue.severity}
                  </span>
                </div>
                {issue.likely_cause && (
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">{issue.likely_cause}</p>
                )}
                {issue.affected_kpis.length > 0 && (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">KPI ảnh hưởng</p>
                    <p className="mt-1 text-xs text-slate-700">{issue.affected_kpis.join(', ')}</p>
                  </div>
                )}
                {formatIssueScope(issue) && (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Phạm vi</p>
                    <p className="mt-1 text-xs text-slate-700">{formatIssueScope(issue)}</p>
                  </div>
                )}
                {issue.sample_values.length > 0 && (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Mẫu lỗi</p>
                    <p className="mt-1 text-xs text-slate-700">{issue.sample_values.join(', ')}</p>
                  </div>
                )}
                {issue.business_impact && (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Tác động kinh doanh</p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-700">{issue.business_impact}</p>
                  </div>
                )}
                {issue.remediation_steps.length > 0 && (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Bước khắc phục</p>
                    <ul className="mt-1 space-y-1 text-xs text-slate-700">
                      {issue.remediation_steps.map((step, index) => (
                        <li key={`${issue.id}-step-${index}`} className="rounded-md bg-slate-50 px-2 py-1">{step}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="mt-4 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => onAskOrca(buildIssueHelpQuestion(issue))}
                    className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-3 py-2 text-xs font-semibold text-white transition-all hover:bg-slate-800"
                  >
                    <MessageSquareText className="h-3.5 w-3.5" />
                    Hỏi ORCA cách sửa
                  </button>
                  {hasRecheckAction(issue) && onRunRecheck && canRunRecheck && (
                    <button
                      type="button"
                      onClick={() => { void handleRecheck(issue); }}
                      disabled={recheckingIssueId === issue.id}
                      className="inline-flex items-center gap-2 rounded-xl border border-amber-300 bg-white px-3 py-2 text-xs font-semibold text-amber-900 transition-all hover:bg-amber-50 disabled:opacity-50"
                    >
                      {recheckingIssueId === issue.id ? 'Đang recheck…' : 'Chạy recheck'}
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {CARD_GROUPS.map((group) => {
        const groupCards = group.metricIds.map((id) => cardsById.get(id)).filter(Boolean) as DashboardMetricCard[];
        if (!groupCards.length) return null;
        return (
          <section key={group.title} className="space-y-3">
            <div className="flex items-baseline justify-between gap-3 border-b border-slate-100 pb-2">
              <h3 className="text-base font-bold tracking-tight text-slate-900">{group.title}</h3>
              <p className="hidden text-xs text-slate-500 sm:block">{group.subtitle}</p>
            </div>
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {groupCards.map(renderCard)}
            </div>
          </section>
        );
      })}

      {ungrouped.length > 0 && (
        <section className="space-y-3">
          <div className="border-b border-slate-100 pb-2">
            <h3 className="text-base font-bold tracking-tight text-slate-900">Chỉ số khác</h3>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {ungrouped.map(renderCard)}
          </div>
        </section>
      )}

      {chartGroups.length > 0 && chartGroups.map((group) => (
        <section key={group.title} className="space-y-3">
          <div className="flex items-baseline justify-between gap-3 border-b border-slate-100 pb-2">
            <h3 className="text-base font-bold tracking-tight text-slate-900">{group.title}</h3>
            <p className="hidden text-xs text-slate-500 sm:block">{group.subtitle}</p>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {group.charts.map((chart) => {
              const renderable = canRenderChart(chart);
              return (
                <article key={chart.chart_id} className="rounded-[24px] border border-slate-200 bg-white px-5 py-5 shadow-sm">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h4 className="text-lg font-bold text-slate-900">{chart.title}</h4>
                      <p className="mt-1 text-sm text-slate-500">{chart.description}</p>
                    </div>
                    <span className="group/cstate relative shrink-0 cursor-help">
                      <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.16em] ${stateBadgeTone(chart.state)}`}>
                        {stateLabel(chart.state)}
                      </span>
                      <span className="pointer-events-none absolute right-0 top-full z-20 mt-1 hidden w-56 rounded-lg bg-slate-900 px-3 py-2 text-[11px] font-normal normal-case leading-snug tracking-normal text-white shadow-lg group-hover/cstate:block">
                        {stateTooltip(chart.state)}
                      </span>
                    </span>
                  </div>

                  <div className="mt-4 rounded-2xl border border-slate-100 bg-slate-50/70 p-3">
                    {chart.charts[0] && renderable ? (
                      <div className="min-h-[280px] h-[300px] sm:h-[340px]">
                        <ChartView
                          config={chart.charts[0]}
                          data={chart.rows}
                          columnLabels={chart.column_labels}
                          unitMetadata={chart.unit_metadata}
                        />
                      </div>
                    ) : (
                      <div className="space-y-3">
                        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-600">
                          {chart.state_note || 'Biểu đồ này tạm hiển thị dạng bảng vì metric path chưa trả đủ metadata để vẽ an toàn.'}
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
          </div>
        </section>
      ))}
    </div>
  );
}
