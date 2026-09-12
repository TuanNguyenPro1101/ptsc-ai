import { describe, expect, it } from 'vitest';
import type { QueryResponse } from '../types';
import { buildAssistantBubbleContent, buildContextualSuggestions, isMeaningfulSuggestion, normalizeCompletedResponse, sanitizeSuggestionList } from './useChat';

describe('buildContextualSuggestions', () => {
  it('returns exactly 3 base suggestions when no question context', () => {
    const result = buildContextualSuggestions('', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result).toEqual([
      'Top 5 khách hàng theo doanh thu hiện tại',
      'Top 5 dự án có lợi nhuận cao nhất',
      'Hợp đồng nào có tiến độ billing chậm?',
    ]);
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

  it('generates document-focused follow-up suggestions for RAG questions', () => {
    const result = buildContextualSuggestions('So sánh báo giá merch Thy và Ms Hue', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(result.join(' ').toLowerCase()).toContain('báo giá');
    expect(result.join(' ').toLowerCase()).toContain('moq');
    expect(result.join(' ').toLowerCase()).not.toContain('doanh thu');
  });

  it('treats document suggestions as meaningful chips', () => {
    expect(isMeaningfulSuggestion('Điều khoản quan trọng nhất trong tài liệu này là gì?')).toBe(true);
    expect(isMeaningfulSuggestion('So sánh các báo giá theo giá và MOQ')).toBe(true);
  });

  it('keeps suggestions unique and complete', () => {
    const result = buildContextualSuggestions('So sánh doanh thu theo tháng của nhóm khách hàng đang nhắc tới', ['A', 'B', 'C']);
    expect(result).toHaveLength(3);
    expect(new Set(result).size).toBe(3);
    expect(result.some((item) => item.includes('...'))).toBe(false);
  });

  it('uses PMO follow-ups only inside a PMO workspace', () => {
    const pmo = buildContextualSuggestions(
      'Ban nào đang trễ nhiều nhất?',
      ['A', 'B', 'C'],
      'pmo_task_tracking',
    );
    expect(pmo.join(' ')).toContain('nhiệm vụ');
    const mech = buildContextualSuggestions(
      'Khách hàng nào đang có công nợ quá hạn trên 60 ngày?',
      ['A', 'B', 'C'],
      'mechanical_manufacturing',
    );
    expect(mech.join(' ')).not.toContain('nhiệm vụ');
  });

  it('filters out meaningless suggestion chips and backfills with defaults', () => {
    const result = sanitizeSuggestionList(['ok', '123', 'test', 'Khách hàng nào có doanh thu cao nhất?', 'Khách hàng nào có doanh thu cao nhất?']);
    expect(result).toHaveLength(3);
    expect(result[0]).toBe('Khách hàng nào có doanh thu cao nhất?');
    expect(result).toContain('Top 5 khách hàng theo doanh thu hiện tại');
    expect(result).not.toContain('ok');
    expect(result).not.toContain('123');
  });

  it('recognizes low-signal suggestion text as invalid', () => {
    expect(isMeaningfulSuggestion('ok')).toBe(false);
    expect(isMeaningfulSuggestion('...')).toBe(false);
    expect(isMeaningfulSuggestion('Khách hàng')).toBe(false);
    expect(isMeaningfulSuggestion('Khách hàng nào có doanh thu cao nhất?')).toBe(true);
  });

  it('replaces placeholder insight before a completed response is rendered', () => {
    const response: QueryResponse = {
      question: 'So sánh doanh thu',
      sql: 'SELECT business_unit_name, revenue FROM fact_project_finance',
      columns: ['business_unit_name', 'revenue'],
      rows: [{ business_unit_name: 'BU A', revenue: 100 }],
      charts: [],
      chart_config: undefined,
      insight: {
        summary: 'Đang phân tích dữ liệu...',
        trends: [],
        anomalies: [],
        causes: [],
        actions: [],
        confidence: 0,
        data_sources: [],
      },
      entity_resolutions: [],
      cached: false,
      latency_ms: 10,
    };

    const normalized = normalizeCompletedResponse(response);

    expect(normalized.insight.summary).toContain('chưa hoàn tất');
    expect(normalized.insight.summary).not.toBe('Đang phân tích dữ liệu...');
  });

  it('keeps RAG detail out of the chat bubble', () => {
    const response: QueryResponse = {
      question: 'chi tiết báo giá',
      sql: '',
      columns: [],
      rows: [],
      charts: [],
      chart_config: undefined,
      insight: {
        summary: '**Các báo giá đã lưu** gồm 2 file...',
        trends: [],
        anomalies: [],
        causes: [],
        actions: [],
        confidence: 0.9,
        data_sources: [],
      },
      direct_response: '**Các báo giá đã lưu** gồm 2 file rất dài...',
      rag_hits: [
        {
          doc_id: 'd1',
          chunk_id: 'c1',
          title: 'Báo giá merch Thy v2',
          doc_type: 'document',
          source_path: '',
          page: 1,
          content: 'Mug 119,000',
          score: 0.8,
          citation: 'Báo giá merch Thy v2',
        },
      ],
      entity_resolutions: [],
      cached: false,
      latency_ms: 10,
      response_type: 'rag',
    };

    expect(buildAssistantBubbleContent(response)).toBe(
      'Đã tìm thấy 1 nguồn tài liệu liên quan. Xem câu trả lời chi tiết ở khung kết quả.'
    );
  });

  it('keeps fusion detail out of the chat bubble', () => {
    const response: QueryResponse = {
      question: 'kết hợp dữ liệu và báo giá',
      sql: 'SELECT 1',
      columns: ['value'],
      rows: [{ value: 1 }],
      charts: [],
      chart_config: undefined,
      insight: {
        summary: 'Phân tích fusion chi tiết',
        trends: [],
        anomalies: [],
        causes: [],
        actions: [],
        confidence: 0.9,
        data_sources: [],
      },
      rag_hits: [
        {
          doc_id: 'd1',
          chunk_id: 'c1',
          title: 'Báo giá',
          doc_type: 'document',
          source_path: '',
          page: 1,
          content: 'Nội dung',
          score: 0.8,
          citation: 'Báo giá',
        },
        {
          doc_id: 'd2',
          chunk_id: 'c2',
          title: 'Hợp đồng',
          doc_type: 'contract',
          source_path: '',
          page: 2,
          content: 'Nội dung',
          score: 0.7,
          citation: 'Hợp đồng',
        },
      ],
      entity_resolutions: [],
      cached: false,
      latency_ms: 10,
      query_mode: 'hybrid_sql_rag',
      response_type: 'analytics',
    };

    expect(buildAssistantBubbleContent(response)).toBe(
      'Đã kết hợp dữ liệu bảng và 2 nguồn tài liệu. Xem phân tích chi tiết ở khung kết quả.'
    );
  });
});

describe('no cross-template vocabulary before the workspace resolves', () => {
  it('keeps heavy_industry follow-ups off a PMO turn', () => {
    const result = buildContextualSuggestions(
      'Top 5 ban có nhiều nhiệm vụ quá hạn nhất?',
      ['A', 'B', 'C'],
      'pmo_task_tracking',
    );
    const joined = result.join(' ').toLowerCase();
    for (const word of ['doanh thu', 'billing', 'hợp đồng', 'khách hàng']) {
      expect(joined).not.toContain(word);
    }
  });
});

describe('assistant bubble carries the answer, not a status line', () => {
  it('shows the insight summary so the scrollback is readable', () => {
    const response = {
      response_type: 'analytics',
      query_mode: 'ranking',
      insight: { summary: 'Phạm vi: quá hạn. Ban Công nghiệp cao nhất với 7.' },
    } as unknown as Parameters<typeof buildAssistantBubbleContent>[0];
    expect(buildAssistantBubbleContent(response)).toBe(
      'Phạm vi: quá hạn. Ban Công nghiệp cao nhất với 7.'
    );
  });

  it('falls back to the status line while the insight is still empty', () => {
    const response = {
      response_type: 'analytics',
      insight: { summary: 'Đang phân tích dữ liệu...' },
    } as unknown as Parameters<typeof buildAssistantBubbleContent>[0];
    expect(buildAssistantBubbleContent(response)).toBe('Đã phân tích xong dữ liệu.');
  });
});
