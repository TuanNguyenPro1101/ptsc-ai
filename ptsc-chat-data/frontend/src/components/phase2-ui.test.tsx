import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ResultPanel } from './ResultPanel';
import { ChatPanel } from './ChatPanel';
import { ChartView } from './ChartView';

describe('Phase 2 UI fixes', () => {
  it('renders KPI summary cards in overview', async () => {
    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT revenue, cost FROM x',
          columns: ['revenue', 'cost'],
          rows: [
            { revenue: 1200, cost: 800 },
            { revenue: 1800, cost: 900 },
          ],
          charts: [
            {
              type: 'bar',
              x_key: 'month',
              y_keys: ['revenue'],
              title: 'chart',
              description: 'test chart',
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
      />
    );

    expect(screen.getByText('Tổng doanh thu')).toBeInTheDocument();
    expect(screen.getByText('Tổng chi phí')).toBeInTheDocument();
    expect(screen.getByText('Lợi nhuận')).toBeInTheDocument();
    expect(screen.getByText('Biên lợi nhuận')).toBeInTheDocument();
  });

  it('keeps suggestion chips visible even when messages exist', () => {
    render(
      <ChatPanel
        messages={[
          { id: '1', role: 'user', content: 'hello' },
          { id: '2', role: 'assistant', content: 'ok' },
        ]}
        suggestions={['Gợi ý 1', 'Gợi ý 2']}
        onSendMessage={() => {}}
        onRetryMessage={() => {}}
        onClearHistory={() => {}}
      />
    );

    expect(screen.getByText('Gợi ý truy vấn')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Gửi gợi ý: Gợi ý 1' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Xóa lịch sử trò chuyện' })).toBeInTheDocument();
    expect(screen.queryByText('Live')).not.toBeInTheDocument();
  });

  it('shows fallback instead of crashing when y_keys is empty', () => {
    render(
      <ChartView
        config={{
          type: 'pie',
          x_key: 'name',
          y_keys: [],
          title: 'chart',
          description: 'test',
          colors: ['#1E3A5F'],
        }}
        data={[{ name: 'A', value: 10 }]}
      />
    );

    expect(screen.getByText('Không đủ dữ liệu để vẽ biểu đồ')).toBeInTheDocument();
  });
});
