import { lazy, Suspense, useMemo, useState } from 'react';
import { ActionItem, ChartConfig, MetricUnit, QueryResponse } from '../types';
import { LayoutDashboard, ScanSearch, Table as TableIcon } from 'lucide-react';
import { ErrorBoundary } from './ErrorBoundary';
import { Skeleton } from './ui/skeleton';
import { Tabs, TabsList, TabsTrigger } from './ui/tabs';
import { Badge } from './ui/badge';

// ── Skeleton loader components (using shadcn Skeleton) ──────────────────────
function InsightSkeleton() {
  return (
    <div className="bg-paper rounded-xl border border-line-soft p-5 space-y-3 shadow-card">
      <Skeleton className="h-4 w-32" />
      <Skeleton className="h-16 w-full" />
      <div className="flex gap-2">
        <Skeleton className="h-6 w-20" />
        <Skeleton className="h-6 w-24" />
      </div>
    </div>
  );
}

function ChartSkeleton() {
  return (
    <div className="bg-paper rounded-xl border border-line-soft p-4 shadow-card">
      <Skeleton className="h-4 w-40 mb-1" />
      <Skeleton className="h-3 w-56 mb-4" />
      <Skeleton className="h-[260px] w-full" />
    </div>
  );
}
import { RagAnswerCard } from './RagAnswerCard';
import { MarkdownLite } from './MarkdownLite';
import { EvidenceCard } from './EvidenceCard';
import { ExplainPanel } from './ExplainPanel';
import { PipelinePanel } from './PipelinePanel';
import { InvestigationTrigger } from './InvestigationTrigger';
import { PUBLIC_DEMO_MODE } from '../publicDemo';

/** Strip markdown link / URL / bold noise from a web source excerpt for clean display. */
function cleanSourceExcerpt(raw: string): string {
  return String(raw || '')
    .replace(/\[([^\]]+)\]\((?:https?:)?\/\/[^)]+\)/g, '$1')  // [text](url) -> text
    .replace(/https?:\/\/\S+/g, '')                            // bare URLs (incl. utm params)
    .replace(/\*\*/g, '')                                      // bold markers
    .replace(/[ \t]+/g, ' ')
    .replace(/\s+([.,;:])/g, '$1')
    .trim()
    .replace(/[\s\-–—:;,]+$/, '');                             // dangling trailing punctuation
}

const InsightView = lazy(async () => {
  const mod = await import('./InsightView');
  return { default: mod.InsightView };
});

const TableView = lazy(async () => {
  const mod = await import('./TableView');
  return { default: mod.TableView };
});

const ChartView = lazy(async () => {
  const mod = await import('./ChartView');
  return { default: mod.ChartView };
});

const InteractiveTaskCard = PUBLIC_DEMO_MODE
  ? null
  : lazy(async () => {
      const mod = await import('./TaskCardEntry');
      return { default: mod.default };
    });

type ResultTab = {
  id: 'overview' | 'data' | 'pipeline';
  label: string;
  icon: JSX.Element;
};

function canRenderChart(config: ChartConfig | undefined, unitMetadata?: Record<string, MetricUnit>): boolean {
  const yKeys = config?.y_keys || [];
  if (yKeys.length === 0) return false;
  // A chart carrying its own rows describes itself — unit_metadata covers the
  // answer's table, which those rows are not part of.
  if (config?.data?.length) {
    return yKeys.every((key) => config.data!.some((row) => typeof row[key] === 'number'));
  }
  return yKeys.every((key) => !!unitMetadata?.[key]);
}

