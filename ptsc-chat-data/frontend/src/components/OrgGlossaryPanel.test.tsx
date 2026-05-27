import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';

vi.mock('../api', () => ({
  listOrgMemory: vi.fn(),
  createOrgMemoryEntry: vi.fn(),
  approveOrgMemoryEntry: vi.fn(),
  deprecateOrgMemoryEntry: vi.fn(),
}));

import { listOrgMemory, createOrgMemoryEntry, approveOrgMemoryEntry } from '../api';
import { OrgGlossaryPanel } from './OrgGlossaryPanel';

const mockList = listOrgMemory as unknown as ReturnType<typeof vi.fn>;
const mockCreate = createOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;
const mockApprove = approveOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
});

describe('OrgGlossaryPanel', () => {
  it('shows non-admin message for non-admin users', () => {
    render(<OrgGlossaryPanel isAdmin={false} />);
    expect(screen.getByText(/Chỉ admin mới có quyền/)).toBeInTheDocument();
  });

  it('renders empty state for admin', async () => {
    mockList.mockResolvedValue({ entries: [], count: 0 });
    render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => {
      expect(screen.getByText(/Chưa có thuật ngữ nào/)).toBeInTheDocument();
    });
  });

  it('renders entries with status badges', async () => {
    mockList.mockResolvedValue({
      entries: [
        { id: '1', tenant_id: 't1', category: 'glossary', key: 'tồn đọng', value: 'backlog_value', aliases_json: [], status: 'approved', confidence: null, source: '', created_by: '', approved_by: 'admin', created_at: '2024-01-01' },
        { id: '2', tenant_id: 't1', category: 'metric_definition', key: 'doanh thu', value: 'revenue', aliases_json: [], status: 'proposed', confidence: null, source: 'feedback_dislike', created_by: '', approved_by: '', created_at: '2024-01-02' },
      ],
      count: 2,
    });
    render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => {
      expect(screen.getByText('tồn đọng')).toBeInTheDocument();
      expect(screen.getByText('doanh thu')).toBeInTheDocument();
      expect(screen.getByText('Đã duyệt')).toBeInTheDocument();
      expect(screen.getByText(/Đề xuất từ phản hồi/)).toBeInTheDocument();
    });
  });

  it('creates a new entry via form', async () => {
    mockList.mockResolvedValue({ entries: [], count: 0 });
    mockCreate.mockResolvedValue({ id: 'new-1', category: 'glossary', key: 'test term', value: '', status: 'proposed' });
    const { container } = render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => expect(container.textContent).toContain('Thêm'));
    // Click the "+ Thêm" button
    const addBtn = screen.getAllByRole('button').find(b => b.textContent?.includes('Thêm'));
    fireEvent.click(addBtn!);
    const keyInput = screen.getByPlaceholderText('vd: tồn đọng');
    fireEvent.change(keyInput, { target: { value: 'test term' } });
    const createBtn = screen.getByRole('button', { name: 'Tạo mới' });
    fireEvent.click(createBtn);
    await waitFor(() => {
      expect(mockCreate).toHaveBeenCalledWith(expect.objectContaining({ key: 'test term', category: 'glossary' }));
    });
  });

  it('approves a proposed entry', async () => {
    mockList.mockResolvedValue({
      entries: [
        { id: '1', tenant_id: 't1', category: 'glossary', key: 'pending', value: '', aliases_json: [], status: 'proposed', confidence: null, source: '', created_by: '', approved_by: '', created_at: '2024-01-01' },
      ],
      count: 1,
    });
    mockApprove.mockResolvedValue(undefined);
    render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => screen.getByText('pending'));
    const approveBtns = screen.getAllByRole('button').filter(b => b.textContent === 'Duyệt');
    fireEvent.click(approveBtns[0]);
    await waitFor(() => {
      expect(mockApprove).toHaveBeenCalled();
    });
  });
});
