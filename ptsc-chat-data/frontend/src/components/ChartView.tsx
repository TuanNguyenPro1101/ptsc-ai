import { useEffect, useRef, useState } from 'react';
import { ChartConfig, MetricUnit } from '../types';
import { copyChartToPng } from '../lib/chartExport';
import {
  ResponsiveContainer, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ComposedChart, AreaChart, Area, LabelList, Brush, ReferenceLine
} from 'recharts';

/** C2 brush: map a Recharts brush window (start/end indices) to the x-axis
 *  values at those positions. Pure + exported for unit testing. Returns null
 *  when the selection is the full extent (no-op) or indices are invalid. */
export function brushWindowToRange(
  data: any[], xKey: string, startIndex?: number, endIndex?: number,
): { from: string; to: string } | null {
  if (!Array.isArray(data) || data.length === 0) return null;
  if (startIndex == null || endIndex == null) return null;
  const lo = Math.max(0, Math.min(startIndex, endIndex));
  const hi = Math.min(data.length - 1, Math.max(startIndex, endIndex));
  if (lo === 0 && hi === data.length - 1) return null; // full range → nothing to drill
  const from = data[lo]?.[xKey];
  const to = data[hi]?.[xKey];
  if (from == null || to == null) return null;
  return { from: String(from), to: String(to) };
}

export function resolveOrientation(
  config: { orientation?: 'vertical' | 'horizontal' | null; type: string; x_key: string },
  data: any[],
): 'vertical' | 'horizontal' {
  if (config.orientation) return config.orientation;
  if (config.type !== 'bar') return 'vertical';
  const labels = data.map((row) => String(row?.[config.x_key] ?? ''));
  const longest = labels.reduce((max, label) => Math.max(max, label.length), 0);
  return longest > 12 || labels.length > 8 ? 'horizontal' : 'vertical';
}

/** Split a category label over at most `maxLines` lines at word boundaries.
 *  A department here is "Ban Nghiên cứu Phát triển và Chuyển đổi số" — cutting
 *  it to one truncated line ("Ban Nghiên cứu Phát...") loses the identity of the
 *  bar, which is the one thing a category axis exists to carry. */
export function wrapCategoryLabel(text: string, maxChars: number, maxLines = 2): string[] {
  const words = String(text ?? '').trim().split(/\s+/).filter(Boolean);
  if (!words.length || maxChars < 4) return words.length ? [String(text)] : [];
  const clip = (line: string) => (line.length > maxChars ? `${line.slice(0, maxChars - 1)}…` : line);
  const lines: string[] = [];
  let current = '';
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length <= maxChars) {
      current = candidate;
      continue;
    }
    if (current) lines.push(current);
    current = clip(word);
  }
  if (current) lines.push(current);
  if (lines.length <= maxLines) return lines;
  const kept = lines.slice(0, maxLines);
  kept[maxLines - 1] = clip(`${kept[maxLines - 1]} ${lines[maxLines].split(' ')[0]}`);
  return kept;
}

const DEFAULT_COLORS = ['var(--color-viz-1)', 'var(--color-viz-2)', 'var(--color-viz-3)', 'var(--color-viz-4)', 'var(--color-viz-5)', 'var(--color-viz-6)'];
const CHART_GRID = 'var(--color-line-soft)';
const CHART_TICK = 'var(--color-ink-soft)';
const CHART_LABEL = 'var(--color-ink-mid)';
const CHART_HOVER = 'var(--color-paper-soft)';

export function barFill(
  row: Record<string, unknown>,
  index: number,
  options: {
    highlight?: string[] | null;
    chartColors: string[];
    categoryKey?: string;
  },
): string {
  const categoryValue = options.categoryKey
    ? row?.[options.categoryKey]
    : row?.nhom ?? row?.name ?? row?.category ?? Object.values(row || {}).find((value) => typeof value === 'string');
  const category = String(categoryValue ?? '');
  const colors = options.chartColors.length ? options.chartColors : DEFAULT_COLORS;
  const numericFields = Object.values(row || {}).filter(
    (value) => typeof value === 'number' && Number.isFinite(value),
  );

  // A grouped bar chart keeps its existing series palette. Story colouring is
  // for one-series categorical charts where colour carries the conclusion.
  if (numericFields.length > 1) return colors[index % colors.length];
  if (category.toLowerCase().endsWith('còn lại')) return 'var(--color-viz-neutral)';

  const highlight = options.highlight || [];
  if (highlight.length > 0) {
    return highlight.includes(category) ? 'var(--color-viz-1)' : 'var(--color-viz-neutral)';
  }

  // One series, nothing to single out: one colour. Giving every bar its own
  // colour implies the colours mean something, and here they would not.
  return colors[0];
}

