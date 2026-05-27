import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';

vi.mock('../api', () => ({
  runDataQualityAgent: vi.fn(),
  getArtifactExportUrl: (id: string) => `/api/artifacts/${id}/export`,
}));

import { runDataQualityAgent } from '../api';
import { DataHealthCard } from './DataHealthCard';

const mockRun = runDataQualityAgent as unknown as ReturnType<typeof vi.fn>;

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
    mockRun.mockResolvedValue({ artifact_id: 'a1', title: 'Health', summary: '2 vấn đề phát hiện', findings: {} });
    render(<DataHealthCard autoRun={true} />);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalled();
      expect(screen.getByText(/2 vấn đề phát hiện/)).toBeInTheDocument();
    });
  });

  it('handles manual trigger click', async () => {
    mockRun.mockResolvedValue({ artifact_id: 'a1', title: 'Health', summary: 'OK', findings: {} });
    const { container } = render(<DataHealthCard />);
    const btn = container.querySelector('button');
    fireEvent.click(btn!);
    await waitFor(() => {
      expect(mockRun).toHaveBeenCalled();
      expect(screen.getByText('OK')).toBeInTheDocument();
    });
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
});
