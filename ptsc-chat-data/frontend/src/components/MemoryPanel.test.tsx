import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, within, waitFor, fireEvent } from '@testing-library/react';
import { MemoryPanel } from './MemoryPanel';

// MemoryPanel is capture-only UI: load private per-user signals, render them,
// allow single + bulk delete. We mock the api layer to focus on panel behavior.
vi.mock('../api', () => ({
  getUserMemory: vi.fn(),
  deleteUserMemoryEntry: vi.fn(),
  deleteAllUserMemory: vi.fn(),
}));

import { getUserMemory, deleteUserMemoryEntry, deleteAllUserMemory } from '../api';

const entries = [
  { id: 'e1', kind: 'kpi_affinity', key: 'doanh thu', hits: 3 },
  { id: 'e2', kind: 'dimension_affinity', key: 'theo tháng', hits: 1 },
];

beforeEach(() => vi.clearAllMocks());

describe('MemoryPanel', () => {
  it('shows the empty state when there are no entries', async () => {
    vi.mocked(getUserMemory).mockResolvedValue([] as any);
    const { container } = render(<MemoryPanel />);
    expect(await within(container).findByText(/chưa có dữ liệu bộ nhớ/i)).toBeInTheDocument();
  });

  it('renders learned entries with their kind label and key', async () => {
    vi.mocked(getUserMemory).mockResolvedValue(entries as any);
    const { container } = render(<MemoryPanel />);
    expect(await within(container).findByText('doanh thu')).toBeInTheDocument();
    expect(within(container).getByText('KPI quan tâm')).toBeInTheDocument();
    expect(within(container).getByText('theo tháng')).toBeInTheDocument();
  });

  it('deletes a single entry then reloads the list', async () => {
    vi.mocked(getUserMemory).mockResolvedValue(entries as any);
    vi.mocked(deleteUserMemoryEntry).mockResolvedValue(undefined as any);
    const { container } = render(<MemoryPanel />);
    await within(container).findByText('doanh thu');
    fireEvent.click(within(container).getAllByText('Xóa')[0]);
    await waitFor(() => expect(deleteUserMemoryEntry).toHaveBeenCalledWith('e1'));
    expect(getUserMemory).toHaveBeenCalledTimes(2); // initial load + reload after delete
  });

  it('clears all memory then reloads', async () => {
    vi.mocked(getUserMemory).mockResolvedValue(entries as any);
    vi.mocked(deleteAllUserMemory).mockResolvedValue(undefined as any);
    const { container } = render(<MemoryPanel />);
    await within(container).findByText('doanh thu');
    fireEvent.click(within(container).getByText('Xóa tất cả'));
    await waitFor(() => expect(deleteAllUserMemory).toHaveBeenCalled());
    expect(getUserMemory).toHaveBeenCalledTimes(2);
  });
});
