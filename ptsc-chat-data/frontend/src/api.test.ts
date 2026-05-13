import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { askQuestion } from './api';
import type { QueryResponse } from './types';

const baseResponse: QueryResponse = {
  question: 'test',
  sql: 'SELECT 1',
  columns: ['value'],
  column_labels: { value: 'giá trị' },
  rows: [{ value: 1 }],
  charts: [
    {
      type: 'bar',
      x_key: 'value',
      y_keys: ['value'],
      title: 'Chart',
      description: 'Biểu đồ test',
      colors: ['#1E3A5F'],
    },
  ],
  insight: {
    summary: 'ok',
    trends: [],
    anomalies: [],
    causes: [],
    actions: [],
    confidence: 1,
    data_sources: [],
  },
  entity_resolutions: [],
  cached: false,
  latency_ms: 10,
};

describe('api.askQuestion', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('calls a local API base URL and returns data on success', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/query',
      expect.objectContaining({ method: 'POST' })
    );
    expect(result.sql).toBe('SELECT 1');
  });

  it('falls back to another local API base when the first host fails', async () => {
    fetchMock
      .mockRejectedValueOnce(new Error('connection refused'))
      .mockResolvedValueOnce({
        ok: true,
        json: async () => baseResponse,
      } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.sql).toBe('SELECT 1');
  });

  it('maps backend detail message on API failure', async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 400,
      json: async () => ({ detail: 'Only SELECT queries are allowed' }),
    } as Response);

    await expect(askQuestion('bad', 'session_1')).rejects.toThrow('Only SELECT queries are allowed');
  });

  it('returns connection error message when network fails', async () => {
    fetchMock.mockRejectedValue(new Error('network down'));

    await expect(askQuestion('Doanh thu?', 'session_1')).rejects.toThrow(
      'Không thể kết nối tới máy chủ API'
    );
  });

  it('repairs mojibake text in analytics insight payloads', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        ...baseResponse,
        insight: {
          ...baseResponse.insight,
          summary: 'Káº¿t quáº£ hiá»‡n cho tháº¥y Giếng khoan Tây Nam 41 Ä‘ang dáº«n Ä‘áº§u vá» lợi nhuận.',
          trends: ['BiÃªn lá»£i nhuáº­n trung bÃ¬nh cá»§a nhÃ³m top Ä‘áº¡t 19.2%.'],
          anomalies: ['Thi công Cá Voi Xanh 43 cÃ³ biÃªn lá»£i nhuáº­n tháº¥p nháº¥t.'],
          causes: ['ChÃªnh lá»‡ch biÃªn lá»£i nhuáº­n cho tháº¥y cáº¥u trÃºc doanh thu/chi phÃ­ khÃ´ng Ä‘á»“ng Ä‘á»u.'],
        },
        charts: [
          {
            ...baseResponse.charts[0],
            description: 'Biá»ƒu Ä‘á»“ cho tháº¥y xu hÆ°á»›ng lá»£i nhuáº­n.',
          },
        ],
      }),
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(result.insight.summary).toContain('Kết quả hiện cho thấy');
    expect(result.insight.summary).toContain('đang dẫn đầu về lợi nhuận');
    expect(result.insight.trends[0]).toContain('Biên lợi nhuận trung bình');
    expect(result.insight.anomalies[0]).toContain('có biên lợi nhuận thấp nhất');
    expect(result.insight.causes[0]).toContain('cấu trúc doanh thu/chi phí');
    expect(result.charts[0].description).toContain('Biểu đồ cho thấy xu hướng lợi nhuận');
  });

  it('accepts a public demo response without internal fields', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        question: 'test',
        columns: ['value'],
        column_labels: { value: 'giá trị' },
        rows: [{ value: 1 }],
        charts: [],
        insight: baseResponse.insight,
        cached: false,
        latency_ms: 10,
        query_mode: 'ranking',
        response_type: 'analytics',
      }),
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(result.sql).toBeUndefined();
    expect(result.entity_resolutions).toBeUndefined();
    expect(result.rows).toEqual([{ value: 1 }]);
  });
});
