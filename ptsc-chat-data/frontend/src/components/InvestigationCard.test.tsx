import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';

vi.mock('../api', () => ({
  runInvestigationAgent: vi.fn(),
  getArtifactExportUrl: (id: string) => `/api/artifacts/${id}/export`,
}));

import { runInvestigationAgent } from '../api';
import { InvestigationCard } from './InvestigationCard';

const mockRun = runInvestigationAgent as unknown as ReturnType<typeof vi.fn>;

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
    mockRun.mockResolvedValue({
      artifact_id: 'a1', title: 'Rev', summary: '', narrative: 'Revenue decreased 15%',
      variance: {}, top_contributors: [{ dim: 'region', value: 'North' }], rag_evidence: [],
    });
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalledWith({ metric: 'revenue', period: 'Q1 2024' });
      expect(screen.getByText('Revenue decreased 15%')).toBeInTheDocument();
    });
  });

  it('shows toast on successful result', async () => {
    mockRun.mockResolvedValue({
      artifact_id: 'a1', title: 'T', summary: '', narrative: 'ok',
      variance: {}, top_contributors: [], rag_evidence: [],
    });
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
    mockRun.mockResolvedValue({
      artifact_id: 'a1', title: 'T', summary: '', narrative: 'done',
      variance: {}, top_contributors: [], rag_evidence: [],
    });
    render(<InvestigationCard defaultMetric="revenue" defaultPeriod="Q1 2024" />);
    await waitFor(() => {
      expect(screen.getByText('done')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Xuất PDF').length).toBeGreaterThanOrEqual(1);
  });
});
