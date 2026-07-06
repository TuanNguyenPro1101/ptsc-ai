import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DashboardView } from './DashboardView';
import type { OrgDashboardResponse } from '../types';

vi.mock('./ChartView', () => ({
  ChartView: () => <div data-testid="chart-view">chart</div>,
}));

const DASHBOARD_FIXTURE: OrgDashboardResponse = {
  org_id: 'org_mech',
  template: 'mechanical_manufacturing',
  supported: true,
  checked_at: '2026-06-20T08:00:00Z',
  freshness_ts: '2026-06-20T07:55:00Z',
  data_issue_count: 1,
  issues: [
    {
      id: 'issue_sales_revenue',
      title: 'Một phần doanh thu có thể thiếu do import drop.',
      severity: 'high',
      scope: {},
      impacted: {},
      sample_values: [],
      affected_kpis: ['sales_revenue'],
      business_impact: null,
      likely_cause: 'Thiếu product master.',
      remediation_steps: ['Sửa product master', 'Upload lại batch'],
      actions: [{ type: 'recheck' }],
      owner: null,
      status: 'open',
      source_batch_id: 'batch-1',
      created_at: '2026-06-20T07:00:00Z',
      resolved_at: null,
      evidence: [],
    },
  ],
  cards: [
    {
      metric_id: 'sales_revenue',
      label: 'Doanh thu',
      value: 2570,
      unit_metadata: {
        family: 'currency_vnd',
        raw_value: 2570,
        raw_text: null,
        display_value: '2,6 nghìn đồng',
        raw_display_value: '2,570',
        unit: 'nghìn đồng',
        scale: 1000,
        precision: 1,
        already_scaled: false,
      },
      comparison_period: 'So với 2026-04',
      change_abs: 530,
      change_pct: 0.26,
      freshness_ts: '2026-06-20T07:55:00Z',
      investigation_supported: true,
      drill_context: { metric: 'sales_revenue', filters: {}, period: { current: '2026-05' }, entity: {} },
      state: 'partial',
      state_note: 'Một phần doanh thu có thể thiếu do import drop.',
      ask_orca_question: 'Xu hướng doanh thu theo tháng',
    },
  ],
  charts: [
    {
      chart_id: 'sales_channel_mom',
      title: 'Doanh Thu Theo Kênh',
      description: 'Tháng này so với tháng trước.',
      state: 'ok',
      state_note: null,
      freshness_ts: '2026-06-20T07:55:00Z',
      columns: ['channel', 'revenue_this_month', 'revenue_prev_month'],
      column_labels: {
        channel: 'Kênh',
        revenue_this_month: 'Tháng này',
        revenue_prev_month: 'Tháng trước',
      },
      rows: [
        { channel: 'oem', revenue_this_month: 1400, revenue_prev_month: 1000 },
        { channel: 'direct', revenue_this_month: 1170, revenue_prev_month: 1040 },
      ],
      charts: [
        {
          type: 'bar',
          x_key: 'channel',
          y_keys: ['revenue_this_month', 'revenue_prev_month'],
          title: 'Doanh Thu Theo Kênh',
          description: 'Tháng này vs tháng trước.',
          colors: ['#0f766e', '#1d4ed8'],
        },
      ],
      unit_metadata: {
        revenue_this_month: {
          family: 'currency_vnd',
          raw_value: 1400,
          raw_text: null,
          display_value: '1,4 nghìn đồng',
          raw_display_value: '1,400',
          unit: 'nghìn đồng',
          scale: 1000,
          precision: 1,
          already_scaled: false,
        },
        revenue_prev_month: {
          family: 'currency_vnd',
          raw_value: 1000,
          raw_text: null,
          display_value: '1,0 nghìn đồng',
          raw_display_value: '1,000',
          unit: 'nghìn đồng',
          scale: 1000,
          precision: 1,
          already_scaled: false,
        },
      },
      drill_context: { metric: 'sales_revenue', filters: {}, period: { grain: 'month' }, entity: {} },
      ask_orca_question: 'Doanh thu theo kênh tháng này so với tháng trước',
    },
  ],
  note: null,
};

describe('DashboardView', () => {
  it('renders grouped cards, issues, and forwards Ask ORCA / Investigate actions', () => {
    const onAskOrca = vi.fn();
    const onInvestigate = vi.fn();
    const onRunRecheck = vi.fn().mockResolvedValue(undefined);

    render(
      <DashboardView
        data={DASHBOARD_FIXTURE}
        onAskOrca={onAskOrca}
        onInvestigate={onInvestigate}
        onRunRecheck={onRunRecheck}
        canRunRecheck={true}
      />,
    );

    expect(screen.getByText('Bảng điều hành xưởng cơ khí')).toBeInTheDocument();
    // Appears twice: once as the open data-issue title, once as the card's state note.
    expect(screen.getAllByText('Một phần doanh thu có thể thiếu do import drop.')).toHaveLength(2);
    expect(screen.getByTestId('chart-view')).toBeInTheDocument();
    expect(screen.getByText('sales_revenue')).toBeInTheDocument();
    expect(screen.getByText('Bước khắc phục')).toBeInTheDocument();
    expect(screen.getByText('Sửa product master')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Hỏi ORCA' }));
    expect(onAskOrca).toHaveBeenCalledWith('Xu hướng doanh thu theo tháng');

    fireEvent.click(screen.getByRole('button', { name: 'Tìm nguyên nhân giảm doanh thu' }));
    expect(onInvestigate).toHaveBeenCalledWith(DASHBOARD_FIXTURE.cards[0].drill_context);

    fireEvent.click(screen.getByRole('button', { name: 'Hỏi ORCA cách sửa' }));
    expect(onAskOrca).toHaveBeenCalledWith(expect.stringContaining('Một phần doanh thu có thể thiếu do import drop.'));

    fireEvent.click(screen.getByRole('button', { name: 'Chạy recheck' }));
    expect(onRunRecheck).toHaveBeenCalledTimes(1);
  });

  it('hides the Investigate button for unsupported metrics', () => {
    const unsupported = {
      ...DASHBOARD_FIXTURE,
      cards: [
        {
          ...DASHBOARD_FIXTURE.cards[0],
          metric_id: 'oee',
          label: 'OEE',
          investigation_supported: false,
        },
      ],
    };

    render(
      <DashboardView
        data={unsupported}
        onAskOrca={vi.fn()}
        onInvestigate={vi.fn()}
        onRunRecheck={vi.fn()}
      />,
    );

    expect(screen.queryByRole('button', { name: /điều tra/i })).not.toBeInTheDocument();
  });
});