function formatMetric(value: number): string {
  const absValue = Math.abs(value);
  if (absValue >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)} tỷ`;
  if (absValue >= 1_000_000) return `${(value / 1_000_000).toFixed(2)} triệu`;
  if (absValue >= 1_000) return value.toLocaleString('vi-VN', { maximumFractionDigits: 0 });
  return value.toLocaleString('vi-VN', { maximumFractionDigits: 2 });
}

function deriveInvestigationPeriod(data: QueryResponse): string {
  const explicit = String(data.investigation_period || '').trim();
  if (explicit) return explicit;
  const rows = Array.isArray(data.rows) ? data.rows : [];
  if (!rows.length) return '';
  const columns = Array.isArray(data.columns) ? data.columns : [];
  const candidateColumn = columns.find((column) => {
    const normalized = String(column || '').trim().toLowerCase();
    return normalized === 'period'
      || ['date', 'run_date', 'order_date', 'invoice_date', 'snapshot_date', 'incident_date'].includes(normalized);
  });
  if (!candidateColumn) return '';
  const values = rows
    .map((row) => String(row?.[candidateColumn] ?? '').trim())
    .filter(Boolean)
    .sort();
  const latest = values[values.length - 1] || '';
  const monthMatch = latest.match(/^(\d{4})-(\d{2})(?:-\d{2})?$/);
  if (monthMatch) return `${monthMatch[2]}/${monthMatch[1]}`;
  const quarterMatch = latest.match(/^(\d{4})-Q([1-4])$/i);
  if (quarterMatch) return `Q${quarterMatch[2]} ${quarterMatch[1]}`;
  const yearMatch = latest.match(/^(\d{4})$/);
  if (yearMatch) return yearMatch[1];
  return '';
}

function formatWithUnit(value: number, unit?: MetricUnit): string {
  if (unit?.family === 'currency_vnd') {
    const scale = unit.scale || 1;
    return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })} ${unit.unit || 'đồng'}`;
  }
  if (unit?.family === 'ratio' || unit?.family === 'percentage') {
    const percentValue = unit.family === 'percentage' || unit.already_scaled ? value : (Math.abs(value) <= 1.5 ? value * 100 : value);
    return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })}%`;
  }
  return formatMetric(value);
}

function sanitizeDisplayText(text: string, columnLabels: Record<string, string>): string {
  if (!text) return text;
  let output = text;
  const keys = Object.keys(columnLabels || {}).sort((a, b) => b.length - a.length);

  for (const key of keys) {
    const label = columnLabels[key];
    if (!key || !label || key === label) continue;
    const escapedKey = key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    // Idempotency guard: when the label begins with the key (e.g. label
    // "OEE (hiệu suất thiết bị)" starts with key "oee"), an occurrence already
    // followed by the label's suffix is ALREADY expanded. Re-replacing it
    // doubled the suffix → "OEE (hiệu suất thiết bị) (hiệu suất thiết bị)"
    // (prod QA #11, since the backend description already carries the label).
    // A negative lookahead for the suffix skips already-expanded matches while
    // still expanding raw field-name tokens.
    let suffixGuard = '';
    if (label.toLowerCase().startsWith(key.toLowerCase())) {
      const suffix = label.slice(key.length);
      if (suffix) suffixGuard = `(?!${suffix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`;
    }
    const pattern = new RegExp(`(?<![A-Za-z0-9_])${escapedKey}${suffixGuard}(?![A-Za-z0-9_])`, 'gi');
    output = output.replace(pattern, label);
  }

  return output;
}

function isMissingWorkspaceDataSummary(summary: string): boolean {
  const normalized = String(summary || '').toLowerCase();
  return (
    normalized.includes('import thêm dữ liệu')
    || (normalized.includes('sheet') && normalized.includes('chưa có dữ liệu'))
    || normalized.includes('chưa có giá trị hợp lệ')
  );
}

function buildFallbackChartDescription(
  chart: ChartConfig,
  rows: Record<string, unknown>[],
  columnLabels: Record<string, string>,
): string {
  const primaryKey = chart.y_keys?.[0];
  const xLabel = columnLabels[chart.x_key] || chart.x_key;
  if (!primaryKey) {
    return `Biểu đồ thể hiện dữ liệu theo ${xLabel}.`;
  }

  const yLabels = chart.y_keys.map((key) => columnLabels[key] || key);
  const primaryLabel = columnLabels[primaryKey] || primaryKey;

  const points = rows
    .map((row) => {
      const rawValue = row[primaryKey];
      const value = typeof rawValue === 'number' ? rawValue : Number(rawValue);
      if (!Number.isFinite(value)) {
        return null;
      }
      return {
        x: String(row[chart.x_key] ?? 'N/A'),
        y: value,
      };
    })
    .filter((point): point is { x: string; y: number } => point !== null);

  if (points.length === 0) {
    return `Biểu đồ thể hiện ${yLabels.join(', ')} theo ${xLabel}.`;
  }

  const minPoint = points.reduce((acc, cur) => (cur.y < acc.y ? cur : acc), points[0]);
  const maxPoint = points.reduce((acc, cur) => (cur.y > acc.y ? cur : acc), points[0]);

  if (chart.type === 'pie') {
    const total = points.reduce((sum, p) => sum + p.y, 0);
    const topShare = total > 0 ? (maxPoint.y / total) * 100 : 0;
    return `Biểu đồ cơ cấu ${primaryLabel} theo ${xLabel}: tổng ${formatMetric(total)}, nhóm cao nhất ${maxPoint.x} với ${formatMetric(maxPoint.y)} (${topShare.toFixed(1)}%).`;
  }

  const firstPoint = points[0];
  const lastPoint = points[points.length - 1];
  const deltaPercent = firstPoint.y === 0 ? null : ((lastPoint.y - firstPoint.y) / Math.abs(firstPoint.y)) * 100;

  let trendText = 'gần như đi ngang';
  if (deltaPercent !== null) {
    if (deltaPercent > 1) trendText = `tăng ${deltaPercent.toFixed(1)}%`;
    else if (deltaPercent < -1) trendText = `giảm ${Math.abs(deltaPercent).toFixed(1)}%`;
  }

  return `Biểu đồ thể hiện ${yLabels.join(', ')} theo ${xLabel}. ${primaryLabel} dao động từ ${formatMetric(minPoint.y)} (${minPoint.x}) đến ${formatMetric(maxPoint.y)} (${maxPoint.x}); điểm cuối ${trendText} so với điểm đầu.`;
}

function ReadonlyActionCard({ action }: { action: ActionItem }) {
  const priorityColors = {
    high: 'text-coral bg-coral-soft border-coral-soft',
    medium: 'text-amber-600 bg-amber-50 border-amber-200',
    low: 'text-slate-500 bg-slate-50 border-slate-200',
  };

  const priorityLabels = { high: 'Cao', medium: 'Trung bình', low: 'Thấp' };
  const categoryLabels = { task: 'Theo dõi', alert: 'Cảnh báo', report: 'Báo cáo' };

  return (
    <div className="p-3 border border-slate-100 rounded-lg bg-white hover:border-slate-200 hover:shadow-sm transition-all">
      <div className="flex justify-between items-start mb-1.5">
        <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded-md border uppercase tracking-wide ${priorityColors[action.priority] || priorityColors.medium}`}>
          {priorityLabels[action.priority]}
        </span>
        <span className="max-w-[96px] truncate text-[10px] font-semibold uppercase tracking-wide text-slate-400">
          {categoryLabels[action.type]}
        </span>
      </div>
      <p className="text-xs font-semibold text-slate-800 leading-snug">{action.title}</p>
    </div>
  );
}

