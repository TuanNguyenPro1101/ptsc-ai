import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';

vi.mock('../api', () => ({
  runDataQualityAgent: vi.fn(),
  exportArtifactAsHtml: vi.fn().mockResolvedValue(undefined),
}));

import { runDataQualityAgent, exportArtifactAsHtml } from '../api';
import { DataHealthCard } from './DataHealthCard';

const mockRun = runDataQualityAgent as unknown as ReturnType<typeof vi.fn>;
const mockExport = exportArtifactAsHtml as unknown as ReturnType<typeof vi.fn>;

// Agent run returns the artifact to_dict() shape (id + nested content).
const dq = (summary: string, findings: string[] = []) => ({
  id: 'a1', type: 'data_health', title: 'Health', status: 'saved', summary,
  content: { findings, checks_run: 1, issues_found: findings.length },
  evidence: [], lineage: {},
});

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
});

describe('DataHealthCard', () => {
  it('renders manual trigger button', () => {
    render(<DataHealthCard />);
    expect(screen.getByRole('button', { name: 'Kiểm tra' })).toBeInTheDocument();
  });

  it('auto-runs when autoRun is true', async () => {
    mockRun.mockResolvedValue(dq('2 vấn đề phát hiện'));
    render(<DataHealthCard autoRun={true} />);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalled();
      expect(screen.getByText(/2 vấn đề phát hiện/)).toBeInTheDocument();
    });
  });

  it('handles manual trigger click', async () => {
    mockRun.mockResolvedValue(dq('OK'));
    const { container } = render(<DataHealthCard />);
    const btn = container.querySelector('button');
    fireEvent.click(btn!);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalled();
      expect(screen.getByText('OK')).toBeInTheDocument();
    });
  });

  it('exports via the backend artifact endpoint (same path as Reports tab)', async () => {
    mockRun.mockResolvedValue(dq('OK'));
    const { container } = render(<DataHealthCard />);
    fireEvent.click(container.querySelector('button')!);
    await waitFor(() => expect(screen.getByText('Xuất PDF')).toBeInTheDocument());
    fireEvent.click(screen.getByText('Xuất PDF'));
    expect(mockExport).toHaveBeenCalledWith('a1');
  });

  it('shows error state with retry', async () => {
    mockRun.mockRejectedValue(new Error('Server error'));
    const { container } = render(<DataHealthCard />);
    const btn = container.querySelector('button');
    fireEvent.click(btn!);
    await waitFor(() => {
      expect(screen.getByText(/Server error/)).toBeInTheDocument();
      expect(screen.getByText('Thử lại')).toBeInTheDocument();
    });
  });

  it('shows loading skeleton while running', async () => {
    mockRun.mockImplementation(() => new Promise(() => {})); // never resolves
    const { container } = render(<DataHealthCard />);
    const btn = container.querySelector('button');
    fireEvent.click(btn!);
    await waitFor(() => {
      expect(screen.getByText('Đang quét dữ liệu...')).toBeInTheDocument();
    });
  });

  it('shows an honest insufficient-data state instead of a healthy-looking summary', async () => {
    mockRun.mockResolvedValue({
      ...dq('Chưa đủ dữ liệu để kiểm tra.'),
      content: {
        findings: [],
        checks_run: 0,
        issues_found: 0,
        health_score: 0,
        readiness_status: 'insufficient_data',
        readiness_label: 'Chưa đủ dữ liệu để kiểm tra',
        skipped_checks: [{ reason_vi: 'Thiếu bảng dữ liệu để chạy coverage đầy đủ.' }],
      },
    });
    render(<DataHealthCard autoRun={true} />);
    await waitFor(() => {
      expect(screen.getByText('Chưa đủ dữ liệu để kiểm tra')).toBeInTheDocument();
      expect(screen.getByText('1 kiểm tra chưa chạy được do thiếu bảng/cột.')).toBeInTheDocument();
    });
  });
});
