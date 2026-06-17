import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('./ChartView', () => ({
  ChartView: function ChartViewCrash() {
    throw new Error('chart crash');
  },
}));

vi.mock('./TableView', () => ({
  TableView: function TableViewCrash() {
    throw new Error('table crash');
  },
}));

vi.mock('./InvestigationTrigger', () => ({
  InvestigationTrigger: () => null,
}));

describe('ResultPanel ErrorBoundary', () => {
  let errorSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });

  afterEach(() => {
    errorSpy.mockRestore();
    cleanup();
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
          unit_metadata: {
            revenue: {
              family: 'currency_vnd',
              raw_value: 1000,
              raw_text: null,
              display_value: '1 nghìn đồng',
              raw_display_value: '1,000',
              unit: 'nghìn đồng',
              scale: 1000,
              precision: 1,
              already_scaled: false,
            },
          },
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

  it('keeps panel mounted when table child throws', async () => {
    const user = userEvent.setup();
    const { ResultPanel } = await import('./ResultPanel');

    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT project_name, revenue FROM x',
          columns: ['project_name', 'revenue'],
          column_labels: { project_name: 'tên dự án', revenue: 'doanh thu' },
          rows: [{ project_name: 'A', revenue: 1000 }],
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

    await user.click(screen.getAllByRole('tab', { name: 'Dữ liệu' })[0]);
    expect(await screen.findByText('Không thể hiển thị bảng dữ liệu.')).toBeInTheDocument();
  });
});
