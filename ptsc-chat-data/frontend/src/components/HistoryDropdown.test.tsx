import { describe, expect, it, vi } from 'vitest';
import { afterEach } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HistoryDropdown } from './HistoryDropdown';
import { ChatSessionSummary } from '../types';

afterEach(() => {
  cleanup();
});

const NOW = new Date().toISOString();

const mockSessions: ChatSessionSummary[] = [
  { id: 'sess-1', title: 'Top 5 dự án lợi nhuận', first_question: 'Top 5 dự án lợi nhuận', created_at: NOW, updated_at: NOW, message_count: 4 },
  { id: 'sess-2', title: 'Khách hàng tốt nhất', first_question: 'Khách hàng tốt nhất', created_at: NOW, updated_at: NOW, message_count: 2 },
];

describe('HistoryDropdown', () => {
  it('renders session list', () => {
    render(
      <HistoryDropdown
        sessions={mockSessions}
        currentSessionId="other"
        onSelect={() => {}}
        onRename={() => {}}
        onDelete={() => {}}
        onClose={() => {}}
      />
    );
    expect(screen.getByText('Top 5 dự án lợi nhuận')).toBeInTheDocument();
    expect(screen.getByText('Khách hàng tốt nhất')).toBeInTheDocument();
  });

  it('renders empty state when no sessions', () => {
    render(
      <HistoryDropdown
        sessions={[]}
        currentSessionId=""
        onSelect={() => {}}
        onRename={() => {}}
        onDelete={() => {}}
        onClose={() => {}}
      />
    );
    expect(screen.getByText('Chưa có đoạn chat nào được lưu.')).toBeInTheDocument();
  });

  it('calls onSelect when a session row is clicked', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <HistoryDropdown
        sessions={mockSessions}
        currentSessionId="other"
        onSelect={onSelect}
        onRename={() => {}}
        onDelete={() => {}}
        onClose={() => {}}
      />
    );
    await user.click(screen.getByText('Top 5 dự án lợi nhuận'));
    expect(onSelect).toHaveBeenCalledWith('sess-1');
  });

  it('shows confirm modal on delete click and calls onDelete on confirm', async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn();
    render(
      <HistoryDropdown
        sessions={mockSessions}
        currentSessionId="other"
        onSelect={() => {}}
        onRename={() => {}}
        onDelete={onDelete}
        onClose={() => {}}
      />
    );
    const deleteBtn = screen.getByRole('button', { name: /Xóa đoạn chat: Top 5 dự án lợi nhuận/ });
    await user.click(deleteBtn);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Xóa' }));
    expect(onDelete).toHaveBeenCalledWith('sess-1');
  });

  it('cancels delete when cancel button clicked', async () => {
    const user = userEvent.setup();
    const onDelete = vi.fn();
    render(
      <HistoryDropdown
        sessions={mockSessions}
        currentSessionId="other"
        onSelect={() => {}}
        onRename={() => {}}
        onDelete={onDelete}
        onClose={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: /Xóa đoạn chat: Top 5 dự án lợi nhuận/ }));
    await user.click(screen.getByRole('button', { name: 'Hủy' }));
    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('highlights current session', () => {
    const { container } = render(
      <HistoryDropdown
        sessions={mockSessions}
        currentSessionId="sess-1"
        onSelect={() => {}}
        onRename={() => {}}
        onDelete={() => {}}
        onClose={() => {}}
      />
    );
    const highlighted = container.querySelector('.border-cyan-500');
    expect(highlighted).not.toBeNull();
  });
});
