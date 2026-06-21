import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('../api', () => ({
  submitFeedback: vi.fn().mockResolvedValue(undefined),
}));

import { MessageBubble } from './MessageBubble';
import { submitFeedback } from '../api';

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

  it('opens dislike reason popup and submits reason metadata', async () => {
    const submit = vi.mocked(submitFeedback);
    submit.mockClear();

    render(
      <MessageBubble
        message={{
          id: 'm2',
          role: 'assistant',
          content: 'Đã tìm thấy 3 nguồn tài liệu liên quan.',
          createdAt: new Date().toISOString(),
          data: {
            query_id: 'q-rag',
            question: 'chi tiết báo giá',
            columns: [],
            rows: [],
            charts: [],
            insight: {
              summary: '',
              trends: [],
              anomalies: [],
              causes: [],
              actions: [],
              confidence: 1,
              data_sources: [],
            },
            cached: false,
            latency_ms: 100,
            query_mode: 'document_lookup',
          },
        }}
      />
    );

    await userEvent.click(screen.getByRole('button', { name: 'Đánh giá câu trả lời chưa đúng' }));
    await userEvent.click(screen.getByRole('button', { name: 'Sai số liệu' }));
    await userEvent.click(screen.getByRole('button', { name: 'Gửi góp ý' }));

    expect(submit).toHaveBeenCalledWith('q-rag', 'down', {
      reason: 'Sai số liệu',
      queryMode: 'document_lookup',
      answerPreview: 'Đã tìm thấy 3 nguồn tài liệu liên quan.',
    });
  });

  it('renders a concise bubble for a capability_gap answer (full menu stays in the panel)', () => {
    render(
      <MessageBubble
        message={{
          id: 'm-gap',
          role: 'assistant',
          content:
            'Tôi không thể trả lời yêu cầu này bằng dữ liệu hiện có. Phạm vi hiện tại là phân tích dữ liệu cho Mechanical Manufacturing... Bạn có thể chuyển sang một câu hỏi hợp lệ, ví dụ: ...',
          createdAt: new Date().toISOString(),
          data: {
            query_id: 'q-gap',
            question: 'lãi suất vay vốn thị trường hiện tại',
            columns: [],
            rows: [],
            charts: [],
            insight: {
              summary: '',
              trends: [],
              anomalies: [],
              causes: [],
              actions: [],
              confidence: 1,
              data_sources: [],
            },
            cached: false,
            latency_ms: 50,
            query_mode: 'capability_gap',
          },
        }}
      />
    );

    expect(screen.getByText(/ngoài phạm vi dữ liệu hiện tại/)).toBeInTheDocument();
    expect(screen.queryByText(/Tôi không thể trả lời yêu cầu này/)).not.toBeInTheDocument();
  });
});
