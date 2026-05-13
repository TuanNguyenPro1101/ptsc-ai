import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

vi.mock('../publicDemo', () => ({ PUBLIC_DEMO_MODE: true }));

import { ResultPanel } from './ResultPanel';

describe('Phase 2 UI public demo', () => {
  it('hides logs tab in public demo mode', () => {
    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT project_name FROM x',
          columns: ['project_name'],
          column_labels: { project_name: 'tên dự án' },
          rows: [{ project_name: 'A' }],
          charts: [],
          insight: {
            summary: 'ok',
            trends: [],
            anomalies: [],
            causes: [],
            actions: [],
            confidence: 0.9,
            data_sources: [],
          },
          entity_resolutions: [],
          cached: false,
          latency_ms: 1,
        }}
      />,
    );

    expect(screen.getByText('Tổng quan')).toBeInTheDocument();
    expect(screen.getByText('Dữ liệu')).toBeInTheDocument();
    expect(screen.queryByText('SQL & Logs')).not.toBeInTheDocument();
  });
});
