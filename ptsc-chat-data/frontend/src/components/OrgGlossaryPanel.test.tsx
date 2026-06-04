import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';

vi.mock('../api', () => ({
  listOrgMemory: vi.fn(),
  createOrgMemoryEntry: vi.fn(),
  updateOrgMemoryEntry: vi.fn(),
  approveOrgMemoryEntry: vi.fn(),
  deleteOrgMemoryEntry: vi.fn(),
  deprecateOrgMemoryEntry: vi.fn(),
}));

import { listOrgMemory, createOrgMemoryEntry, updateOrgMemoryEntry, approveOrgMemoryEntry, deleteOrgMemoryEntry } from '../api';
import { OrgGlossaryPanel } from './OrgGlossaryPanel';

const mockList = listOrgMemory as unknown as ReturnType<typeof vi.fn>;
const mockCreate = createOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;
const mockUpdate = updateOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;
const mockApprove = approveOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;
const mockDelete = deleteOrgMemoryEntry as unknown as ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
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
        { id: '1', tenant_id: 't1', category: 'glossary', key: 'tồn đọng', value: 'backlog_value', aliases: [], status: 'approved', confidence: null, source: '', created_by: '', approved_by: 'admin', created_at: '2024-01-01' },
        { id: '2', tenant_id: 't1', category: 'metric_definition', key: 'doanh thu', value: 'revenue', aliases: [], status: 'proposed', confidence: null, source: 'feedback_dislike', created_by: '', approved_by: '', created_at: '2024-01-02' },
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
        { id: '1', tenant_id: 't1', category: 'glossary', key: 'pending', value: '', aliases: [], status: 'proposed', confidence: null, source: '', created_by: '', approved_by: '', created_at: '2024-01-01' },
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

  it('updates an existing entry inline', async () => {
    mockList.mockResolvedValue({
      entries: [
        { id: 'seed-1', tenant_id: 't1', category: 'glossary', key: 'đúng hẹn', value: 'OTD', aliases: ['otd'], status: 'approved', confidence: 1, source: 'template_seed', created_by: '', approved_by: 'admin', created_at: '2024-01-01' },
      ],
      count: 1,
    });
    mockUpdate.mockResolvedValue({ id: 'seed-1', tenant_id: 't1', category: 'glossary', key: 'giao đúng hẹn', value: 'OTD đã chốt', aliases: ['otd'], status: 'approved', confidence: 1, source: 'template_seed', created_by: '', approved_by: 'admin', created_at: '2024-01-01' });

    render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => screen.getByText('đúng hẹn'));
    fireEvent.click(screen.getByRole('button', { name: 'Sửa' }));
    fireEvent.change(screen.getByDisplayValue('đúng hẹn'), { target: { value: 'giao đúng hẹn' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));

    await waitFor(() => {
      expect(mockUpdate).toHaveBeenCalledWith('seed-1', expect.objectContaining({ key: 'giao đúng hẹn' }));
    });
  });

  it('deletes an entry after confirmation', async () => {
    mockList.mockResolvedValue({
      entries: [
        { id: 'seed-2', tenant_id: 't1', category: 'glossary', key: 'phế phẩm', value: 'defect', aliases: [], status: 'approved', confidence: 1, source: 'template_seed', created_by: '', approved_by: 'admin', created_at: '2024-01-01' },
      ],
      count: 1,
    });
    mockDelete.mockResolvedValue(undefined);
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<OrgGlossaryPanel isAdmin={true} />);
    await waitFor(() => screen.getByText('phế phẩm'));
    fireEvent.click(screen.getByRole('button', { name: 'Xóa' }));

    await waitFor(() => {
      expect(mockDelete).toHaveBeenCalledWith('seed-2');
    });
  });
});
