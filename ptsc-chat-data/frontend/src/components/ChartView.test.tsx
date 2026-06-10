import { describe, expect, it, vi } from 'vitest';
import { render, within } from '@testing-library/react';
import { ChartView } from './ChartView';
import { ChartConfig } from '../types';

// Recharts uses ResizeObserver and SVG rendering — jsdom can't fully render SVG.
// We mock the heavy Recharts components so tests focus on our logic (states, props).
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>();
  const MockChart = ({ children }: { children?: React.ReactNode }) => <div data-testid="mock-chart">{children}</div>;
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
    BarChart: MockChart,
    LineChart: MockChart,
    AreaChart: MockChart,
    ComposedChart: MockChart,
    PieChart: MockChart,
    Bar: () => null,
    Line: () => null,
    Area: () => null,
    Pie: () => null,
    Cell: () => null,
    XAxis: () => null,
    YAxis: () => null,
    CartesianGrid: () => null,
    Tooltip: () => null,
    Legend: () => null,
    LabelList: () => null,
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
});
