import { describe, expect, it, vi } from 'vitest';
import { render, within } from '@testing-library/react';
import { barFill, ChartView, brushWindowToRange, resolveOrientation, wrapCategoryLabel } from './ChartView';
import { ChartConfig } from '../types';

// Recharts uses ResizeObserver and SVG rendering — jsdom can't fully render SVG.
// We mock the heavy Recharts components so tests focus on our logic (states, props).
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>();
  const MockChart = ({ children }: { children?: React.ReactNode }) => <div data-testid="mock-chart">{children}</div>;
  const MockSeries = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  const mockLabelValueFor = (key: string) => {
    if (key === 'oee') return 0.87;
    if (key === 'revenue') return 1_250_000_000;
    return 100;
  };
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
    BarChart: MockChart,
    LineChart: MockChart,
    AreaChart: MockChart,
    ComposedChart: MockChart,
    PieChart: MockChart,
    Bar: MockSeries,
    Line: MockSeries,
    Area: MockSeries,
    Pie: MockSeries,
    Cell: () => null,
    XAxis: () => null,
    YAxis: () => null,
    CartesianGrid: () => null,
    Tooltip: () => null,
    Legend: () => null,
    ReferenceLine: ({ label }: { label?: { value?: string } }) => (
      <div data-testid="reference-line">{label?.value || ''}</div>
    ),
    LabelList: ({ dataKey, formatter }: { dataKey?: string; formatter?: (value: unknown) => string }) => (
      <div data-testid={`label-list-${String(dataKey || 'unknown')}`}>
        {formatter ? formatter(mockLabelValueFor(String(dataKey || ''))) : ''}
      </div>
    ),
    Brush: () => null,
  };
});

const minimalConfig = (type: ChartConfig['type']): ChartConfig => ({
  type,
  x_key: 'month',
  y_keys: ['revenue'],
  title: 'Test chart',
  description: '',
  colors: [],
});

const sampleData = [
  { month: 'T1', revenue: 100 },
  { month: 'T2', revenue: 200 },
];

