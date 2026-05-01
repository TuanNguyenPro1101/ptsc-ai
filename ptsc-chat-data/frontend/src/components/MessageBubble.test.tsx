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
});
