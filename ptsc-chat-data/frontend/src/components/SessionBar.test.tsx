import { describe, expect, it, vi } from 'vitest';
import { afterEach } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SessionBar } from './SessionBar';

afterEach(() => {
  cleanup();
});

describe('SessionBar', () => {
  it('renders placeholder title when no messages', () => {
    render(
      <SessionBar
        title=""
        hasMessages={false}
        onRename={() => {}}
        onShowHistory={() => {}}
        onNewChat={() => {}}
      />
    );
    expect(screen.getByText('Đoạn chat mới')).toBeInTheDocument();
  });

  it('renders session title when provided', () => {
    render(
      <SessionBar
        title="Top 5 dự án lợi nhuận"
        hasMessages={true}
        onRename={() => {}}
        onShowHistory={() => {}}
        onNewChat={() => {}}
      />
    );
    expect(screen.getByText('Top 5 dự án lợi nhuận')).toBeInTheDocument();
  });

  it('calls onShowHistory when history button clicked', async () => {
    const user = userEvent.setup();
    const onShowHistory = vi.fn();
    render(
      <SessionBar
        title="Test"
        hasMessages={true}
        onRename={() => {}}
        onShowHistory={onShowHistory}
        onNewChat={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Xem lịch sử chat' }));
    expect(onShowHistory).toHaveBeenCalledOnce();
  });

  it('calls onNewChat when new chat button clicked', async () => {
    const user = userEvent.setup();
    const onNewChat = vi.fn();
    render(
      <SessionBar
        title="Test"
        hasMessages={true}
        onRename={() => {}}
        onShowHistory={() => {}}
        onNewChat={onNewChat}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Tạo đoạn chat mới' }));
    expect(onNewChat).toHaveBeenCalledOnce();
  });

  it('shows input on rename button click and calls onRename on Enter', async () => {
    const user = userEvent.setup();
    const onRename = vi.fn();
    render(
      <SessionBar
        title="Old title"
        hasMessages={true}
        onRename={onRename}
        onShowHistory={() => {}}
        onNewChat={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Đổi tên đoạn chat' }));
    const input = screen.getByRole('textbox', { name: 'Tên đoạn chat' });
    expect(input).toBeInTheDocument();
    await user.clear(input);
    await user.type(input, 'New title');
    await user.keyboard('{Enter}');
    expect(onRename).toHaveBeenCalledWith('New title');
  });

  it('cancels rename on Escape key', async () => {
    const user = userEvent.setup();
    const onRename = vi.fn();
    render(
      <SessionBar
        title="Old title"
        hasMessages={true}
        onRename={onRename}
        onShowHistory={() => {}}
        onNewChat={() => {}}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Đổi tên đoạn chat' }));
    await user.keyboard('{Escape}');
    expect(onRename).not.toHaveBeenCalled();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
});
