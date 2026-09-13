import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { ResultPanel } from './ResultPanel';
import { ChatPanel } from './ChatPanel';
import { ChartView } from './ChartView';

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

const NOW = new Date().toISOString();

describe('Phase 2 UI fixes', () => {
  it('renders scoped KPI summary cards in overview for ranking mode', async () => {
    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT revenue, cost FROM x',
          columns: ['revenue', 'cost'],
          column_labels: { revenue: 'doanh thu', cost: 'chi phí' },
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
          query_mode: 'ranking',
        }}
      />
    );

    expect(screen.getByText('Tổng doanh thu của 2 dòng hiển thị')).toBeInTheDocument();
    expect(screen.getByText('Tổng chi phí của 2 dòng hiển thị')).toBeInTheDocument();
    expect(screen.getByText('Lợi nhuận')).toBeInTheDocument();
  });

  it('hides KPI cards for trend/risk/generic modes', () => {
    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT revenue, cost FROM x',
          columns: ['revenue', 'cost'],
          column_labels: {},
          rows: [{ revenue: 1200, cost: 800 }],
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
          query_mode: 'trend',
        }}
      />
    );

    expect(screen.queryByText('Tổng doanh thu')).not.toBeInTheDocument();
  });

  it('keeps suggestion chips visible even when messages exist', () => {
    render(
      <ChatPanel
        messages={[
          { id: '1', role: 'user', content: 'hello', createdAt: NOW },
          { id: '2', role: 'assistant', content: 'ok', createdAt: NOW },
        ]}
        suggestions={['Gợi ý 1', 'Gợi ý 2']}
        onSendMessage={() => {}}
        onRetryMessage={() => {}}
        sessionTitle="Test session"
        sessions={[]}
        currentSessionId="test-id"
        onRenameCurrentSession={() => {}}
        onLoadSession={() => {}}
        onRenameSession={() => {}}
        onDeleteSession={() => {}}
        onNewChat={() => {}}
      />
    );

    expect(screen.getByText('Gợi ý')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Gửi gợi ý: Gợi ý 1' })).toBeInTheDocument();
    expect(screen.queryByText('Live')).not.toBeInTheDocument();
  });

  it('shows a recoverable history banner when session restore fails', () => {
    render(
      <ChatPanel
        messages={[]}
        suggestions={['Gợi ý 1']}
        onSendMessage={() => {}}
        onRetryMessage={() => {}}
        sessionTitle="Test session"
        sessions={[]}
        currentSessionId="test-id"
        onRenameCurrentSession={() => {}}
        onLoadSession={() => {}}
        onRenameSession={() => {}}
        onDeleteSession={() => {}}
        onNewChat={() => {}}
        sessionHistoryNotice="Lịch sử tạm thời không tải được. ORCA đang giữ nguyên danh sách hiện tại."
      />
    );

    expect(screen.getByText(/Lịch sử tạm thời không tải được/i)).toBeInTheDocument();
  });

  it('disables suggestion chips while a response is streaming', () => {
    render(
      <ChatPanel
        messages={[
          { id: '1', role: 'user', content: 'hello', createdAt: NOW },
          { id: '2', role: 'assistant', content: 'đang xử lý', createdAt: NOW, isLoading: true },
        ]}
        suggestions={['Gợi ý 1', 'Gợi ý 2']}
        onSendMessage={() => {}}
        onRetryMessage={() => {}}
        sessionTitle="Test session"
        sessions={[]}
        currentSessionId="test-id"
        onRenameCurrentSession={() => {}}
        onLoadSession={() => {}}
        onRenameSession={() => {}}
        onDeleteSession={() => {}}
        onNewChat={() => {}}
      />
    );

    expect(screen.getByRole('button', { name: 'Gửi gợi ý: Gợi ý 1' })).toBeDisabled();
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

  it('distinguishes a valid empty filter result from a missing-data workspace', () => {
    render(
      <ResultPanel
        data={{
          question: 'Doanh thu khách hàng tại miền Trung',
          sql: 'SELECT customer_name, revenue FROM fact_sales_order WHERE region = \'Central\'',
          columns: ['customer_name', 'revenue'],
          column_labels: {},
          rows: [],
          charts: [],
          insight: {
            summary: 'Truy vấn đã chạy thành công nhưng không có dữ liệu để phân tích.',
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
          query_mode: 'ranking',
        }}
      />
    );

    expect(screen.getByText('Không có bản ghi nào khớp bộ lọc hiện tại')).toBeInTheDocument();
    expect(screen.getByText(/không có dòng nào thỏa điều kiện hiện tại/i)).toBeInTheDocument();
  });

  it('keeps the upload guidance when backend marks the workspace as missing data', () => {
    render(
      <ResultPanel
        data={{
          question: 'Doanh thu khách hàng',
          sql: 'SELECT customer_name, revenue FROM fact_sales_order',
          columns: ['customer_name', 'revenue'],
          column_labels: {},
          rows: [],
          charts: [],
          insight: {
            summary: "Câu hỏi này cần sheet 'Đơn hàng' chưa có dữ liệu. Vui lòng import thêm dữ liệu trong Setup để ORCA trả lời chính xác.",
            trends: [],
            anomalies: [],
            causes: [],
            actions: [],
            confidence: 0,
            data_sources: [],
          },
          entity_resolutions: [],
          cached: false,
          latency_ms: 1,
          query_mode: 'ranking',
        }}
      />
    );

    expect(screen.getByText('Workspace chưa có đủ dữ liệu cho truy vấn này')).toBeInTheDocument();
    expect(screen.getByText(/hãy vào/i)).toBeInTheDocument();
  });

  it('sanitizes technical field names in chart title and description', () => {
    render(
      <ResultPanel
        data={{
          question: 'test',
          sql: 'SELECT project_name, revenue, cost FROM x',
          columns: ['project_name', 'revenue', 'cost'],
          column_labels: {
            project_name: 'tên dự án',
            revenue: 'doanh thu',
            cost: 'chi phí',
          },
          rows: [{ project_name: 'A', revenue: 1000, cost: 700 }],
          charts: [
            {
              type: 'bar',
              x_key: 'project_name',
              y_keys: ['revenue', 'cost'],
              title: 'Doanh thu và cost theo project_name',
              description: 'Biểu đồ thể hiện revenue, cost theo project_name.',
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
          query_mode: 'ranking',
        }}
      />
    );

    expect(screen.getByText(/Doanh thu và chi phí theo tên dự án/i)).toBeInTheDocument();
    expect(screen.getByText(/Biểu đồ thể hiện doanh thu, chi phí theo tên dự án/i)).toBeInTheDocument();
    expect(screen.queryByText(/revenue|cost|project_name/i)).not.toBeInTheDocument();
  });

  it('does not double the label suffix when the description already carries it (prod QA #11)', () => {
    // The backend description + title already use the human label
    // "OEE (hiệu suất thiết bị)". sanitizeDisplayText must be idempotent: it
    // must NOT re-expand the "OEE" prefix and produce a doubled suffix.
    render(
      <ResultPanel
        data={{
          question: 'OEE theo ngày',
          sql: 'SELECT period, oee FROM x',
          columns: ['period', 'oee'],
          column_labels: { period: 'kỳ', oee: 'OEE (hiệu suất thiết bị)' },
          rows: [
            { period: '2026-05-02', oee: 0.5 },
            { period: '2026-05-13', oee: 0.58 },
          ],
          charts: [
            {
              type: 'line',
              x_key: 'period',
              y_keys: ['oee'],
              title: 'OEE (hiệu suất thiết bị) theo kỳ',
              description:
                'Biểu đồ thể hiện OEE (hiệu suất thiết bị) theo kỳ. OEE (hiệu suất thiết bị) dao động từ 0,50 đến 0,58.',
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
          query_mode: 'trend',
        }}
      />
    );

    // The doubled suffix must never appear in the rendered UI.
    expect(screen.queryByText(/\(hiệu suất thiết bị\)\s*\(hiệu suất thiết bị\)/)).not.toBeInTheDocument();
    // And the correct single-suffix label is still present.
    expect(
      screen.getByText(/Biểu đồ thể hiện OEE \(hiệu suất thiết bị\) theo kỳ\./i)
    ).toBeInTheDocument();
  });

  it('renders enterprise tab labels and no-chart fallback safely', () => {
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
    expect(screen.getByText('Chưa có biểu đồ phù hợp để hiển thị cho kết quả hiện tại.')).toBeInTheDocument();
  });

  it('falls back to a table with a note when chart unit metadata is incomplete', async () => {
    render(
      <ResultPanel
        data={{
          question: 'Doanh thu theo tháng',
          sql: 'SELECT month, revenue FROM x',
          columns: ['month', 'revenue'],
          column_labels: { month: 'Tháng', revenue: 'Doanh thu' },
          rows: [{ month: '2026-05', revenue: 1_250_000_000 }],
          charts: [
            {
              type: 'bar',
              x_key: 'month',
              y_keys: ['revenue'],
              title: 'Doanh thu theo tháng',
              description: 'Test',
              colors: ['#1E3A5F'],
            },
          ],
          unit_metadata: {},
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
          query_mode: 'trend',
        }}
      />
    );

    expect(screen.getByText('Không đủ thông tin định dạng — hiển thị bảng.')).toBeInTheDocument();
    expect(await screen.findByText('Tổng cộng 1 dòng')).toBeInTheDocument();
    expect(screen.queryByText('Không đủ dữ liệu để vẽ biểu đồ')).not.toBeInTheDocument();
  });

  it('names the chart in the heading, states the takeaway under it, and keeps source metadata at the footer', async () => {
    render(
      <ResultPanel
        data={{
          question: 'Doanh thu theo ban',
          sql: 'SELECT department, revenue FROM x',
          columns: ['department', 'revenue'],
          column_labels: { department: 'ban', revenue: 'Doanh thu' },
          rows: [{ department: 'Ban A', revenue: 20 }, { department: 'Ban B', revenue: 10 }],
          charts: [
            {
              type: 'bar',
              x_key: 'department',
              y_keys: ['revenue'],
              title: 'revenue theo ban',
              description: 'Biểu đồ thể hiện revenue theo ban.',
              colors: ['#1E3A5F'],
              data: [{ department: 'Ban A', revenue: 20 }, { department: 'Ban B', revenue: 10 }],
              takeaway: 'Ban A dẫn đầu với 20 revenue.',
              source_note: 'Nguồn: fact_dtl_obt_task · số liệu đến 2026-08-21 · n = 30',
            },
          ],
          unit_metadata: {},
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

    // The heading names the chart; the conclusion is a sentence beneath it. A
    // conclusion standing in the title slot reads as a caption with no subject.
    expect(await screen.findByRole('heading', { level: 3, name: 'Doanh thu theo ban' })).toBeInTheDocument();
    expect(screen.getByText('Ban A dẫn đầu với 20 Doanh thu.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 3, name: 'Ban A dẫn đầu với 20 Doanh thu.' })).not.toBeInTheDocument();
    const source = screen.getByText('Nguồn: fact_dtl_obt_task · số liệu đến 2026-08-21 · n = 30');
    expect(source.className).toContain('text-ink-faint');
  });

});
