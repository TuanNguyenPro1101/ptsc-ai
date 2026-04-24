import { describe, expect, it } from 'vitest';
import { buildContextualSuggestions } from './useChat';

describe('buildContextualSuggestions', () => {
  it('returns exactly 3 base suggestions when no question context', () => {
    const result = buildContextualSuggestions('', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result).toEqual(['A', 'B', 'C']);
  });

  it('generates customer-focused follow-up suggestions', () => {
    const result = buildContextualSuggestions('Khách hàng nào trong nhóm trên có billing chậm hoặc rủi ro công nợ?', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result.join(' ').toLowerCase()).toContain('nhóm');
    expect(result.join(' ').toLowerCase()).toContain('rủi ro');
    expect(result.some((item) => item.includes('...'))).toBe(false);
  });

  it('generates project-focused follow-up suggestions', () => {
    const result = buildContextualSuggestions('dự án nào trễ tiến độ', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result.join(' ').toLowerCase()).toContain('dự án');
  });

  it('adapts suggestions for ranking-style questions', () => {
    const result = buildContextualSuggestions('Top 5 khách hàng theo doanh thu hiện tại', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result.join(' ').toLowerCase()).toContain('thứ hạng');
    expect(result.join(' ').toLowerCase()).toContain('doanh thu');
  });

  it('keeps suggestions unique and complete', () => {
    const result = buildContextualSuggestions('So sánh doanh thu theo tháng của nhóm khách hàng đang nhắc tới', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(new Set(result).size).toBe(3);
    expect(result.some((item) => item.includes('...'))).toBe(false);
  });
});
