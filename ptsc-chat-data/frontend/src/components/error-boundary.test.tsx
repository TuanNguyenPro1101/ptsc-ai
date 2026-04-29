import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';

vi.mock('./ChartView', () => ({
  ChartView: function ChartViewCrash() {
    throw new Error('chart crash');
  },
}));

describe('ResultPanel ErrorBoundary', () => {
  let errorSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    errorSpy.mockRestore();
  });

  it('keeps panel mounted when chart child throws', async () => {
    const { ResultPanel } = await import('./ResultPanel');

    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT project_name, revenue FROM x',
          columns: ['project_name', 'revenue'],
          column_labels: { project_name: 'tên dự án', revenue: 'doanh thu' },
          rows: [{ project_name: 'A', revenue: 1000 }],
          charts: [
            {
              type: 'bar',
              x_key: 'project_name',
              y_keys: ['revenue'],
              title: 'Chart title',
              description: 'Chart description',
              colors: ['#1E3A5F'],
            },
          ],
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

    expect(await screen.findByText('Không thể hiển thị biểu đồ.')).toBeInTheDocument();
    expect(screen.getByText('Tổng quan')).toBeInTheDocument();
  });
});
