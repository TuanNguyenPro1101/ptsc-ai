import { describe, expect, it, vi } from 'vitest';
import { render, within, fireEvent } from '@testing-library/react';
import { DrillResultModal } from './DrillResultModal';
import type { ChartDrillResponse } from '../types';

// ChartView pulls in recharts (heavy SVG) — mock it; this test is about the modal.
vi.mock('./ChartView', () => ({ ChartView: () => <div data-testid="mock-chartview" /> }));

const baseResponse = {
  query_id: 'drill_1',
  drill_question: 'Phân tích chi tiết doanh thu theo tháng',
  sql: 'SELECT month, revenue FROM fact',
  columns: ['month', 'revenue'],
  column_labels: { month: 'Tháng', revenue: 'Doanh thu' },
  rows: [{ month: '2024-01', revenue: 100 }],
  charts: [],
  insight: null,
  latency_ms: 12,
  lineage: { parent_query_id: 'p1', drill_dimension: 'business_unit', drill_value: 'Offshore' },
  abstained: false,
  abstain_message: null,
  self_verify_passed: true,
  ast_enforced: true,
  cached: false,
} as unknown as ChartDrillResponse;

describe('DrillResultModal', () => {
  it('renders nothing when not loading and no response', () => {
    const { container } = render(<DrillResultModal response={null} onClose={() => {}} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders the drill question, lineage and trust badges', () => {
    const { container } = render(<DrillResultModal response={baseResponse} onClose={() => {}} />);
    expect(within(container).getByText('Phân tích chi tiết doanh thu theo tháng')).toBeInTheDocument();
    expect(within(container).getByText(/Chi tiết theo đơn vị kinh doanh: Offshore/)).toBeInTheDocument();
    expect(container.textContent).not.toContain('business_unit = Offshore');
    expect(within(container).getByText('AST enforced')).toBeInTheDocument();
    expect(within(container).getByText(/SQL truy vấn/)).toBeInTheDocument();
  });

  it('shows the abstain message instead of a chart when abstained', () => {
    const r = { ...baseResponse, abstained: true, abstain_message: 'Không đủ dữ liệu chi tiết' } as ChartDrillResponse;
    const { container } = render(<DrillResultModal response={r} onClose={() => {}} />);
    expect(within(container).getByText('Không đủ dữ liệu chi tiết')).toBeInTheDocument();
  });

  it('shows a loading state', () => {
    const { container } = render(<DrillResultModal response={null} loading onClose={() => {}} />);
    expect(within(container).getByText(/Đang truy vấn/)).toBeInTheDocument();
  });

  it('closes on Escape and on backdrop click', () => {
    const onClose = vi.fn();
    const { container } = render(<DrillResultModal response={baseResponse} onClose={onClose} />);
    fireEvent.keyDown(window, { key: 'Escape' });
    fireEvent.click(container.firstChild as Element); // backdrop
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('falls back to a table when drill chart unit metadata is missing', () => {
    const response = {
      ...baseResponse,
      charts: [{ type: 'bar', x_key: 'month', y_keys: ['revenue'], title: 'chart', description: '', colors: ['#1E3A5F'] }],
      unit_metadata: {},
    } as ChartDrillResponse;

    const { container } = render(<DrillResultModal response={response} onClose={() => {}} />);
    expect(within(container).getByText('Không đủ thông tin định dạng — hiển thị bảng.')).toBeInTheDocument();
    expect(within(container).queryByTestId('mock-chartview')).not.toBeInTheDocument();
    expect(within(container).getByText('Tổng cộng 1 dòng')).toBeInTheDocument();
  });
});
