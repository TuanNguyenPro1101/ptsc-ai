import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { askQuestion, askQuestionStream, checkHealth } from './api';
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

  it('calls default API base URL and returns data on success', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => baseResponse,
    } as Response);

    const result = await askQuestion('Doanh thu?', 'session_1');

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8010/api/query',
      expect.objectContaining({ method: 'POST' })
    );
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
      'Không thể kết nối tới máy chủ. Vui lòng thử lại.'
    );
  });

  it('returns backend health payload on success', async () => {
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'ok',
        message: 'PTSC Data Engine running',
        checks: {
          rate_limit: {
            status: 'ok',
            enabled: true,
            window_seconds: 60,
            max_requests: 10,
            active_buckets: 0,
            message: 'Rate limiting enabled at 10 requests / 60s.',
          },
        },
      }),
    } as Response);

    const result = await checkHealth();

    expect(fetchMock).toHaveBeenCalledWith('http://127.0.0.1:8010/api/health', { signal: undefined });
    expect(result.status).toBe('ok');
    expect(result.checks?.rate_limit?.max_requests).toBe(10);
  });

  it('maps health probe network failures to a demo-friendly message', async () => {
    fetchMock.mockRejectedValue(new Error('network down'));

    await expect(checkHealth()).rejects.toThrow('Không thể kết nối tới backend demo.');
  });

  it('rejects out-of-order streaming events to protect demo flow', async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"event":"charts","data":{"charts":[]}}\n\n'));
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ event: 'done', data: { response: baseResponse } })}\n\n`));
        controller.close();
      },
    });

    fetchMock.mockResolvedValue({
      ok: true,
      body: stream,
    } as Response);

    const handle = askQuestionStream('Doanh thu?', 'session_1', () => {});

    await expect(handle.response).rejects.toThrow('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
  });
});