export function ResultPanel({ data, isAdmin = false, onDrillClick, onBrushDrill }: { data: QueryResponse; isAdmin?: boolean; onDrillClick?: (dimension: string, value: string, yKey?: string, yLabel?: string) => void; onBrushDrill?: (dimension: string, dateFrom: string, dateTo: string, yKey?: string, yLabel?: string) => void }) {
  const [activeTab, setActiveTab] = useState<'overview' | 'data' | 'pipeline'>('overview');
  const publicDemoMode = PUBLIC_DEMO_MODE;
  // Operator view of the pipeline. Opt-in per environment and never in the
  // public demo — it shows the SQL, the plan and per-stage cost.
  const showPipelineTab =
    !publicDemoMode &&
    String(import.meta.env.VITE_SHOW_PIPELINE_TAB || '').trim() === '1';
  const emptyStateNeedsImport = isMissingWorkspaceDataSummary(data.insight?.summary || '');

  // Task 4: Compute data freshness from result rows (max date column value)
  const dataFreshness = useMemo(() => {
    const rows = data.rows || [];
    if (rows.length === 0) return null;
    const datePatterns = /^\d{4}-\d{2}-\d{2}/;
    const columns = data.columns || [];
    const dateCols = columns.filter(col =>
      /date|period|month|ngay|thang/i.test(col) ||
      (rows[0] && typeof rows[0][col] === 'string' && datePatterns.test(String(rows[0][col] || '')))
    );
    if (dateCols.length === 0) return null;
    let maxDate = '';
    for (const row of rows) {
      for (const col of dateCols) {
        const val = String(row[col] || '');
        if (datePatterns.test(val) && val > maxDate) maxDate = val;
      }
    }
    return maxDate ? maxDate.slice(0, 10) : null;
  }, [data.rows, data.columns]);
  const investigationMetric = String(data.planner?.kpis?.[0] || '').trim();
  const investigationSupported = Boolean(data.investigation_supported && investigationMetric);
  const investigationPeriod = deriveInvestigationPeriod(data);
  const investigationBlockedMessage = investigationSupported && !investigationPeriod
    ? 'Cần ít nhất một kỳ dữ liệu rõ ràng trong kết quả hiện tại để điều tra biến động.'
    : null;
  const handleExportPdf = () => {
    document.body.style.overflow = '';
    window.dispatchEvent(new CustomEvent('orca:before-print'));

    if (activeTab !== 'overview') {
      setActiveTab('overview');
      window.setTimeout(() => window.print(), 200);
      return;
    }
    window.print();
  };

  const chartsToRender = useMemo(() => {
    if (Array.isArray(data.charts) && data.charts.length > 0) {
      return data.charts;
    }
    if (data.chart_config) {
      return [data.chart_config];
    }
    return [];
  }, [data.charts, data.chart_config]);

  const FINANCIAL_MODES = new Set(['ranking', 'comparison', 'breakdown']);

  const kpiSummary = useMemo(() => {
    const queryMode = data.query_mode || data.planner?.query_mode || 'generic';
    if (!FINANCIAL_MODES.has(queryMode)) return null;

    const rows = data.rows || [];
    const columns = data.columns || [];
    const unitMeta = data.unit_metadata || {};

    // Only additive currency columns may be summed into a headline KPI.
    // unit_metadata.family is the authority; when a column carries no metadata
    // we fall back to a name heuristic but never treat a ratio/percentage
    // column as money (summing those produced misleading totals before).
    const RATIO_NAME = /(pct|percent|ratio|margin|growth|yoy|mom|tỷ|tỉ|biên|bình\s*quân)/i;
    const isCurrencyColumn = (col: string): boolean => {
      const meta = unitMeta[col];
      if (meta) return meta.family === 'currency_vnd';
      if (RATIO_NAME.test(col)) return false;
      return rows.some((row) => typeof row[col] === 'number');
    };

    const sumColumn = (col: string) =>
      rows.reduce((acc, row) => acc + (typeof row[col] === 'number' ? Number(row[col]) : 0), 0);
    const avgColumn = (col: string) => {
      const values = rows.map((row) => row[col]).filter((value) => typeof value === 'number') as number[];
      if (!values.length) return 0;
      return values.reduce((acc, value) => acc + Number(value), 0) / values.length;
    };

    const firstCurrencyMatch = (patterns: RegExp[]): string | null => {
      for (const col of columns) {
        if (!isCurrencyColumn(col)) continue;
        if (patterns.some((pattern) => pattern.test(col))) return col;
      }
      return null;
    };

    const items: Array<{ key: string; label: string; value: string; tone: string }> = [];
    const revenueCol = firstCurrencyMatch([/revenue/i, /doanh.?thu/i]);
    const costCol = firstCurrencyMatch([/cost/i, /chi.?phi/i, /chi.?phí/i]);
    const profitCol = firstCurrencyMatch([/profit/i, /loi.?nhuan/i, /lợi.?nhuận/i]);

    const scopedSumLabel = (base: string) =>
      queryMode === 'ranking' ? `${base} của ${rows.length} dòng hiển thị` : base;

    if (FINANCIAL_MODES.has(queryMode)) {
      if (revenueCol)
        items.push({ key: 'revenue', label: scopedSumLabel('Tổng doanh thu'), value: formatWithUnit(sumColumn(revenueCol), unitMeta[revenueCol]), tone: 'text-emerald-700 bg-emerald-50 border-emerald-100' });
      if (costCol)
        items.push({ key: 'cost', label: scopedSumLabel('Tổng chi phí'), value: formatWithUnit(sumColumn(costCol), unitMeta[costCol]), tone: 'text-amber-700 bg-amber-50 border-amber-100' });
      // Profit: a real profit column wins; otherwise derive from revenue − cost
      // (sound arithmetic on two additive currency columns, not a guess).
      if (profitCol)
        items.push({ key: 'profit', label: 'Lợi nhuận', value: formatWithUnit(sumColumn(profitCol), unitMeta[profitCol]), tone: 'text-cyan-700 bg-cyan-50 border-cyan-100' });
      else if (revenueCol && costCol)
        items.push({ key: 'profit', label: 'Lợi nhuận', value: formatWithUnit(sumColumn(revenueCol) - sumColumn(costCol), unitMeta[revenueCol]), tone: 'text-cyan-700 bg-cyan-50 border-cyan-100' });
    }

    const firstNumericMatch = (patterns: RegExp[]): string | null => {
      for (const col of columns) {
        if (!rows.some((row) => typeof row[col] === 'number')) continue;
        if (patterns.some((pattern) => pattern.test(col))) return col;
      }
      return null;
    };

    const oeeCol = firstNumericMatch([/^oee$/i]);
    const actualQtyCol = firstNumericMatch([/actual.?qty/i, /production.?yield/i, /sản.?lượng/i]);
    const inventoryCol = firstNumericMatch([/qty.?on.?hand/i, /inventory.?value/i, /tồn.?kho/i]);
    const wipCol = firstNumericMatch([/qty.?wip/i, /wip.?value/i]);
    const downtimeCol = firstNumericMatch([/duration.?minutes/i, /downtime.?minutes/i, /downtime.?hours/i]);

    if (oeeCol)
      items.push({ key: 'oee', label: 'OEE bình quân', value: formatWithUnit(avgColumn(oeeCol), unitMeta[oeeCol] || { family: 'ratio', precision: 1 }), tone: 'text-cyan-700 bg-cyan-50 border-cyan-100' });
    if (actualQtyCol)
      items.push({ key: 'volume', label: scopedSumLabel('Tổng sản lượng'), value: formatWithUnit(sumColumn(actualQtyCol), unitMeta[actualQtyCol]), tone: 'text-emerald-700 bg-emerald-50 border-emerald-100' });
    if (inventoryCol)
      items.push({ key: 'inventory', label: scopedSumLabel('Tồn kho'), value: formatWithUnit(sumColumn(inventoryCol), unitMeta[inventoryCol]), tone: 'text-blue-700 bg-blue-50 border-blue-100' });
    if (wipCol)
      items.push({ key: 'wip', label: scopedSumLabel('WIP'), value: formatWithUnit(sumColumn(wipCol), unitMeta[wipCol]), tone: 'text-violet-700 bg-violet-50 border-violet-100' });
    if (downtimeCol)
      items.push({ key: 'downtime', label: scopedSumLabel('Dừng máy'), value: formatWithUnit(sumColumn(downtimeCol), unitMeta[downtimeCol]), tone: 'text-amber-700 bg-amber-50 border-amber-100' });

    return items.length > 0 ? items : null;
  }, [data.columns, data.rows, data.query_mode, data.planner?.query_mode, data.unit_metadata]);

  const tabs: ResultTab[] = [
    { id: 'overview', label: 'Tổng quan', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'data', label: 'Dữ liệu', icon: <TableIcon className="w-4 h-4" /> },
    ...(showPipelineTab
      ? [{ id: 'pipeline' as const, label: 'Pipeline', icon: <ScanSearch className="w-4 h-4" /> }]
      : []),
  ];

  // C5.4: Hybrid mode — show analytics layout + RAG citation card below charts.
  // Only pure RAG responses skip the analytics layout entirely.
  if (data.response_type === 'rag') {
    return (
      <div className="result-panel flex flex-col bg-canvas w-full relative min-w-0 lg:h-full print:bg-white">
        <div className="p-4 sm:p-6 space-y-4 lg:flex-1 lg:overflow-y-auto">
          <RagAnswerCard
            question={data.question}
            hits={data.rag_hits || []}
            summary={data.direct_response || data.insight?.summary}
          />
        </div>
      </div>
    );
  }

  if (data.response_type === 'web_fusion') {
    const webSearchTone = data.web_search_status === 'locked'
      ? 'border-amber-200 bg-amber-50 text-amber-800'
      : data.web_search_status === 'failed'
        ? 'border-amber-200 bg-amber-50 text-amber-800'
        : data.web_search_status === 'off'
          ? 'border-slate-200 bg-slate-50 text-slate-700'
          : 'border-sky-200 bg-sky-50 text-sky-800';
    return (
      <div className="result-panel flex flex-col bg-canvas w-full relative min-w-0 lg:h-full print:bg-white">
        <div className="p-4 sm:p-6 space-y-4 lg:flex-1 lg:overflow-y-auto">
          {data.web_search_notice && (
            <div className={`rounded-2xl border px-4 py-3 text-sm font-medium ${webSearchTone}`}>
              {data.web_search_notice}
            </div>
          )}

          {data.data_period_notice && (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-800">
              {data.data_period_notice}
            </div>
          )}

          <div className="rounded-2xl border border-sky-200 bg-[linear-gradient(180deg,#f6fbff_0%,#eef7ff_100%)] p-5 shadow-card">
            <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-sky-700">Nguồn Ngoài Workspace</p>
            <h2 className="mt-2 text-lg font-bold text-slate-900">Thông tin web đã được tách riêng khỏi dữ liệu nội bộ</h2>
            <MarkdownLite
              text={data.direct_response || data.insight?.summary || 'Chưa có câu trả lời tổng hợp.'}
              className="mt-3 text-sm leading-relaxed text-slate-700"
            />
          </div>

          {data.rows && data.rows.length > 0 && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-bold text-slate-900">Dữ liệu công ty</h3>
                <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-[11px] font-semibold text-slate-600">
                  {data.rows.length} dòng
                </span>
              </div>
              <div className="mt-4 overflow-x-auto rounded-xl border border-slate-100">
                <table className="min-w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      {(data.columns || []).slice(0, 6).map((column) => (
                        <th key={column} className="px-3 py-2 font-semibold">{data.column_labels?.[column] || column}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(data.rows as Record<string, unknown>[]).slice(0, 5).map((row, index) => (
                      <tr key={index}>
                        {(data.columns || []).slice(0, 6).map((column) => (
                          <td key={column} className="px-3 py-2 text-slate-700">{String(row[column] ?? '')}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {data.rag_hits && data.rag_hits.length > 0 && (
            <div className="rounded-2xl border border-purple-100 bg-white p-5 shadow-card">
              <h3 className="text-sm font-bold text-slate-900">Tài liệu nội bộ liên quan</h3>
              <div className="mt-4 space-y-3">
                {data.rag_hits.slice(0, 3).map((hit, index) => (
                  <div key={hit.chunk_id || index} className="rounded-xl border border-slate-100 bg-slate-50 px-4 py-3">
                    <p className="text-sm font-semibold text-slate-800">{hit.title || hit.doc_id || `Nguồn ${index + 1}`}</p>
                    <p className="mt-1 line-clamp-3 text-sm text-slate-600">{hit.content}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card">
            <div className="flex items-center justify-between gap-3">
              <h3 className="text-sm font-bold text-slate-900">Nguồn đã dùng</h3>
              <span className="rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-[11px] font-semibold text-sky-700">
                {data.external_sources?.length || 0} nguồn
              </span>
            </div>
            <div className="mt-4 space-y-3">
              {(data.external_sources || []).map((source) => (
                <a
                  key={`${source.url}-${source.title}`}
                  href={source.url}
                  target="_blank"
                  rel="noreferrer"
                  className="block rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 transition hover:border-sky-200 hover:bg-white"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-slate-900">{source.title}</p>
                      <p className="mt-1 text-xs font-medium text-sky-700">{source.domain}</p>
                    </div>
                    {typeof source.confidence === 'number' && (
                      <span className="shrink-0 rounded-full border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-600">
                        {Math.round(source.confidence * 100)}%
                      </span>
                    )}
                  </div>
                  {source.excerpt && cleanSourceExcerpt(source.excerpt) && (
                    <p className="mt-2 text-sm leading-relaxed text-slate-600">{cleanSourceExcerpt(source.excerpt)}</p>
                  )}
                </a>
              ))}
              {(!data.external_sources || data.external_sources.length === 0) && (
                <p className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-4 py-4 text-sm text-slate-500">
                  {data.web_search_status === 'enabled'
                    ? 'Chưa có nguồn web nào đủ phù hợp để trích dẫn cho câu hỏi này.'
                    : 'Kết quả hiện tại không có trích dẫn web, nên phần này đang để trống.'}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="result-panel flex flex-col bg-canvas w-full relative min-w-0 lg:h-full print:h-auto print:bg-white print:overflow-visible">
      {/* shadcn Tabs Navigation */}
      <div className="bg-paper border-b border-line-soft px-4 sm:px-6 py-2.5 flex-none print:hidden">
        <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as 'overview' | 'data' | 'pipeline')}>
          <TabsList>
            {tabs.map((tab) => (
              <TabsTrigger key={tab.id} value={tab.id}>
                {tab.icon}
                {tab.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>

      <div className="result-panel-scroll p-4 sm:p-6 space-y-4 sm:space-y-6 lg:flex-1 lg:overflow-y-auto print:overflow-visible print:h-auto print:p-4">
        {dataFreshness && (
          <div className="-mt-2 mb-0">
            <Badge variant="secondary" className="text-[10px] font-medium">
              Dữ liệu đến: {dataFreshness}
            </Badge>
          </div>
        )}

        {(!data.rows || data.rows.length === 0) && !data.rag_hits?.length && activeTab === 'overview' && data.latency_ms > 0 && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-5 text-center space-y-2">
            <p className="text-sm font-semibold text-amber-800">
              {emptyStateNeedsImport ? 'Workspace chưa có đủ dữ liệu cho truy vấn này' : 'Không có bản ghi nào khớp bộ lọc hiện tại'}
            </p>
            <p className="text-xs text-amber-700 leading-relaxed">
              {emptyStateNeedsImport ? (
                <>
                  Bạn có thể chưa tải lên dữ liệu cho chủ đề này. Hãy vào <strong>Quản lý workspace → Thiết lập</strong> để tải dữ liệu Excel hoặc kiểm tra template đã chọn.
                </>
              ) : (
                <>
                  Câu hỏi đã chạy hợp lệ nhưng không có dòng nào thỏa điều kiện hiện tại. Thử nới thời gian, bỏ bớt bộ lọc hoặc đổi chiều phân tích để xem thêm dữ liệu.
                </>
              )}
            </p>
          </div>
        )}
        {activeTab === 'overview' && (
          <div className="space-y-4 sm:space-y-6">
            {kpiSummary && (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 sm:gap-4">
                {kpiSummary.map((kpi) => (
                  <div
                    key={kpi.key}
                    className={`rounded-xl border p-4 shadow-card transition-shadow hover:shadow-md ${kpi.tone}`}
                    style={{ animationDelay: `${kpiSummary.indexOf(kpi) * 60}ms` }}
                  >
                    <p className="text-[10px] font-bold uppercase tracking-widest opacity-70 mb-2">{kpi.label}</p>
                    <p className="text-xl font-bold leading-tight orca-tabular">{kpi.value}</p>
                  </div>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 sm:gap-6">
              <div className="xl:col-span-2 flex flex-col h-full">
                <ErrorBoundary area="insight">
                  <Suspense fallback={<InsightSkeleton />}>
                    <InsightView insight={data.insight} />
                  </Suspense>
                </ErrorBoundary>
              </div>
              
              <div className="flex flex-col gap-4">
                <div className="bg-paper p-3.5 sm:p-4 rounded-xl border border-line-soft shadow-card space-y-3 flex-1">
                  <h2 className="text-sm font-bold text-ink mb-1">Hành động đề xuất</h2>
                  {data.insight.actions && data.insight.actions.length > 0 ? (
                    data.insight.actions.map((act, i) => (
                      publicDemoMode || !InteractiveTaskCard ? (
                        <ReadonlyActionCard key={i} action={act} />
                      ) : (
                        <Suspense key={i} fallback={<ReadonlyActionCard action={act} />}>
                          <InteractiveTaskCard action={act} />
                        </Suspense>
                      )
                    ))
                  ) : (
                    <div className="text-sm text-ink-soft">Không có đề xuất.</div>
                  )}
                </div>

                <div className="mt-auto p-3.5 sm:p-4 bg-rail text-paper rounded-xl flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="space-y-0.5">
                    <p className="text-[10px] opacity-70 uppercase tracking-widest">Trạng thái</p>
                    <p className="text-sm font-medium">
                      {data.cached
                        ? '⚡ Đã phân tích tức thì'
                        : data.latency_ms < 5000
                        ? '✓ Đã hoàn thành'
                        : '✓ Đã phân tích xong'}
                    </p>
                    {isAdmin && data.observability?.estimated_cost_usd != null && data.observability.estimated_cost_usd > 0 && (
                      <p className="text-[10px] opacity-60 print:hidden">
                        ~${data.observability.estimated_cost_usd.toFixed(4)} · {data.observability.total_tokens?.toLocaleString()} tokens · {Math.round(data.observability.total_latency_ms)}ms
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleExportPdf}
                    className="px-3 py-1.5 bg-white/10 hover:bg-white/20 active:scale-95 rounded-lg text-xs font-medium transition-all print:hidden"
                    aria-label="Xuất báo cáo PDF"
                  >
                    Xuất PDF
                  </button>
                </div>
              </div>
            </div>

            <div className="space-y-3 sm:space-y-4">
              <h2 className="text-sm font-bold text-ink">Biểu đồ phân tích</h2>

              {chartsToRender.length > 0 ? (
                <div className="grid grid-cols-1 2xl:grid-cols-2 gap-3 sm:gap-4">
                  {chartsToRender.map((chart, idx) => {
                    const chartLabels = { ...(data.column_labels || {}), ...(chart.labels || {}) };
                    const displayTitle = sanitizeDisplayText(chart.title || '', chartLabels);
                    const displayDescription = sanitizeDisplayText(
                      (chart.description || '').trim() || buildFallbackChartDescription(chart, (chart.data?.length ? chart.data : data.rows) as Record<string, unknown>[], chartLabels),
                      chartLabels,
                    );
                    const displayTakeaway = chart.takeaway ? sanitizeDisplayText(chart.takeaway, chartLabels) : '';
                    const displaySourceNote = chart.source_note ? sanitizeDisplayText(chart.source_note, chartLabels) : '';
                    return (
                    <article key={`${chart.title}-${idx}`} className="bg-paper rounded-xl border border-line-soft p-4 shadow-card hover:shadow-md transition-shadow print:shadow-none print:break-inside-avoid print:border-slate-300">
                      {/* Name the chart, then state what it says, then explain how
                          to read it. A conclusion standing where the title belongs
                          reads as a caption with no subject. */}
                      <div className="mb-3">
                        <h3 className="text-sm font-semibold text-ink">{displayTitle}</h3>
                        {displayTakeaway && (
                          <p className="mt-1 text-[13px] font-medium leading-snug text-ink">{displayTakeaway}</p>
                        )}
                        <p className="mt-1 text-xs text-ink-soft leading-relaxed">{displayDescription}</p>
                      </div>

                      <div className="w-full">
                        {canRenderChart(chart, data.unit_metadata) ? (
                          <ErrorBoundary area="chart">
                            <Suspense fallback={<ChartSkeleton />}>
                              <ChartView config={chart} data={chart.data?.length ? chart.data : data.rows} columnLabels={data.column_labels} unitMetadata={data.unit_metadata} onDrillClick={onDrillClick} onBrushDrill={onBrushDrill} />
                            </Suspense>
                          </ErrorBoundary>
                        ) : (
                          <div className="min-h-[260px] space-y-3">
                            <p className="text-xs text-ink-soft">Không đủ thông tin định dạng — hiển thị bảng.</p>
                            <ErrorBoundary area="table">
                              <Suspense fallback={<div className="p-8 text-center text-ink-soft">Đang tải bảng dữ liệu...</div>}>
                                <TableView columns={data.columns} rows={data.rows} columnLabels={data.column_labels} unitMetadata={data.unit_metadata} />
                              </Suspense>
                            </ErrorBoundary>
                          </div>
                        )}
                      </div>
                      {displaySourceNote && (
                        <footer className="mt-2 text-[11px] leading-relaxed text-ink-faint">{displaySourceNote}</footer>
                      )}
                    </article>
                    );
                  })}
                </div>
              ) : (
                <div className="bg-paper rounded-lg border border-line-soft p-6 text-sm text-ink-soft">
                  Chưa có biểu đồ phù hợp để hiển thị cho kết quả hiện tại.
                </div>
              )}
            </div>

            {/* C5.4: Hybrid mode — RAG citations alongside SQL charts */}
            {data.query_mode === 'hybrid_sql_rag' && data.rag_hits && data.rag_hits.length > 0 && (
              <div className="space-y-2">
                <h2 className="text-sm font-bold text-ink">Tài liệu liên quan</h2>
                <RagAnswerCard
                  question={data.question}
                  hits={data.rag_hits}
                  summary={undefined}
                />
              </div>
            )}

            {/* "How I got this" — transparency disclosure (intent → plan → SQL → sources) */}
            <ExplainPanel data={data} isAdmin={isAdmin} />

            {/* F-TRUST.1: Evidence package */}
            {data.evidence && (
              <EvidenceCard evidence={data.evidence} />
            )}

            {/* F3: Investigation trigger — shown on analytics results when fully loaded */}
            {data.planner && investigationSupported && (
              <InvestigationTrigger
                metric={investigationMetric}
                period={investigationPeriod}
                autoRunBlockedMessage={investigationBlockedMessage}
                ready={data.latency_ms > 0}
              />
            )}
          </div>
        )}

        {activeTab === 'data' && (
          <div className="h-full bg-paper rounded-lg border border-line-soft overflow-hidden shadow-card flex flex-col min-h-[320px] sm:min-h-[400px]">
             <ErrorBoundary area="table">
               <Suspense fallback={<div className="p-8 text-center text-ink-soft">Đang tải bảng dữ liệu...</div>}>
                 <TableView columns={data.columns} rows={data.rows} columnLabels={data.column_labels} unitMetadata={data.unit_metadata} />
               </Suspense>
             </ErrorBoundary>
          </div>
        )}

        {activeTab === 'pipeline' && showPipelineTab && (
          <ErrorBoundary area="pipeline">
            <PipelinePanel data={data} />
          </ErrorBoundary>
        )}

      </div>
    </div>
  );
}
