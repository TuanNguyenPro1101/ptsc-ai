import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MessageBubble } from './MessageBubble';

describe('MessageBubble', () => {
  it('shows retry button for assistant error and invokes callback', async () => {
    const onRetry = vi.fn();

    render(
      <MessageBubble
        message={{
          id: 'm1',
          role: 'assistant',
          content: '',
          error: 'Lỗi máy chủ',
          requestText: 'Top doanh thu',
          createdAt: new Date().toISOString(),
        }}
        onRetry={onRetry}
      />
    );

    const button = screen.getByRole('button', { name: 'Thử lại câu hỏi vừa thất bại' });
    await userEvent.click(button);

    expect(onRetry).toHaveBeenCalledWith('m1');
  });

  it('shows cancel button for loading assistant message and invokes callback', async () => {
    const onCancel = vi.fn();

    render(
      <MessageBubble
        message={{
          id: 'm2',
          role: 'assistant',
          content: 'Truy vấn vẫn đang chạy sau 30s.',
          isLoading: true,
          canCancel: true,
          statusTone: 'warning',
          createdAt: new Date().toISOString(),
        }}
        onCancel={onCancel}
      />
    );

    const button = screen.getByRole('button', { name: 'Hủy truy vấn đang chạy' });
    await userEvent.click(button);

    expect(onCancel).toHaveBeenCalledWith('m2');
  });
});
