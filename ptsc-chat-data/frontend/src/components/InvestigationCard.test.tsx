import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';

vi.mock('../api', () => ({
  runInvestigationAgent: vi.fn(),
  exportArtifactAsHtml: vi.fn().mockResolvedValue(undefined),
}));

// Agent run returns the artifact to_dict() shape (id + nested content + evidence).
const inv = (narrative: string, extra: Record<string, unknown> = {}) => ({
  id: 'a1', type: 'investigation', title: 'Rev', status: 'saved', summary: narrative,
  content: { narrative, contributors: [], findings: [], recommendations: [], ...extra },
  evidence: [], lineage: {},
});

import { runInvestigationAgent, exportArtifactAsHtml } from '../api';
import { InvestigationCard } from './InvestigationCard';

const mockRun = runInvestigationAgent as unknown as ReturnType<typeof vi.fn>;
const mockExport = exportArtifactAsHtml as unknown as ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
});

describe('InvestigationCard', () => {
  it('renders form when no defaults provided', () => {
    render(<InvestigationCard />);
    expect(screen.getByPlaceholderText('vd: revenue')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('vd: Q1 2024')).toBeInTheDocument();
  });

  it('auto-runs when metric and period are pre-filled', async () => {
    mockRun.mockResolvedValue(inv('Revenue decreased 15%', {
      contributors: [{
        dimension: 'machine_name', value: 'CNC 1', current: 1200, previous: 1500, change: -300,
      }],
      recommendations: ['Kiểm tra lại batch tháng hiện tại'],
    }));
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalledWith({ metric: 'revenue', period: 'Q1 2024' });
      expect(screen.getByText('Revenue decreased 15%')).toBeInTheDocument();
    });
    expect(screen.getByText('Máy · CNC 1')).toBeInTheDocument();
    expect(screen.getByText('Hiện tại: 1.200 đ')).toBeInTheDocument();
    expect(screen.getByText('Kỳ trước: 1.500 đ')).toBeInTheDocument();
    expect(screen.getByText('-300 đ')).toBeInTheDocument();
    expect(screen.getByText('Kiểm tra lại batch tháng hiện tại')).toBeInTheDocument();
  });

  it('shows toast on successful result', async () => {
    mockRun.mockResolvedValue(inv('ok'));
    render(<InvestigationCard defaultMetric="cost" defaultPeriod="Q2 2024" />);
    await waitFor(() => {
      expect(screen.getByText('Đã lưu vào Báo cáo')).toBeInTheDocument();
    });
  });

  it('shows friendly 404 error', async () => {
    mockRun.mockRejectedValue(new Error('API 404'));
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2020" />);
    await waitFor(() => {
      expect(screen.getByText('Chưa đủ dữ liệu để điều tra kỳ này.')).toBeInTheDocument();
    });
  });

  it('surfaces an honest unsupported-metric message from the backend 404 detail', async () => {
    mockRun.mockRejectedValue(new Error("404: Investigation chưa hỗ trợ chỉ số 'oee'."));
    render(<InvestigationCard defaultMetric="oee" defaultPeriod="05/2026" />);
    await waitFor(() => {
      expect(screen.getByText("Investigation chưa hỗ trợ chỉ số 'oee'.")).toBeInTheDocument();
    });
  });

  it('shows the honest manual gate instead of auto-running when the card lacks a valid comparison window', () => {
    render(
      <InvestigationCard
        defaultMetric="sales_revenue"
        defaultPeriod="2026-05"
        autoRunBlockedMessage="Cần ≥2 kỳ dữ liệu để phân tích biến động"
      />,
    );
    expect(mockRun).not.toHaveBeenCalled();
    expect(screen.getByText('Cần ≥2 kỳ dữ liệu để phân tích biến động')).toBeInTheDocument();
    expect(screen.getByDisplayValue('sales_revenue')).toBeInTheDocument();
    expect(screen.getByDisplayValue('2026-05')).toBeInTheDocument();
  });

  it('has export PDF button on result', async () => {
    mockRun.mockResolvedValue(inv('done'));
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => {
      expect(screen.getByText('done')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Xuất PDF').length).toBeGreaterThanOrEqual(1);
  });

  it('exports via the backend artifact endpoint (same path as Reports tab)', async () => {
    mockRun.mockResolvedValue(inv('done'));
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => expect(screen.getByText('Xuất PDF')).toBeInTheDocument());
    fireEvent.click(screen.getByText('Xuất PDF'));
    // Must funnel through exportArtifactAsHtml(artifact.id) — no client-side fallback HTML.
    expect(mockExport).toHaveBeenCalledWith('a1');
  });
});