describe('ChartView', () => {
  it('uses a horizontal bar layout for long category labels', () => {
    expect(resolveOrientation(
      { type: 'bar', x_key: 'department' },
      [{ department: 'Ban Quản trị Nguồn nhân lực' }],
    )).toBe('horizontal');
  });

  it('keeps short categorical bars vertical', () => {
    expect(resolveOrientation(
      { type: 'bar', x_key: 'department' },
      [{ department: 'Ban A' }, { department: 'Ban B' }, { department: 'Ban C' }, { department: 'Ban D' }],
    )).toBe('vertical');
  });

  it('respects a backend orientation override', () => {
    expect(resolveOrientation(
      { type: 'bar', x_key: 'department', orientation: 'vertical' },
      [{ department: 'Ban Quản trị Nguồn nhân lực' }],
    )).toBe('vertical');
  });

  it('keeps line and area charts vertical even with long labels', () => {
    expect(resolveOrientation(
      { type: 'line', x_key: 'period' },
      [{ period: 'Ban Quản trị Nguồn nhân lực' }],
    )).toBe('vertical');
    expect(resolveOrientation(
      { type: 'area', x_key: 'period' },
      [{ period: 'Ban Quản trị Nguồn nhân lực' }],
    )).toBe('vertical');
  });

  it('wraps a long department name instead of truncating its identity away', () => {
    // "Ban Quản trị N..." was the bug the customer reported: every department
    // name is longer than the old 14-character cut.
    expect(wrapCategoryLabel('Ban Nghiên cứu Phát triển và Chuyển đổi số', 24)).toEqual([
      'Ban Nghiên cứu Phát',
      'triển và Chuyển đổi số',
    ]);
    expect(wrapCategoryLabel('Ban Thương mại', 24)).toEqual(['Ban Thương mại']);
    expect(wrapCategoryLabel('', 24)).toEqual([]);
  });

  it('ellipsises only what cannot fit in two lines', () => {
    const lines = wrapCategoryLabel('Một hai ba bốn năm sáu bảy tám chín mười mười một', 12);
    expect(lines).toHaveLength(2);
    expect(lines[1].endsWith('…')).toBe(true);
  });

  it('uses one accent for highlighted categories and neutral for the rest', () => {
    const palette = ['#0c1e33', '#0b8da8', '#0f8a5b'];
    expect(barFill({ nhom: 'Ban A', n: 10 }, 0, { highlight: ['Ban A'], chartColors: palette })).toBe('var(--color-viz-1)');
    expect(barFill({ nhom: 'Ban B', n: 8 }, 1, { highlight: ['Ban A'], chartColors: palette })).toBe('var(--color-viz-neutral)');
  });

  it('paints one series in one colour when nothing is singled out', () => {
    // Giving each bar its own colour implies the colour carries meaning. On a
    // single-series ranking it carries none, so the chart stays monochrome until
    // a story names the bars worth looking at.
    const palette = ['var(--color-viz-1)', 'var(--color-viz-2)', 'var(--color-viz-3)'];
    expect(barFill({ nhom: 'Ban A', n: 10 }, 0, { chartColors: palette })).toBe('var(--color-viz-1)');
    expect(barFill({ nhom: 'Ban B', n: 8 }, 1, { chartColors: palette })).toBe('var(--color-viz-1)');
    expect(barFill({ nhom: 'Ban A', n: 10 }, 99, { chartColors: palette })).toBe('var(--color-viz-1)');
  });

  it('keeps a grouped remainder neutral and preserves multi-series palette cycling', () => {
    const palette = ['#one', '#two', '#three'];
    expect(barFill({ nhom: '19 ban chủ trì còn lại', n: 50 }, 0, { highlight: ['19 ban chủ trì còn lại'], chartColors: palette })).toBe('var(--color-viz-neutral)');
    expect(barFill({ nhom: 'Ban A', n: 10, target: 12 }, 1, { chartColors: palette })).toBe('#two');
  });

  it('renders a reference line only when the chart config supplies one', () => {
    const withReference = render(
      <ChartView
        config={{ ...minimalConfig('bar'), reference: { value: 15, label: 'Trung bình 15' } }}
        data={[{ month: 'T1', revenue: 10 }, { month: 'T2', revenue: 20 }]}
      />,
    );
    expect(within(withReference.container).getByTestId('reference-line')).toHaveTextContent('Trung bình 15');

    const withoutReference = render(<ChartView config={minimalConfig('bar')} data={sampleData} />);
    expect(within(withoutReference.container).queryByTestId('reference-line')).not.toBeInTheDocument();
  });

  // ── Chart types render without crashing ─────────────────────────────────────

  it('renders bar chart', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={sampleData} />);
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  it('renders line chart', () => {
    const { container } = render(<ChartView config={minimalConfig('line')} data={sampleData} />);
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  it('renders area chart', () => {
    const { container } = render(<ChartView config={minimalConfig('area')} data={sampleData} />);
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  it('renders combo chart', () => {
    const { container } = render(<ChartView config={minimalConfig('combo')} data={sampleData} />);
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  it('renders pie chart', () => {
    const { container } = render(<ChartView config={minimalConfig('pie')} data={sampleData} />);
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  // ── Empty state ──────────────────────────────────────────────────────────────

  it('shows empty state when data is empty array', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={[]} />);
    expect(within(container).getByText('Không đủ dữ liệu để vẽ biểu đồ')).toBeInTheDocument();
  });

  it('shows empty state when x_key is missing', () => {
    const cfg: ChartConfig = { ...minimalConfig('bar'), x_key: '' };
    const { container } = render(<ChartView config={cfg} data={sampleData} />);
    expect(within(container).getByText('Không đủ dữ liệu để vẽ biểu đồ')).toBeInTheDocument();
  });

  it('shows empty state when y_keys is empty', () => {
    const cfg: ChartConfig = { ...minimalConfig('bar'), y_keys: [] };
    const { container } = render(<ChartView config={cfg} data={sampleData} />);
    expect(within(container).getByText('Không đủ dữ liệu để vẽ biểu đồ')).toBeInTheDocument();
  });

  // ── Loading state ────────────────────────────────────────────────────────────

  it('shows loading spinner when isLoading=true', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={sampleData} isLoading={true} />);
    expect(within(container).getByText('Đang tải biểu đồ...')).toBeInTheDocument();
  });

  it('shows loading state even when data is present — no chart rendered', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={sampleData} isLoading={true} />);
    expect(within(container).getByText('Đang tải biểu đồ...')).toBeInTheDocument();
    expect(within(container).queryByTestId('mock-chart')).not.toBeInTheDocument();
  });

  // ── Error state ──────────────────────────────────────────────────────────────

  it('shows error state when error prop is set', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={sampleData} error="Lỗi truy vấn" />);
    expect(within(container).getByText('Không thể hiển thị biểu đồ')).toBeInTheDocument();
    expect(within(container).getByText('Lỗi truy vấn')).toBeInTheDocument();
  });

  it('error state takes priority over data — no chart rendered', () => {
    const { container } = render(<ChartView config={minimalConfig('bar')} data={sampleData} error="test error" />);
    expect(within(container).queryByTestId('mock-chart')).not.toBeInTheDocument();
  });

  // ── Optional props default gracefully ───────────────────────────────────────

  it('isLoading defaults to false — chart renders normally', () => {
    const { container } = render(<ChartView config={minimalConfig('line')} data={sampleData} />);
    expect(within(container).queryByText('Đang tải biểu đồ...')).not.toBeInTheDocument();
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  it('error defaults to null — chart renders normally', () => {
    const { container } = render(<ChartView config={minimalConfig('line')} data={sampleData} />);
    expect(within(container).queryByText('Không thể hiển thị biểu đồ')).not.toBeInTheDocument();
    expect(within(container).getByTestId('mock-chart')).toBeInTheDocument();
  });

  // ── C2 brush: range → date mapping (pure) ───────────────────────────────────

  const brushData = [
    { month: '2024-01', revenue: 1 },
    { month: '2024-02', revenue: 2 },
    { month: '2024-03', revenue: 3 },
    { month: '2024-04', revenue: 4 },
  ];

  it('brushWindowToRange maps a sub-range to its first/last x-values', () => {
    expect(brushWindowToRange(brushData, 'month', 1, 2)).toEqual({ from: '2024-02', to: '2024-03' });
  });

  it('brushWindowToRange returns null for the full extent (no-op)', () => {
    expect(brushWindowToRange(brushData, 'month', 0, 3)).toBeNull();
  });

  it('brushWindowToRange normalizes reversed indices and is null on empty/invalid', () => {
    expect(brushWindowToRange(brushData, 'month', 2, 1)).toEqual({ from: '2024-02', to: '2024-03' });
    expect(brushWindowToRange([], 'month', 0, 1)).toBeNull();
    expect(brushWindowToRange(brushData, 'month', undefined, undefined)).toBeNull();
  });

  it('shows the brush hint only when brushable + onBrushDrill provided', () => {
    const cfg: ChartConfig = { ...minimalConfig('line'), brushable: true };
    const { container } = render(<ChartView config={cfg} data={brushData} onBrushDrill={() => {}} />);
    expect(within(container).getByText('kéo để chọn khoảng')).toBeInTheDocument();
  });

  it('no brush hint when not brushable', () => {
    const { container } = render(<ChartView config={minimalConfig('line')} data={brushData} onBrushDrill={() => {}} />);
    expect(within(container).queryByText('kéo để chọn khoảng')).not.toBeInTheDocument();
  });

  it('formats ratio data labels with the field unit metadata', () => {
    const { container } = render(
      <ChartView
        config={{ ...minimalConfig('line'), x_key: 'period', y_keys: ['oee'] }}
        data={[{ period: '2026-05-01', oee: 0.87 }]}
        unitMetadata={{ oee: { family: 'ratio', display_value: '87,00%', raw_display_value: '87%', unit: '%', scale: 0.01, precision: 2, raw_value: 0.87 } }}
      />
    );

    expect(within(container).getByTestId('label-list-oee')).toHaveTextContent('87');
    expect(within(container).getByTestId('label-list-oee')).toHaveTextContent('%');
  });

  it('formats currency data labels with the per-field scale', () => {
    const { container } = render(
      <ChartView
        config={minimalConfig('bar')}
        data={[{ month: 'T1', revenue: 1_250_000_000 }]}
        unitMetadata={{ revenue: { family: 'currency_vnd', display_value: '1,25 tỷ đồng', raw_display_value: '1,250,000,000', unit: 'tỷ đồng', scale: 1_000_000_000, precision: 2, raw_value: 1_250_000_000 } }}
      />
    );

    expect(within(container).getByTestId('label-list-revenue')).toHaveTextContent('1,25');
    expect(within(container).getByTestId('label-list-revenue')).toHaveTextContent('tỷ');
  });
});
