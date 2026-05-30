import { useEffect, useState } from 'react';
import { ChartConfig, MetricUnit } from '../types';
import { 
  ResponsiveContainer, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ComposedChart, AreaChart, Area, LabelList
} from 'recharts';

const DEFAULT_COLORS = ['var(--color-viz-1)', 'var(--color-viz-2)', 'var(--color-viz-3)', 'var(--color-viz-4)', 'var(--color-viz-5)', 'var(--color-viz-6)'];
const CHART_GRID = 'var(--color-line-soft)';
const CHART_TICK = 'var(--color-ink-soft)';
const CHART_LABEL = 'var(--color-ink-mid)';
const CHART_HOVER = 'var(--color-paper-soft)';

export function ChartView({
  config,
  data,
  columnLabels,
  unitMetadata,
}: {
  config: ChartConfig;
  data: any[];
  columnLabels?: Record<string, string>;
  unitMetadata?: Record<string, MetricUnit>;
}) {
  const [isCompact, setIsCompact] = useState(false);
  const type = config.type;
  const showValueLabels = !isCompact && data.length <= 14 && config.y_keys.length <= 2;
  const showPieLabels = !isCompact && data.length <= 8;
  const chartColors = config.colors?.length ? config.colors : DEFAULT_COLORS;

  useEffect(() => {
    const updateCompact = () => {
      setIsCompact(window.innerWidth < 640);
    };

    updateCompact();
    window.addEventListener('resize', updateCompact);
    return () => window.removeEventListener('resize', updateCompact);
  }, []);

  type MetricKind = 'ratio' | 'currency' | 'days' | 'count';

  if (!data || data.length === 0 || !config.x_key || !config.y_keys.length) {
    return <div className="h-full min-h-[280px] flex items-center justify-center text-ink-faint">Kh├┤ng ─æß╗º dß╗» liß╗çu ─æß╗â vß║╜ biß╗âu ─æß╗ô</div>;
  }

  const formatYAxis = (val: number) => {
    if (val >= 1000000) return `${(val / 1000000).toFixed(1)}M`;
    if (val >= 1000) return `${(val / 1000).toFixed(1)}k`;
    return val.toString();
  };

  const metricKind = (field: string): MetricKind => {
    const family = unitMetadata?.[field]?.family;
    if (family === 'ratio' || family === 'percentage') return 'ratio';
    if (family === 'currency_vnd') return 'currency';
    if (family === 'count') return 'count';
    const normalized = String(field || '').toLowerCase();
    if (/(margin|progress|rate|ratio|spi)/i.test(normalized)) return 'ratio';
    if (/(man_days|ng├áy c├┤ng|days)/i.test(normalized)) return 'days';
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
      const suffix = unit.unit === 'tß╗╖ ─æß╗ông' ? ' tß╗╖' : unit.unit === 'triß╗çu ─æß╗ông' ? ' tr' : unit.unit === 'ngh├¼n ─æß╗ông' ? 'k' : '─æ';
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

  const formatDataLabel = (value: unknown) => {
    if (typeof value !== 'number') return '';
    return formatYAxis(value);
  };

  const labelForField = (field: string) => columnLabels?.[field] || field;

  const formatMetricValue = (name: string, value: unknown): string => {
    if (typeof value !== 'number') return String(value ?? '-');
    const unit = unitMetadata?.[name];
    if (unit?.family === 'currency_vnd') {
      const scale = unit.scale || 1;
      return `${(value / scale).toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })} ${unit.unit || '─æß╗ông'}`;
    }
    if (unit?.family === 'ratio' || unit?.family === 'percentage') {
      const percentValue = unit.family === 'percentage' || unit.already_scaled ? value : (Math.abs(value) <= 1.5 ? value * 100 : value);
      return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: unit.precision ?? 2 })}%`;
    }
    const normalized = name.toLowerCase();
    if (/(margin|progress|rate|ratio|spi)/i.test(normalized)) {
      return `${(value * 100).toLocaleString('vi-VN', { maximumFractionDigits: 2 })}%`;
    }
    if (/(man_days|ng├áy c├┤ng|days)/i.test(normalized)) {
      return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} ng├áy`;
    }
    if (/(revenue|cost|profit|value|billing|gap|billed)/i.test(normalized)) {
      return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 2 })} ─æ`;
    }
    return value.toLocaleString('vi-VN', { maximumFractionDigits: 3 });
  };

  const tooltipFormatter = (value: unknown, name: string) => [formatMetricValue(name, value), labelForField(name)];

  const legendFormatter = (value: string) => {
    const text = String(labelForField(String(value ?? '')));
    return text.length > 20 ? `${text.slice(0, 20)}...` : text;
  };

  const tooltipStyle = {
    borderRadius: '10px',
    border: '1px solid var(--color-line-soft)',
    boxShadow: 'var(--shadow-card)',
    backgroundColor: 'var(--color-paper)',
  };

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
  };

  const legendProps = {
    verticalAlign: 'top' as const,
    align: isCompact ? 'left' as const : 'right' as const,
    height: isCompact ? 24 : 30,
    iconSize: 8,
    formatter: legendFormatter,
    wrapperStyle: { fontSize: isCompact ? '10px' : '11px', lineHeight: isCompact ? '14px' : '16px' },
  };

  const renderChart = () => {
    switch (type) {
      case 'bar':
        return (
          <BarChart data={data} margin={chartMargin}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke={CHART_GRID} />
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: CHART_TICK, fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip cursor={{fill: CHART_HOVER}} contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend {...legendProps} />
            {config.y_keys.map((key, i) => (
              <Bar key={key} dataKey={key} fill={chartColors[i % chartColors.length]} radius={[6, 6, 0, 0]} maxBarSize={56}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill={CHART_LABEL} fontSize={10} />
                )}
              </Bar>
            ))}
          </BarChart>
        );
      case 'line':
        return (
          <LineChart data={data} margin={chartMargin}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke={CHART_GRID} />
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: CHART_TICK, fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend {...legendProps} />
            {config.y_keys.map((key, i) => (
              <Line key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} strokeWidth={2.5} dot={{r: 3, strokeWidth: 1.5, fill: 'var(--color-paper)'}} activeDot={{r: 5}}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill={CHART_LABEL} fontSize={10} />
                )}
              </Line>
            ))}
          </LineChart>
        );
      case 'area':
        return (
          <AreaChart data={data} margin={chartMargin}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke={CHART_GRID} />
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: CHART_TICK, fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend {...legendProps} />
            {config.y_keys.map((key, i) => (
              <Area key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} fill={chartColors[i % chartColors.length]} fillOpacity={0.16} strokeWidth={2.2}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill={CHART_LABEL} fontSize={10} />
                )}
              </Area>
            ))}
          </AreaChart>
        );
      case 'combo': {
        const primaryKey = config.y_keys[0] || '';
        const primaryKind = metricKind(primaryKey);
        const useDualAxis = config.y_keys.some((key, idx) => idx > 0 && metricKind(key) !== primaryKind);

        return (
          <ComposedChart data={data} margin={chartMargin}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke={CHART_GRID} />
            <XAxis dataKey={config.x_key} {...xAxisProps} />
            <YAxis
              yAxisId="left"
              axisLine={false}
              tickLine={false}
              tick={{fill: CHART_TICK, fontSize: 12}}
              tickFormatter={(val: number) => formatYAxisByField(primaryKey, val)}
            />
            {useDualAxis && (
              <YAxis
                yAxisId="right"
                orientation="right"
                axisLine={false}
                tickLine={false}
                tick={{fill: CHART_TICK, fontSize: 12}}
                tickFormatter={(val: number) => {
                  const secondaryKey = config.y_keys.find((key, idx) => idx > 0 && metricKind(key) !== primaryKind) || config.y_keys[1];
                  return formatYAxisByField(secondaryKey || '', val);
                }}
              />
            )}
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend {...legendProps} />
            {config.y_keys.map((key, i) => {
              const keyKind = metricKind(key);
              const yAxisId = useDualAxis && keyKind !== primaryKind ? 'right' : 'left';
              if (i === 0) {
                return (
                  <Bar key={key} yAxisId="left" dataKey={key} fill={chartColors[0]} radius={[6, 6, 0, 0]} maxBarSize={56}>
                    {showValueLabels && (
                      <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill={CHART_LABEL} fontSize={10} />
                    )}
                  </Bar>
                );
              }

              return (
                <Line key={key} yAxisId={yAxisId} type="monotone" dataKey={key} stroke={chartColors[1] || 'var(--color-orca-amber)'} strokeWidth={2.5} dot={{ r: 3, fill: 'var(--color-paper)', strokeWidth: 1.5 }}>
                  {showValueLabels && (
                    <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill={CHART_LABEL} fontSize={10} />
                  )}
                </Line>
              );
            })}
          </ComposedChart>
        );
      }
      case 'pie':
        if (!config.y_keys[0]) {
          return <div className="h-full min-h-[280px] flex items-center justify-center text-ink-faint">Kh├┤ng ─æß╗º dß╗» liß╗çu ─æß╗â vß║╜ biß╗âu ─æß╗ô</div>;
        }
        return (
          <PieChart margin={isCompact ? { top: 28, right: 8, left: 8, bottom: 12 } : { top: 36, right: 24, left: 24, bottom: 24 }}>
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend verticalAlign="top" align={isCompact ? 'left' : 'center'} height={isCompact ? 24 : 28} iconSize={8} formatter={legendFormatter} wrapperStyle={{ fontSize: isCompact ? '10px' : '11px', lineHeight: isCompact ? '14px' : '16px' }} />
            <Pie
              data={data}
              dataKey={config.y_keys[0]}
              nameKey={config.x_key}
              cx="50%"
              cy={isCompact ? '58%' : '56%'}
              outerRadius={isCompact ? 84 : 110}
              innerRadius={isCompact ? 48 : 64}
              paddingAngle={2}
              labelLine={false}
              label={showPieLabels ? ({ name, percent }) => `${formatXAxis(name)} ${(percent * 100).toFixed(0)}%` : false}
            >
              {data.map((_, index) => (
                <Cell key={`cell-${index}`} fill={chartColors[index % chartColors.length]} stroke="rgba(255,255,255,0.5)" />
              ))}
            </Pie>
          </PieChart>
        );
      default:
        return <div className="h-full min-h-[280px] flex items-center justify-center text-ink-faint">Kh├┤ng ─æß╗º dß╗» liß╗çu ─æß╗â vß║╜ biß╗âu ─æß╗ô</div>;
    }
  };

  return (
    <div className="flex flex-col h-full w-full relative min-w-0">
      <div className="flex-1 w-full h-full min-w-0 min-h-[280px]">
        <ResponsiveContainer width="100%" height="100%">
          {renderChart()}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
