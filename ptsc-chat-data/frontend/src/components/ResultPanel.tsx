import { lazy, Suspense, useMemo, useState } from 'react';
import { ActionItem, ChartConfig, MetricUnit, QueryResponse } from '../types';
import { LayoutDashboard, Table as TableIcon } from 'lucide-react';
import { ErrorBoundary } from './ErrorBoundary';
import { RagAnswerCard } from './RagAnswerCard';
import { EvidenceCard } from './EvidenceCard';
import { ExplainPanel } from './ExplainPanel';
import { InvestigationTrigger } from './InvestigationTrigger';
import { PUBLIC_DEMO_MODE } from '../publicDemo';

/** Open the current result panel as a printable HTML page in a new tab.
 *  Captures the rendered DOM of .result-panel-scroll, injects the page's
 *  stylesheets, and opens a new window so the user can Ctrl+P / Save as PDF.
 */
function exportResultAsHtml(title: string) {
  console.log('[ExportPDF] exportResultAsHtml called, title=', title);
  const el = document.querySelector('.result-panel-scroll');
  console.log('[ExportPDF] .result-panel-scroll found=', !!el);
  if (!el) { window.print(); return; }

  const styleLinks = Array.from(document.querySelectorAll('link[rel="stylesheet"]'))
    .map((l) => l.outerHTML)
    .join('\n');
  const styleTags = Array.from(document.querySelectorAll('style'))
    .map((s) => s.outerHTML)
    .join('\n');

  const html = `<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>${title}</title>
  ${styleLinks}
  ${styleTags}
  <style>
    body { background: #fff; margin: 0; padding: 16px; font-family: sans-serif; }
    .print\\:hidden { display: none !important; }
    @media print { .print\\:hidden { display: none !important; } }
  </style>
</head>
<body>
  ${el.innerHTML}
</body>
</html>`;

  const blob = new Blob([html], { type: 'text/html' });
  const url = URL.createObjectURL(blob);

  // Use <a target="_blank"> instead of window.open to bypass popup blockers
  const a = document.createElement('a');
  a.href = url;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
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
  id: 'overview' | 'data';
  label: string;
  icon: JSX.Element;
};

