import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, fireEvent, cleanup } from '@testing-library/react';

import { MessageBubble } from './MessageBubble';
import type { Message } from '../types';

vi.mock('../api', () => ({ submitFeedback: vi.fn() }));

afterEach(cleanup);

function answered(overrides: Partial<Message> = {}): Message {
  return {
    id: 'm1',
    role: 'assistant',
    content: 'Phạm vi: quá hạn. Ban Công nghiệp cao nhất với 7.',
    data: { query_id: 'q_123' },
    ...overrides,
  } as unknown as Message;
}

describe('MessageBubble replay', () => {
  it('lets the user put an earlier turn back in the result panel', () => {
    const onSelect = vi.fn();
    const { getByRole } = render(<MessageBubble message={answered()} onSelect={onSelect} />);
    fireEvent.click(getByRole('button', { name: /Ban Công nghiệp/ }));
    expect(onSelect).toHaveBeenCalledWith('q_123');
  });

  it('is not clickable while the turn is still loading', () => {
    const onSelect = vi.fn();
    const { queryByRole } = render(
      <MessageBubble message={answered({ isLoading: true })} onSelect={onSelect} />,
    );
    expect(queryByRole('button', { name: /Ban Công nghiệp/ })).toBeNull();
  });

  it('is not clickable for a user message', () => {
    const onSelect = vi.fn();
    const { queryByRole } = render(
      <MessageBubble
        message={answered({ role: 'user', data: undefined })}
        onSelect={onSelect}
      />,
    );
    expect(queryByRole('button', { name: /Ban Công nghiệp/ })).toBeNull();
  });
});
