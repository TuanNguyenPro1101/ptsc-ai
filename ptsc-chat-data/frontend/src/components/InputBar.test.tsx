import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { InputBar } from './InputBar';

afterEach(cleanup);

describe('composer height', () => {
  it('stays at its one-line minimum while the box is empty', () => {
    render(<InputBar onSend={vi.fn()} placeholder="Hỏi về nhiệm vụ, ban chủ trì, nhóm công việc hoặc tiến độ..." />);
    const box = screen.getByLabelText('Ô nhập câu hỏi phân tích dữ liệu') as HTMLTextAreaElement;
    // A long placeholder wraps in the narrow chat column; sizing to scrollHeight
    // would grow the composer before the user typed anything.
    expect(box.style.height).toBe('auto');
  });

  it('grows once there is content', () => {
    render(<InputBar onSend={vi.fn()} />);
    const box = screen.getByLabelText('Ô nhập câu hỏi phân tích dữ liệu') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'Nhiệm vụ nào quá hạn?' } });
    expect(box.style.height).not.toBe('auto');
  });

  it('does not put another template vocabulary in the fallback placeholder', () => {
    render(<InputBar onSend={vi.fn()} />);
    const box = screen.getByLabelText('Ô nhập câu hỏi phân tích dữ liệu') as HTMLTextAreaElement;
    expect(box.placeholder.toLowerCase()).not.toContain('doanh thu');
  });
});
