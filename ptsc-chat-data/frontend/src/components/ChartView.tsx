import { ChartConfig, MetricUnit } from '../types';
import { 
  ResponsiveContainer, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ComposedChart, AreaChart, Area, LabelList
} from 'recharts';

const DEFAULT_COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)'];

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
  const type = config.type;
  const showValueLabels = data.length <= 14 && config.y_keys.length <= 2;
  const showPieLabels = data.length <= 8;
  const chartColors = config.colors?.length ? config.colors : DEFAULT_COLORS;

  type MetricKind = 'ratio' | 'currency' | 'days' | 'count';

  if (!data || data.length === 0 || !config.x_key || !config.y_keys.length) {
    return <div className="h-full min-h-[280px] flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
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

  const tooltipFormatter = (value: unknown, name: string) => [formatMetricValue(name, value), labelForField(name)];

  const legendFormatter = (value: string) => {
    const text = String(labelForField(String(value ?? '')));
    return text.length > 20 ? `${text.slice(0, 20)}...` : text;
  };

  const tooltipStyle = {
    borderRadius: '10px',
    border: '1px solid #E2E8F0',
    boxShadow: '0 8px 20px -12px rgb(15 23 42 / 0.35)',
    backgroundColor: '#FFFFFF',
  };

  const renderChart = () => {
    switch (type) {
      case 'bar':
        return (
          <BarChart data={data} margin={{ top: 48, right: 20, left: 8, bottom: 72 }}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke="#E2E8F0" />
            <XAxis dataKey={config.x_key} axisLine={false} tickLine={false} tick={{fill: '#64748B', fontSize: 11}} tickFormatter={formatXAxis} angle={-35} textAnchor="end" height={56} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip cursor={{fill: '#F8FAFC'}} contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Bar key={key} dataKey={key} fill={chartColors[i % chartColors.length]} radius={[6, 6, 0, 0]} maxBarSize={56}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                )}
              </Bar>
            ))}
          </BarChart>
        );
      case 'line':
        return (
          <LineChart data={data} margin={{ top: 48, right: 20, left: 8, bottom: 72 }}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke="#E2E8F0" />
            <XAxis dataKey={config.x_key} axisLine={false} tickLine={false} tick={{fill: '#64748B', fontSize: 11}} tickFormatter={formatXAxis} angle={-35} textAnchor="end" height={56} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Line key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} strokeWidth={2.5} dot={{r: 3, strokeWidth: 1.5, fill: '#fff'}} activeDot={{r: 5}}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                )}
              </Line>
            ))}
          </LineChart>
        );
      case 'area':
        return (
          <AreaChart data={data} margin={{ top: 48, right: 20, left: 8, bottom: 72 }}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke="#E2E8F0" />
            <XAxis dataKey={config.x_key} axisLine={false} tickLine={false} tick={{fill: '#64748B', fontSize: 11}} tickFormatter={formatXAxis} angle={-35} textAnchor="end" height={56} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={(val: number) => formatYAxisByField(config.y_keys[0] || '', val)} />
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Area key={key} type="monotone" dataKey={key} stroke={chartColors[i % chartColors.length]} fill={chartColors[i % chartColors.length]} fillOpacity={0.16} strokeWidth={2.2}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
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
          <ComposedChart data={data} margin={{ top: 48, right: 20, left: 8, bottom: 72 }}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke="#E2E8F0" />
            <XAxis dataKey={config.x_key} axisLine={false} tickLine={false} tick={{fill: '#64748B', fontSize: 11}} tickFormatter={formatXAxis} angle={-35} textAnchor="end" height={56} />
            <YAxis
              yAxisId="left"
              axisLine={false}
              tickLine={false}
              tick={{fill: '#6B7280', fontSize: 12}}
              tickFormatter={(val: number) => formatYAxisByField(primaryKey, val)}
            />
            {useDualAxis && (
              <YAxis
                yAxisId="right"
                orientation="right"
                axisLine={false}
                tickLine={false}
                tick={{fill: '#6B7280', fontSize: 12}}
                tickFormatter={(val: number) => {
                  const secondaryKey = config.y_keys.find((key, idx) => idx > 0 && metricKind(key) !== primaryKind) || config.y_keys[1];
                  return formatYAxisByField(secondaryKey || '', val);
                }}
              />
            )}
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => {
              const keyKind = metricKind(key);
              const yAxisId = useDualAxis && keyKind !== primaryKind ? 'right' : 'left';
              if (i === 0) {
                return (
                  <Bar key={key} yAxisId="left" dataKey={key} fill={chartColors[0]} radius={[6, 6, 0, 0]} maxBarSize={56}>
                    {showValueLabels && (
                      <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                    )}
                  </Bar>
                );
              }

              return (
                <Line key={key} yAxisId={yAxisId} type="monotone" dataKey={key} stroke={chartColors[1] || '#ff7300'} strokeWidth={2.5} dot={{ r: 3, fill: '#fff', strokeWidth: 1.5 }}>
                  {showValueLabels && (
                    <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                  )}
                </Line>
              );
            })}
          </ComposedChart>
        );
      }
      case 'pie':
        if (!config.y_keys[0]) {
          return <div className="h-full min-h-[280px] flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
        }
        return (
          <PieChart margin={{ top: 36, right: 24, left: 24, bottom: 24 }}>
            <Tooltip contentStyle={tooltipStyle} formatter={tooltipFormatter} />
            <Legend verticalAlign="top" align="center" height={28} iconSize={8} formatter={legendFormatter} wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }} />
            <Pie
              data={data}
              dataKey={config.y_keys[0]}
              nameKey={config.x_key}
              cx="50%"
              cy="56%"
              outerRadius={110}
              innerRadius={64}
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
        return <div className="h-full min-h-[280px] flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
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