function formatMetric(value: number): string {
  const absValue = Math.abs(value);
  if (absValue >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)} tỷ`;
  if (absValue >= 1_000_000) return `${(value / 1_000_000).toFixed(2)} triệu`;
  if (absValue >= 1_000) return value.toLocaleString('vi-VN', { maximumFractionDigits: 0 });
  return value.toLocaleString('vi-VN', { maximumFractionDigits: 2 });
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
    const pattern = new RegExp(`(?<![A-Za-z0-9_])${key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9_])`, 'gi');
    output = output.replace(pattern, label);
  }

  return output;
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

  const priorityLabels = {
    high: 'Cao',
    medium: 'Trung bình',
    low: 'Thấp',
  };

  const categoryLabels = {
    task: 'Theo dõi',
    alert: 'Cảnh báo',
    report: 'Báo cáo',
  };

  return (
    <div className="p-3 border border-slate-100 rounded-md bg-white">
      <div className="flex justify-between items-start mb-1.5">
        <span
          className={`text-[10px] font-bold px-1.5 py-0.5 rounded border uppercase tracking-wide ${priorityColors[action.priority] || priorityColors.medium}`}
        >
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

export function ResultPanel({ data, isAdmin = false }: { data: QueryResponse; isAdmin?: boolean }) {
  const [activeTab, setActiveTab] = useState<'overview' | 'data'>('overview');
  const publicDemoMode = PUBLIC_DEMO_MODE;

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
  const handleExportPdf = () => {
    document.body.style.overflow = '';
    window.dispatchEvent(new CustomEvent('orca:before-print'));

    const title = `ORCA Report — ${data.question?.slice(0, 60) || 'Analytics'}`;

    console.log('[ExportPDF] clicked, activeTab=', activeTab, 'title=', title);

    if (activeTab !== 'overview') {
      setActiveTab('overview');
      window.setTimeout(() => exportResultAsHtml(title), 200);
      return;
    }
    exportResultAsHtml(title);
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

    const firstCurrencyMatch = (patterns: RegExp[]): string | null => {
      for (const col of columns) {
        if (!isCurrencyColumn(col)) continue;
        if (patterns.some((pattern) => pattern.test(col))) return col;
      }
      return null;
    };

    const revenueCol = firstCurrencyMatch([/revenue/i, /doanh.?thu/i]);
    const costCol = firstCurrencyMatch([/cost/i, /chi.?phi/i, /chi.?phí/i]);
    const profitCol = firstCurrencyMatch([/profit/i, /loi.?nhuan/i, /lợi.?nhuận/i]);

    if (!revenueCol && !costCol && !profitCol) return null;

    const items: Array<{ key: string; label: string; value: string; tone: string }> = [];
    if (revenueCol)
      items.push({ key: 'revenue', label: 'Tổng doanh thu', value: formatWithUnit(sumColumn(revenueCol), unitMeta[revenueCol]), tone: 'text-emerald-700 bg-emerald-50 border-emerald-100' });
    if (costCol)
      items.push({ key: 'cost', label: 'Tổng chi phí', value: formatWithUnit(sumColumn(costCol), unitMeta[costCol]), tone: 'text-amber-700 bg-amber-50 border-amber-100' });
    // Profit: a real profit column wins; otherwise derive from revenue − cost
    // (sound arithmetic on two additive currency columns, not a guess).
    if (profitCol)
      items.push({ key: 'profit', label: 'Lợi nhuận', value: formatWithUnit(sumColumn(profitCol), unitMeta[profitCol]), tone: 'text-cyan-700 bg-cyan-50 border-cyan-100' });
    else if (revenueCol && costCol)
      items.push({ key: 'profit', label: 'Lợi nhuận', value: formatWithUnit(sumColumn(revenueCol) - sumColumn(costCol), unitMeta[revenueCol]), tone: 'text-cyan-700 bg-cyan-50 border-cyan-100' });

    return items.length > 0 ? items : null;
  }, [data.columns, data.rows, data.query_mode, data.planner?.query_mode, data.unit_metadata]);

  const tabs: ResultTab[] = [
    { id: 'overview', label: 'Tổng quan', icon: <LayoutDashboard className="w-4 h-4" /> },
    { id: 'data', label: 'Dữ liệu', icon: <TableIcon className="w-4 h-4" /> },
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

  return (
    <div className="result-panel flex flex-col bg-canvas w-full relative min-w-0 lg:h-full print:h-auto print:bg-white print:overflow-visible">
      {/* Tabs Navigation */}
      <nav className="flex overflow-x-auto bg-paper border-b border-line-soft px-3 sm:px-6 flex-none print:hidden gap-2">
        {tabs.map(tab => (
          <button
            type="button"
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`my-2 shrink-0 whitespace-nowrap py-2 px-3 sm:py-2.5 sm:px-4 text-sm font-medium flex items-center gap-2 rounded-md transition-colors ${
              activeTab === tab.id
                ? 'bg-rail text-orca-amber font-semibold border border-rail'
                : 'text-ink-soft hover:text-ink hover:bg-paper-soft border border-transparent'
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </nav>

      <div className="result-panel-scroll p-4 sm:p-6 space-y-4 sm:space-y-6 lg:flex-1 lg:overflow-y-auto print:overflow-visible print:h-auto print:p-4">
        {/* Task 4: Data freshness indicator */}
        {dataFreshness && (
          <p className="text-[11px] text-slate-400 -mt-2 mb-0">
            Dữ liệu đến: {dataFreshness}
          </p>
        )}

        {/* Task 5: Empty-state coaching when no rows */}
        {(!data.rows || data.rows.length === 0) && !data.rag_hits?.length && activeTab === 'overview' && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-5 text-center space-y-2">
            <p className="text-sm font-medium text-amber-800">Không tìm thấy dữ liệu cho truy vấn này</p>
            <p className="text-xs text-amber-700 leading-relaxed">
              Bạn có thể chưa tải lên dữ liệu cho chủ đề này. Hãy vào <strong>Quản lý workspace → Thiết lập</strong> để tải dữ liệu Excel hoặc kiểm tra template đã chọn.
            </p>
          </div>
        )}
        {activeTab === 'overview' && (
          <div className="space-y-4 sm:space-y-6">
            {kpiSummary && (
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 sm:gap-4">
                {kpiSummary.map((kpi) => (
                  <div key={kpi.key} className={`rounded-lg border p-3.5 sm:p-4 shadow-card ${kpi.tone}`}>
                    <p className="text-xs font-semibold uppercase tracking-wide opacity-80">{kpi.label}</p>
                    <p className="mt-2 text-lg font-bold leading-tight orca-tabular text-right">{kpi.value}</p>
                  </div>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 sm:gap-6">
              <div className="xl:col-span-2 flex flex-col h-full">
                <ErrorBoundary area="insight">
                  <Suspense fallback={<div className="bg-paper p-5 rounded-lg border border-line-soft text-sm text-ink-soft">Đang tải insight...</div>}>
                    <InsightView insight={data.insight} />
                  </Suspense>
                </ErrorBoundary>
              </div>
              
              <div className="flex flex-col gap-4">
                <div className="bg-paper p-3.5 sm:p-4 rounded-lg border border-line-soft shadow-card space-y-3 flex-1">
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

                <div className="mt-auto p-3.5 sm:p-4 bg-rail text-paper rounded-lg flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="space-y-0.5">
                    <p className="text-[10px] opacity-70 uppercase tracking-tighter">Trạng thái</p>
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
                    className="px-3 py-1.5 bg-white/10 hover:bg-white/20 rounded text-xs font-medium transition-all print:hidden"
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
                  {chartsToRender.map((chart, idx) => (
                    <article key={`${chart.title}-${idx}`} className="bg-paper rounded-lg border border-line-soft p-3 sm:p-4 shadow-card print:shadow-none print:break-inside-avoid print:border-slate-300">
                      <div className="mb-3">
                        <h3 className="text-sm font-semibold text-ink">{sanitizeDisplayText(chart.title || '', data.column_labels || {})}</h3>
                        <p className="mt-1 text-xs text-ink-soft leading-relaxed">
                          {sanitizeDisplayText(
                            (chart.description || '').trim() || buildFallbackChartDescription(chart, data.rows as Record<string, unknown>[], data.column_labels || {}),
                            data.column_labels || {},
                          )}
                        </p>
                      </div>

                      <div className="min-h-[260px] h-[260px] sm:min-h-[320px] sm:h-[320px]">
                        <ErrorBoundary area="chart">
                          <Suspense fallback={<div className="h-full flex items-center justify-center text-gray-500">Đang tải biểu đồ...</div>}>
                            <ChartView config={chart} data={data.rows} columnLabels={data.column_labels} unitMetadata={data.unit_metadata} />
                          </Suspense>
                        </ErrorBoundary>
                      </div>
                    </article>
                  ))}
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
            {data.planner && (
              <InvestigationTrigger
                metric={data.planner.kpis?.[0] || ''}
                period={data.planner.time_grain || ''}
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

      </div>
    </div>
  );
}
