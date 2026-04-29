import { ChartConfig } from '../types';
import { 
  ResponsiveContainer, BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ComposedChart, AreaChart, Area, LabelList
} from 'recharts';

export function ChartView({
  config,
  data,
  columnLabels,
}: {
  config: ChartConfig;
  data: any[];
  columnLabels?: Record<string, string>;
}) {
  const type = config.type;
  const showValueLabels = data.length <= 14 && config.y_keys.length <= 2;
  const showPieLabels = data.length <= 8;

  if (!data || data.length === 0 || !config.x_key || !config.y_keys.length) {
    return <div className="h-full flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
  }

  const formatYAxis = (val: number) => {
    if (val >= 1000000) return `${(val / 1000000).toFixed(1)}M`;
    if (val >= 1000) return `${(val / 1000).toFixed(1)}k`;
    return val.toString();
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
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={formatYAxis} />
            <Tooltip cursor={{fill: '#F8FAFC'}} contentStyle={tooltipStyle} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Bar key={key} dataKey={key} fill={config.colors[i % config.colors.length]} radius={[6, 6, 0, 0]} maxBarSize={56}>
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
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={formatYAxis} />
            <Tooltip contentStyle={tooltipStyle} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Line key={key} type="monotone" dataKey={key} stroke={config.colors[i % config.colors.length]} strokeWidth={2.5} dot={{r: 3, strokeWidth: 1.5, fill: '#fff'}} activeDot={{r: 5}}>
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
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={formatYAxis} />
            <Tooltip contentStyle={tooltipStyle} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => (
              <Area key={key} type="monotone" dataKey={key} stroke={config.colors[i % config.colors.length]} fill={config.colors[i % config.colors.length]} fillOpacity={0.16} strokeWidth={2.2}>
                {showValueLabels && (
                  <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                )}
              </Area>
            ))}
          </AreaChart>
        );
      case 'combo':
        return (
          <ComposedChart data={data} margin={{ top: 48, right: 20, left: 8, bottom: 72 }}>
            <CartesianGrid strokeDasharray="2 4" vertical={false} stroke="#E2E8F0" />
            <XAxis dataKey={config.x_key} axisLine={false} tickLine={false} tick={{fill: '#64748B', fontSize: 11}} tickFormatter={formatXAxis} angle={-35} textAnchor="end" height={56} />
            <YAxis axisLine={false} tickLine={false} tick={{fill: '#6B7280', fontSize: 12}} tickFormatter={formatYAxis} />
            <Tooltip contentStyle={tooltipStyle} />
            <Legend
              verticalAlign="top"
              align="right"
              height={30}
              iconSize={8}
              formatter={legendFormatter}
              wrapperStyle={{ fontSize: '11px', lineHeight: '16px' }}
            />
            {config.y_keys.map((key, i) => {
              if (i === 0) {
                return (
                  <Bar key={key} dataKey={key} fill={config.colors[0]} radius={[6, 6, 0, 0]} maxBarSize={56}>
                    {showValueLabels && (
                      <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                    )}
                  </Bar>
                );
              }

              return (
                <Line key={key} type="monotone" dataKey={key} stroke={config.colors[1] || '#ff7300'} strokeWidth={2.5} dot={{ r: 3, fill: '#fff', strokeWidth: 1.5 }}>
                  {showValueLabels && (
                    <LabelList dataKey={key} position="top" formatter={formatDataLabel} fill="#475569" fontSize={10} />
                  )}
                </Line>
              );
            })}
          </ComposedChart>
        );
      case 'pie':
        if (!config.y_keys[0]) {
          return <div className="h-full flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
        }
        return (
          <PieChart margin={{ top: 36, right: 24, left: 24, bottom: 24 }}>
            <Tooltip contentStyle={tooltipStyle} />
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
                <Cell key={`cell-${index}`} fill={config.colors[index % config.colors.length]} stroke="rgba(255,255,255,0.5)" />
              ))}
            </Pie>
          </PieChart>
        );
      default:
        return <div className="h-full flex items-center justify-center text-gray-400">Không đủ dữ liệu để vẽ biểu đồ</div>;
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
