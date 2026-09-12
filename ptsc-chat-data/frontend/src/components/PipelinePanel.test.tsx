import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { PipelinePanel } from './PipelinePanel';
import type { QueryResponse } from '../types';

afterEach(cleanup);

const response = {
  question: 'Có bao nhiêu nhiệm vụ đang quá hạn?',
  sql: 'SELECT COUNT(DISTINCT t.task_code) FROM fact_dtl_obt_task t WHERE t.is_overdue = 1',
  rows: [{ so_nhiem_vu_qua_han_count: 54 }],
  columns: ['so_nhiem_vu_qua_han_count'],
  charts: [
    {
      type: 'bar',
      x_key: 'nhom',
      y_keys: ['so_hang_muc_count'],
      title: 'Phân bổ theo ban chủ trì',
      description: 'Cùng phạm vi với câu trả lời, tách theo ban chủ trì (5 nhóm nhiều nhất trong 19).',
      colors: [],
      data: [{ nhom: 'Ban Điện', so_hang_muc_count: 9 }],
    },
  ],
  planner: {
    strategy: 'deterministic',
    query_mode: 'generic',
    rationale: 'heuristic-planner|pmo_shape=scalar_count|pmo_overdue=1|pmo_dept=Ban Thương mại|pmo_order=desc',
  },
  insight: { summary: 'Phạm vi: quá hạn. 54 nhiệm vụ quá hạn.', trends: ['a', 'b'], causes: ['c'], actions: [], anomalies: [] },
  observability: {
    trace_id: 't1',
    total_latency_ms: 3020,
    input_tokens: 0,
    cached_input_tokens: 0,
    output_tokens: 0,
    total_tokens: 2839,
    estimated_cost_usd: 0.0019,
    stage_metrics: [
      { stage: 'llm_insight', latency_ms: 2781, input_tokens: 0, cached_input_tokens: 0, output_tokens: 0, total_tokens: 2839, estimated_cost_usd: 0.0019, llm_calls: 1, models: [] },
    ],
  },
} as unknown as QueryResponse;

describe('PipelinePanel', () => {
  it('reads the PMO plan tags back in Vietnamese', () => {
    render(<PipelinePanel data={response} />);
    expect(screen.getByText('Đếm một con số')).toBeInTheDocument();
    expect(screen.getByText('chỉ nhiệm vụ quá hạn')).toBeInTheDocument();
    expect(screen.getByText('Ban Thương mại')).toBeInTheDocument();
    expect(screen.getByText('cao → thấp')).toBeInTheDocument();
  });

  it('shows a sub-second-honest latency instead of vi-VN thousands', () => {
    render(<PipelinePanel data={response} />);
    // 2781ms grouped as "2.781 ms" reads as 2,781 ms to a Vietnamese eye.
    expect(screen.getByText('2.8 s')).toBeInTheDocument();
    expect(screen.queryByText('2.781 ms')).not.toBeInTheDocument();
  });

  it('says the chart carries its own rows', () => {
    render(<PipelinePanel data={response} />);
    expect(screen.getByText(/dữ liệu riêng của biểu đồ, 1 nhóm/)).toBeInTheDocument();
  });

  it('renders an unlabelled tag raw rather than dropping it', () => {
    const withUnknown = {
      ...response,
      planner: { ...response.planner, rationale: 'heuristic-planner|pmo_brand_new=xyz' },
    } as QueryResponse;
    render(<PipelinePanel data={withUnknown} />);
    expect(screen.getByText('pmo_brand_new')).toBeInTheDocument();
    expect(screen.getByText('xyz')).toBeInTheDocument();
  });
});
