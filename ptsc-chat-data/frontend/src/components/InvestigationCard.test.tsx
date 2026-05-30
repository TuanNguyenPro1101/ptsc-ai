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
      contributors: [{ dim: 'region', value: 'North' }],
    }));
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalledWith({ metric: 'revenue', period: 'Q1 2024' });
      expect(screen.getByText('Revenue decreased 15%')).toBeInTheDocument();
    });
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
