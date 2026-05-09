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
});