// ── Custom Tooltip ────────────────────────────────────────────────────────────

interface TooltipPayloadItem {
  dataKey: string;
  value: unknown;
  color?: string;
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: TooltipPayloadItem[];
  label?: string;
  labelForField: (field: string) => string;
  formatMetricValue: (name: string, value: unknown) => string;
}

function CustomTooltip({ active, payload, label, labelForField, formatMetricValue }: CustomTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div
      className="rounded-xl shadow-lg px-4 py-3 text-sm max-w-[240px]"
      style={{
        backgroundColor: 'var(--color-paper)',
        border: '1px solid var(--color-line-soft)',
        boxShadow: 'var(--shadow-card)',
      }}
    >
      {label != null && (
        <p className="font-semibold text-ink mb-2 truncate">{String(label)}</p>
      )}
      <div className="flex flex-col gap-1.5">
        {payload.map((entry) => (
          <div key={entry.dataKey} className="flex items-center gap-2">
            <span
              className="inline-block w-2.5 h-2.5 rounded-full flex-shrink-0"
              style={{ backgroundColor: entry.color || 'var(--color-viz-1)' }}
            />
            <span className="text-ink-soft truncate flex-1">{labelForField(entry.dataKey)}</span>
            <span className="font-medium text-ink ml-1 whitespace-nowrap">
              {formatMetricValue(entry.dataKey, entry.value)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Loading / Empty / Error states ────────────────────────────────────────────

function ChartSpinner() {
  return (
    <div className="h-full min-h-[280px] flex flex-col items-center justify-center gap-3 text-ink-faint">
      <div className="w-8 h-8 rounded-full border-2 border-[var(--color-line-soft)] border-t-[var(--color-viz-1)] animate-spin" />
      <span className="text-sm">Đang tải biểu đồ...</span>
    </div>
  );
}

function ChartEmpty() {
  return (
    <div className="h-full min-h-[280px] flex flex-col items-center justify-center gap-3 text-ink-faint">
      <svg width="40" height="40" viewBox="0 0 40 40" fill="none" aria-hidden="true">
        <rect x="4" y="20" width="8" height="16" rx="2" fill="currentColor" opacity="0.25" />
        <rect x="16" y="12" width="8" height="24" rx="2" fill="currentColor" opacity="0.35" />
        <rect x="28" y="6" width="8" height="30" rx="2" fill="currentColor" opacity="0.2" />
      </svg>
      <span className="text-sm">Không đủ dữ liệu để vẽ biểu đồ</span>
    </div>
  );
}

function ChartError({ message }: { message: string }) {
  return (
    <div className="h-full min-h-[280px] flex flex-col items-center justify-center gap-2 text-ink-faint">
      <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
        <circle cx="16" cy="16" r="14" stroke="currentColor" strokeWidth="1.5" opacity="0.4" />
        <path d="M16 10v7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" opacity="0.6" />
        <circle cx="16" cy="22" r="1.5" fill="currentColor" opacity="0.6" />
      </svg>
      <span className="text-sm font-medium">Không thể hiển thị biểu đồ</span>
      {message && <span className="text-xs opacity-60 text-center max-w-[200px]">{message}</span>}
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export function ChartView({
  config,
  data: tableRows,
  columnLabels,
  unitMetadata,
  isLoading = false,
  error = null,
  onDrillClick,
  onBrushDrill,
}: {
  config: ChartConfig;
  data: any[];
  columnLabels?: Record<string, string>;
  unitMetadata?: Record<string, MetricUnit>;
  isLoading?: boolean;
  error?: string | null;
  /** C2 drill-down: called when user clicks a drillable bar/segment.
   *  Only fires when config.drillable === true.
   *  @param dimension - the drill dimension (config.drill_dim or config.x_key)
   *  @param value     - the clicked x-axis value (e.g. "Offshore", "2024-03")
   */
  onDrillClick?: (dimension: string, value: string, yKey?: string, yLabel?: string) => void;
  /** C2 brush: called when the user confirms a time-range selection on a
   *  brushable line/area chart. Only fires when config.brushable === true.
   *  yKey/yLabel carry the primary metric so the drill modal can label correctly. */
  onBrushDrill?: (dimension: string, dateFrom: string, dateTo: string, yKey?: string, yLabel?: string) => void;
}) {
  const [isCompact, setIsCompact] = useState(false);
  const [visible, setVisible] = useState(false);
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const [copying, setCopying] = useState(false);
  const [copyFeedback, setCopyFeedback] = useState('');
  // A chart usually plots the answer's own rows. config.data carries rows the
  // backend derived for this chart alone (e.g. the PMO breakdown behind a scalar
  // answer, where the table has a single row).
  const data = config.data?.length ? config.data : tableRows;
  const type = config.type;
  const showValueLabels = !isCompact && data.length <= 14 && config.y_keys.length <= 2;
  const showPieLabels = !isCompact && data.length <= 8;
  const chartColors = config.colors?.length ? config.colors : DEFAULT_COLORS;
  const orientation = resolveOrientation(config, data);
  const isHorizontalBar = type === 'bar' && orientation === 'horizontal';
  const longestCategoryLabel = data.reduce(
    (max, row) => Math.max(max, String(row?.[config.x_key] ?? '').length),
    0,
  );
  // Two lines of ~24 characters hold every department name PMO has, so the axis
  // is sized for the wrapped width, not the raw one.
  const categoryAxisWidth = Math.min(190, Math.max(72, Math.min(longestCategoryLabel, 24) * 6.8 + 16));
  const categoryMaxChars = Math.max(10, Math.floor((categoryAxisWidth - 16) / 6.8));
  // A horizontal bar chart GROWS with its categories instead of squeezing them
  // into a fixed box: 27 departments in 320px gives each one 11px, so the bars
  // touch and the names collide. The chart asks for the height it needs, capped
  // so one card cannot run away with the page.
  const CHART_BASE_HEIGHT = isCompact ? 260 : 320;
  const categoryBand = isCompact ? 24 : 28;
  const horizontalChartHeight = Math.max(
    CHART_BASE_HEIGHT,
    Math.min(820, 76 + data.length * categoryBand),
  );
  const chartHeight = isHorizontalBar ? horizontalChartHeight : CHART_BASE_HEIGHT;
  const bandHeight = isHorizontalBar ? (chartHeight - 76) / Math.max(data.length, 1) : 0;

  useEffect(() => {
    const updateCompact = () => setIsCompact(window.innerWidth < 640);
    updateCompact();
    window.addEventListener('resize', updateCompact);
    return () => window.removeEventListener('resize', updateCompact);
  }, []);

  useEffect(() => {
    const raf = requestAnimationFrame(() => setVisible(true));
    return () => cancelAnimationFrame(raf);
  }, []);

  type MetricKind = 'ratio' | 'currency' | 'days' | 'count';

  if (isLoading) return <ChartSpinner />;
  if (error) return <ChartError message={error} />;
  if (!data || data.length === 0 || !config.x_key || !config.y_keys.length) {
    return <ChartEmpty />;
  }

  const formatYAxis = (val: number) => {
    if (val >= 1000000) return `${(val / 1000000).toFixed(1)}M`;
    if (val >= 1000) return `${(val / 1000).toFixed(1)}k`;
    // Never dump a raw float onto an axis/data label (prod: a ratio metric like
    // inventory_on_hand_days = 0.717520215633423 rendered full-precision). Round
    // non-integers to 2 dp with vi-VN grouping; integers stay exact.
    return Number.isInteger(val)
      ? val.toLocaleString('vi-VN')
      : val.toLocaleString('vi-VN', { maximumFractionDigits: 2 });
  };

  const metricKind = (field: string): MetricKind => {
    const family = unitMetadata?.[field]?.family;
    if (family === 'ratio' || family === 'percentage') return 'ratio';
    if (family === 'currency_vnd') return 'currency';
    if (family === 'count') return 'count';
    const normalized = String(field || '').toLowerCase();
    if (/(margin|progress|rate|ratio|spi)/i.test(normalized)) return 'ratio';
    if (/(man_days|ngày công|days)/i.test(normalized)) return 'days';
    if (/(revenue|cost|profit|value|billing|gap|billed)/i.test(normalized)) return 'currency';
    return 'count';
  };

  const maxAbsValue = (field: string): number => {
    return data.reduce((acc, row) => {
      const value = row?.[field];
      if (typeof value !== 'number' || Number.isNaN(value)) return acc;
      return Math.max(acc, Math.abs(value));
    }, 0);
  };

  const formatYAxisByField = (field: string, value: number): string => {
    const unit = unitMetadata?.[field];
    if (unit?.family === 'currency_vnd') {
      const scale = unit.scale || 1;
      const suffix = unit.unit === 'tỷ đồng' ? ' tỷ' : unit.unit === 'triệu đồng' ? ' tr' : unit.unit === 'nghìn đồng' ? 'k' : 'đ';
      return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 1 })}${suffix}`;
    }
    const kind = metricKind(field);
    if (kind === 'ratio') {
      const ratioMax = maxAbsValue(field);
      const percentValue = unit?.family === 'percentage' || unit?.already_scaled ? value : (ratioMax <= 1.5 ? value * 100 : value);
      return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}%`;
    }
    if (kind === 'days') {
      return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 1 })}`;
    }
    return formatYAxis(value);
  };

  const formatXAxis = (value: unknown) => {
    const text = String(value ?? '');
    return text.length > 14 ? `${text.slice(0, 14)}...` : text;
  };

  // Two lines need ~24px of band. The chart now grows to give each category its
  // own band, so this is a real measurement rather than a guess from the count:
  // a wrapped label that would sit on its neighbour goes back to one line.
  const categoryLines = bandHeight >= 24 ? 2 : 1;
  const renderCategoryTick = ({ x, y, payload }: any) => {
    const lines = wrapCategoryLabel(String(payload?.value ?? ''), categoryMaxChars, categoryLines);
    const top = -((lines.length - 1) * 5) + 4;
    return (
      <text x={x} y={y} textAnchor="end" fill={CHART_TICK} fontSize={isCompact ? 10 : 11}>
        {lines.map((line, index) => (
          <tspan key={line + index} x={x} dy={index === 0 ? top : 11}>{line}</tspan>
        ))}
      </text>
    );
  };

  const formatDataLabel = (field: string, value: unknown) => {
    if (typeof value !== 'number') return '';
    return formatYAxisByField(field, value);
  };

  const labelForField = (field: string) => config.labels?.[field] || columnLabels?.[field] || field;

  const formatMetricValue = (name: string, value: unknown): string => {
    if (typeof value !== 'number') return String(value ?? '-');
    const unit = unitMetadata?.[name];
    if (unit?.family === 'currency_vnd') {
      const scale = unit.scale || 1;
      return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })} ${unit.unit || 'đồng'}`;
    }
    if (unit?.family === 'ratio' || unit?.family === 'percentage') {
      const percentValue = unit.family === 'percentage' || unit.already_scaled ? value : (Math.abs(value) <= 1.5 ? value * 100 : value);
      return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })}%`;
    }
    const normalized = name.toLowerCase();
    if (/(margin|progress|rate|ratio|spi)/i.test(normalized)) {
      return `${(value * 100).toLocaleString('vi-VN', { maximumFractionDigits: 2 })}%`;
    }
    if (/(man_days|ngày công|days)/i.test(normalized)) {
      return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} ngày`;
    }
    if (/(revenue|cost|profit|value|billing|gap|billed)/i.test(normalized)) {
      return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} đ`;
    }
    return value.toLocaleString('vi-VN', { maximumFractionDigits: 3 });
  };

  const legendFormatter = (value: string) => {
    const text = String(labelForField(String(value ?? '')));
    return text.length > 20 ? `${text.slice(0, 20)}...` : text;
  };

  // Shared custom tooltip renderer (closure over labelForField / formatMetricValue)
  const renderTooltip = (props: any) => (
    <CustomTooltip {...props} labelForField={labelForField} formatMetricValue={formatMetricValue} />
  );

  const chartMargin = isCompact
    ? { top: 36, right: 8, left: 0, bottom: 52 }
    : { top: 48, right: 20, left: 8, bottom: 72 };

  const xAxisProps = {
    axisLine: false,
    tickLine: false,
    tick: { fill: CHART_TICK, fontSize: isCompact ? 10 : 11 },
    tickFormatter: formatXAxis,
    angle: isCompact ? 0 : -35,
    textAnchor: isCompact ? 'middle' as const : 'end' as const,
    height: isCompact ? 40 : 56,
    interval: data.length > 12 ? 'preserveStartEnd' as const : 0,
    padding: { left: 10, right: 10 } as const,
  };

  const yAxisProps = {
    axisLine: false,
    tickLine: false,
    tick: { fill: CHART_TICK, fontSize: 12 },
    width: 56,
  };

  const legendProps = {
    verticalAlign: 'top' as const,
    align: isCompact ? 'left' as const : 'right' as const,
    height: isCompact ? 24 : 30,
    iconSize: 8,
    formatter: legendFormatter,
    wrapperStyle: { fontSize: isCompact ? '10px' : '11px', lineHeight: isCompact ? '14px' : '16px' },
  };
  const showLegend = config.y_keys.length > 1;

  // C2: drill-down helper — only fires when config.drillable + onDrillClick provided
  const primaryYKey = config.y_keys?.[0];
  const primaryYLabel = primaryYKey ? (config.labels?.[primaryYKey] || columnLabels?.[primaryYKey] || primaryYKey) : undefined;

  const handleBarClick = (barData: any) => {
    if (!config.drillable || !onDrillClick) return;
    const dim = config.drill_dim || config.x_key;
    const val = barData?.[config.x_key] ?? barData?.activeLabel ?? barData?.name;
    if (dim && val != null) onDrillClick(String(dim), String(val), primaryYKey, primaryYLabel);
  };

  const handlePieClick = (pieData: any) => {
    if (!config.drillable || !onDrillClick) return;
    const dim = config.drill_dim || config.x_key;
    const val = pieData?.name ?? pieData?.[config.x_key];
    if (dim && val != null) onDrillClick(String(dim), String(val), primaryYKey, primaryYLabel);
  };

  const drillCursor = config.drillable && onDrillClick ? 'pointer' : undefined;

  // C2 brush: track the pending range; only re-query on explicit confirm (a raw
  // onChange would spam the pipeline on every drag tick).
  const brushEnabled = !!config.brushable && !!onBrushDrill && data.length > 2;
  const [brushWindow, setBrushWindow] = useState<{ from: string; to: string } | null>(null);
  const handleBrushChange = (range: any) => {
    setBrushWindow(brushWindowToRange(data, config.x_key, range?.startIndex, range?.endIndex));
  };
  const confirmBrushDrill = () => {
    if (!brushWindow || !onBrushDrill) return;
    onBrushDrill(String(config.drill_dim || config.x_key), brushWindow.from, brushWindow.to, primaryYKey, primaryYLabel);
    setBrushWindow(null);
  };

  const handleCopyChart = async () => {
    if (!chartContainerRef.current || copying) return;
    setCopying(true);
    setCopyFeedback('');
    try {
      const method = await copyChartToPng(chartContainerRef.current, config.source_note || '');
      setCopyFeedback(method === 'clipboard' ? 'Đã sao chép biểu đồ' : 'Đã tải PNG');
    } catch {
      setCopyFeedback('Không thể sao chép biểu đồ');
    } finally {
      setCopying(false);
    }
  };

  const referenceLine = config.reference && Number.isFinite(config.reference.value) ? (
    <ReferenceLine
      x={isHorizontalBar ? config.reference.value : undefined}
      y={isHorizontalBar ? undefined : config.reference.value}
      stroke="var(--color-viz-2)"
      strokeDasharray="4 4"
      label={{
        value: config.reference.label,
        // On a horizontal chart the line runs top-to-bottom: a label hung off its
        // right edge is clipped by the plot, and one dropped mid-plot lands on the
        // bars. Park it above the line instead.
        position: isHorizontalBar ? 'top' : 'right',
        fill: CHART_TICK,
        fontSize: 10,
      }}
    />
  ) : null;

  const renderChart = () => {
    switch (type) {
      case 'bar':
        if (isHorizontalBar) {
          return (
            <BarChart
              data={data}
              layout="vertical"
              barCategoryGap="22%"
              margin={isCompact ? { top: 36, right: 28, left: 8, bottom: 20 } : { top: 40, right: 44, left: 8, bottom: 24 }}
              onClick={handleBarClick}
              style={{ cursor: drillCursor }}
            >
              {!showValueLabels && <CartesianGrid horizontal={false} strokeDasharray="3 3" stroke={CHART_GRID} />}
              <XAxis
                type="number"
                hide={showValueLabels}
                axisLine={false}
                tickLine={false}
                tick={{ fill: CHART_TICK, fontSize: 12 }}
                tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)}
              />
              <YAxis
                type="category"
                dataKey={config.x_key}
                width={categoryAxisWidth}
                axisLine={false}
                tickLine={false}
                tick={renderCategoryTick}
                interval={0}
              />
              <Tooltip cursor={{ fill: CHART_HOVER }} content={renderTooltip} />
              {showLegend && <Legend {...legendProps} />}
              {referenceLine}
              {config.y_keys.map((key, i) => (
                <Bar key={key} dataKey={key} fill={chartColors[i % chartColors.length]} radius={[0, 6, 6, 0]} maxBarSize={56} isAnimationActive animationDuration={600} animationEasing="ease-out">
                  {data.map((row, rowIndex) => (
                    <Cell key={`cell-${key}-${rowIndex}`} fill={barFill(row, i, { highlight: config.highlight, chartColors, categoryKey: config.x_key })} />
                  ))}
                  {showValueLabels && (
                    <LabelList dataKey={key} position="right" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                  )}
                </Bar>
              ))}
            </BarChart>
          );
        }
        return (
          <BarChart data={data} margin={chartMargin} onClick={handleBarClick} style={{ cursor: drillCursor }}>
            {!showValueLabels && <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={CHART_GRID} />}
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis hide={showValueLabels} {...yAxisProps} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip cursor={{ fill: CHART_HOVER }} content={renderTooltip} />
            {showLegend && <Legend {...legendProps} />}
            {referenceLine}
            {config.y_keys.map((key, i) => (
              <Bar key={key} dataKey={key} fill={chartColors[i % chartColors.length]} radius={[6, 6, 0, 0]} maxBarSize={56} isAnimationActive animationDuration={600} animationEasing="ease-out">
                {data.map((row, rowIndex) => (
                  <Cell key={`cell-${key}-${rowIndex}`} fill={barFill(row, i, { highlight: config.highlight, chartColors, categoryKey: config.x_key })} />
                ))}
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                )}
              </Bar>
            ))}
          </BarChart>
        );
      case 'line':
        return (
          <LineChart data={data} margin={chartMargin}>
            {!showValueLabels && <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={CHART_GRID} />}
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis hide={showValueLabels} {...yAxisProps} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip content={renderTooltip} />
            {showLegend && <Legend {...legendProps} />}
            {referenceLine}
            {config.y_keys.map((key, i) => (
              <Line key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} strokeWidth={2.5} dot={{ r: 3, strokeWidth: 1.5, fill: 'var(--color-paper)' }} activeDot={{ r: 5 }} isAnimationActive animationDuration={700}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                )}
              </Line>
            ))}
            {brushEnabled && (
              <Brush dataKey={config.x_key} height={22} stroke="var(--color-viz-1)" travellerWidth={8} onChange={handleBrushChange} />
            )}
          </LineChart>
        );
      case 'area':
        return (
          <AreaChart data={data} margin={chartMargin}>
            <defs>
              {config.y_keys.map((key, i) => (
                <linearGradient key={key} id={`area-grad-${key}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={chartColors[i % chartColors.length]} stopOpacity={0.25} />
                  <stop offset="95%" stopColor={chartColors[i % chartColors.length]} stopOpacity={0.03} />
                </linearGradient>
              ))}
            </defs>
            {!showValueLabels && <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={CHART_GRID} />}
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis hide={showValueLabels} {...yAxisProps} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip content={renderTooltip} />
            {showLegend && <Legend {...legendProps} />}
            {referenceLine}
            {config.y_keys.map((key, i) => (
              <Area key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} fill={`url(#area-grad-${key})`} strokeWidth={2.2} isAnimationActive animationDuration={700}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                )}
              </Area>
            ))}
            {brushEnabled && (
              <Brush dataKey={config.x_key} height={22} stroke="var(--color-viz-1)" travellerWidth={8} onChange={handleBrushChange} />
            )}
          </AreaChart>
        );
      case 'combo': {
        const primaryKey = config.y_keys[0] || '';
        const primaryKind = metricKind(primaryKey);
        const useDualAxis = config.y_keys.some((key, idx) => idx > 0 && metricKind(key) !== primaryKind);

        return (
          <ComposedChart data={data} margin={chartMargin}>
            {!showValueLabels && <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={CHART_GRID} />}
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis
              yAxisId="left"
              hide={showValueLabels}
              {...yAxisProps}
              tickFormatter={(val: number) => formatYAxisByField(primaryKey, val)}
            />
            {useDualAxis && (
              <YAxis
                yAxisId="right"
                orientation="right"
                hide={showValueLabels}
                {...yAxisProps}
                tickFormatter={(val: number) => {
                  const secondaryKey = config.y_keys.find((key, idx) => idx > 0 && metricKind(key) !== primaryKind) || config.y_keys[1];
                  return formatYAxisByField(secondaryKey || '', val);
                }}
              />
            )}
            <Tooltip content={renderTooltip} />
            {showLegend && <Legend {...legendProps} />}
            {referenceLine}
            {config.y_keys.map((key, i) => {
              const keyKind = metricKind(key);
              const yAxisId = useDualAxis && keyKind !== primaryKind ? 'right' : 'left';
              if (i === 0) {
                return (
                  <Bar key={key} yAxisId="left" dataKey={key} fill={chartColors[0]} radius={[6, 6, 0, 0]} maxBarSize={56} isAnimationActive animationDuration={600} animationEasing="ease-out">
                    {data.map((row, rowIndex) => (
                      <Cell key={`cell-${key}-${rowIndex}`} fill={barFill(row, i, { highlight: config.highlight, chartColors, categoryKey: config.x_key })} />
                    ))}
                    {showValueLabels && (
                      <LabelList dataKey={key} position="top" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                    )}
                  </Bar>
                );
              }

              return (
                <Line key={key} yAxisId={yAxisId} type="monotone" dataKey={key} stroke={chartColors[1] || 'var(--color-orca-amber)'} strokeWidth={2.5} dot={{ r: 3, fill: 'var(--color-paper)', strokeWidth: 1.5 }} isAnimationActive animationDuration={700}>
                  {showValueLabels && (
                    <LabelList dataKey={key} position="top" formatter={(value: unknown) => formatDataLabel(key, value)} fill={CHART_LABEL} fontSize={10} />
                  )}
                </Line>
              );
            })}
          </ComposedChart>
        );
      }
      case 'pie':
        if (!config.y_keys[0]) {
          return <ChartEmpty />;
        }
        return (
          <PieChart margin={isCompact ? { top: 28, right: 8, left: 8, bottom: 12 } : { top: 36, right: 24, left: 24, bottom: 24 }}>
            <Tooltip content={renderTooltip} />
            {showLegend && <Legend verticalAlign="top" align={isCompact ? 'left' : 'center'} height={isCompact ? 24 : 28} iconSize={8} formatter={legendFormatter} wrapperStyle={{ fontSize: isCompact ? '10px' : '11px', lineHeight: isCompact ? '14px' : '16px' }} />}
            <Pie
              data={data}
              dataKey={config.y_keys[0]}
              nameKey={config.x_key}
              cx="50%"
              cy={isCompact ? '54%' : '52%'}
              outerRadius={isCompact ? 76 : 96}
              innerRadius={isCompact ? 44 : 58}
              paddingAngle={2}
              labelLine={false}
              label={showPieLabels ? ({ name, percent }) => `${formatXAxis(name)} ${(percent * 100).toFixed(0)}%` : false}
              isAnimationActive
              animationBegin={0}
              animationDuration={500}
              onClick={handlePieClick}
              style={{ cursor: drillCursor }}
            >
              {data.map((_, index) => (
                <Cell key={`cell-${index}`} fill={chartColors[index % chartColors.length]} stroke="rgba(255,255,255,0.5)" />
              ))}
            </Pie>
          </PieChart>
        );
      default:
        return <ChartEmpty />;
    }
  };

  return (
    <div
      className="group flex flex-col w-full relative min-w-0 transition-opacity duration-300"
      style={{ opacity: visible ? 1 : 0 }}
    >
      <button
        type="button"
        onClick={handleCopyChart}
        disabled={copying}
        className="absolute top-8 right-2 z-20 inline-flex items-center gap-1.5 rounded-lg border border-line-soft bg-paper px-2 py-1 text-[10px] font-medium text-ink-soft opacity-0 shadow-sm transition-opacity hover:text-ink focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100 disabled:cursor-wait disabled:opacity-60 print:hidden"
        aria-label="Sao chép biểu đồ"
        title="Sao chép biểu đồ"
      >
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <rect x="8" y="8" width="11" height="11" rx="2" stroke="currentColor" strokeWidth="1.7" />
          <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
        </svg>
        <span>{copying ? 'Đang tạo...' : 'Copy PNG'}</span>
      </button>
      {copyFeedback && (
        <span className="absolute top-8 right-2 z-10 translate-y-8 text-[10px] text-ink-faint print:hidden" role="status">
          {copyFeedback}
        </span>
      )}
      {/* C2: drill indicator — subtle badge when chart is drillable */}
      {config.drillable && onDrillClick && (
        <div className="absolute top-1 right-2 z-10 flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium select-none pointer-events-none"
          style={{ background: 'var(--color-paper-soft)', color: 'var(--color-ink-soft)', border: '1px solid var(--color-line-soft)' }}
          title="Click vào cột/điểm để phân tích chi tiết"
        >
          <svg width="9" height="9" viewBox="0 0 9 9" fill="none" aria-hidden="true">
            <circle cx="4.5" cy="4.5" r="3.5" stroke="currentColor" strokeWidth="1.2" />
            <path d="M4.5 3V4.5L5.5 5.5" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
          </svg>
          drill
        </div>
      )}
      {/* C2 brush: hint badge + confirm-to-drill on a selected range */}
      {brushEnabled && !brushWindow && (
        <div className="absolute top-1 right-2 z-10 flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium select-none pointer-events-none"
          style={{ background: 'var(--color-paper-soft)', color: 'var(--color-ink-soft)', border: '1px solid var(--color-line-soft)' }}
          title="Kéo chọn khoảng thời gian bên dưới để phân tích chi tiết"
        >
          kéo để chọn khoảng
        </div>
      )}
      {brushEnabled && brushWindow && (
        <button
          type="button"
          onClick={confirmBrushDrill}
          className="absolute top-1 right-2 z-10 px-2 py-0.5 rounded text-[10px] font-semibold select-none transition-colors"
          style={{ background: 'var(--color-viz-1)', color: 'var(--color-paper)', border: '1px solid var(--color-viz-1)' }}
        >
          Phân tích {brushWindow.from} → {brushWindow.to}
        </button>
      )}
      <div ref={chartContainerRef} className="w-full min-w-0" style={{ height: chartHeight }}>
        <ResponsiveContainer width="100%" height="100%">
          {renderChart()}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
