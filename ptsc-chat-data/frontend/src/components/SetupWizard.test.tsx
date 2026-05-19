import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const {
  mockApplyCurrentOrgTemplate,
  mockCommitCurrentOrgImport,
  mockCreateCurrentOrgCheckoutSession,
  mockInviteCurrentOrgMember,
  mockListTemplates,
  mockPreviewCurrentOrgImport,
} = vi.hoisted(() => ({
  mockApplyCurrentOrgTemplate: vi.fn(),
  mockCommitCurrentOrgImport: vi.fn(),
  mockCreateCurrentOrgCheckoutSession: vi.fn(),
  mockInviteCurrentOrgMember: vi.fn(),
  mockListTemplates: vi.fn(),
  mockPreviewCurrentOrgImport: vi.fn(),
}));

vi.mock('../api', () => ({
  applyCurrentOrgTemplate: mockApplyCurrentOrgTemplate,
  commitCurrentOrgImport: mockCommitCurrentOrgImport,
  createCurrentOrgCheckoutSession: mockCreateCurrentOrgCheckoutSession,
  inviteCurrentOrgMember: mockInviteCurrentOrgMember,
  listTemplates: mockListTemplates,
  previewCurrentOrgImport: mockPreviewCurrentOrgImport,
}));

import { SetupWizard } from './SetupWizard';

const ORG_FIXTURE = {
  org_id: 'org_alpha',
  org_name: 'Alpha Org',
  industry: '',
  plan: 'trial',
};

const TEMPLATE_FIXTURES = [
  {
    slug: 'heavy_industry',
    name: 'Heavy Industry',
    description: 'Heavy industry template',
    status: 'ready',
    metric_count: 21,
    starter_question_count: 8,
    sample_doc_count: 6,
    metrics: [],
    starter_questions: [],
    sample_corpus_files: [],
    landing: {},
    assets: { schema_sql: true, data_contract: true, excel_template: 'heavy.xlsx' },
  },
  {
    slug: 'commerce_logistics',
    name: 'Commerce & Logistics',
    description: 'Commerce template',
    status: 'ready',
    metric_count: 18,
    starter_question_count: 8,
    sample_doc_count: 6,
    metrics: [],
    starter_questions: [],
    sample_corpus_files: [],
    landing: {},
    assets: { schema_sql: true, data_contract: true, excel_template: 'commerce.xlsx' },
  },
  {
    slug: 'real_estate_services',
    name: 'Real Estate Services',
    description: 'Real estate template',
    status: 'ready',
    metric_count: 15,
    starter_question_count: 8,
    sample_doc_count: 6,
    metrics: [],
    starter_questions: [],
    sample_corpus_files: [],
    landing: {},
    assets: { schema_sql: true, data_contract: true, excel_template: 'res.xlsx' },
  },
  {
    slug: 'mechanical_manufacturing',
    name: 'Mechanical Manufacturing',
    description: 'Manufacturing template',
    status: 'ready',
    metric_count: 16,
    starter_question_count: 8,
    sample_doc_count: 6,
    metrics: [],
    starter_questions: [],
    sample_corpus_files: [],
    landing: {},
    assets: { schema_sql: true, data_contract: true, excel_template: 'mech.xlsx' },
  },
];

describe('SetupWizard', () => {
  beforeEach(() => {
    mockListTemplates.mockResolvedValue(TEMPLATE_FIXTURES);
    mockApplyCurrentOrgTemplate.mockResolvedValue({});
    mockCommitCurrentOrgImport.mockResolvedValue({});
    mockPreviewCurrentOrgImport.mockResolvedValue({
      file_name: 'sales.xlsx',
      file_size_bytes: 100,
      template_slug: 'heavy_industry',
      plan: 'trial',
      supported: true,
      table_summaries: [{ table_name: 'fact_project_finance', row_count: 1, columns: ['project_name'] }],
      missing_tables: [],
      errors: [],
      notes: [],
    });
    mockInviteCurrentOrgMember.mockResolvedValue({
      invite_id: 'invite_demo',
      invited_at: '2026-05-19T08:35:00Z',
      expires_at: '2026-05-26T08:35:00Z',
    });
    mockCreateCurrentOrgCheckoutSession.mockResolvedValue({
      org: { ...ORG_FIXTURE, industry: 'heavy_industry' },
      selected_price: { currency: 'USD', cycle: 'monthly', amount: 99 },
      mode: 'preview',
      session_id: 'sess_123',
      checkout_url: null,
      success_url: '/dashboard',
      cancel_url: '/dashboard/setup',
      missing_config: [],
      next_action: 'open_checkout',
      preview_payload: {},
      notes: [],
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it.each([
    [0, 'Heavy Industry'],
    [1, 'Use sample data'],
    [2, 'Email thành viên'],
    [3, 'Trial 14 ngày'],
  ])('matches snapshot for step %s', async (initialStep, expectedText) => {
    const { asFragment } = render(
      <SetupWizard
        org={ORG_FIXTURE}
        onWorkspaceRefresh={vi.fn()}
        onExit={vi.fn()}
        initialStep={initialStep as number}
      />,
    );

    await screen.findByText(expectedText as string);
    expect(asFragment()).toMatchSnapshot();
  });

  it('runs the linear wizard flow with sample data and skip members', async () => {
    const user = userEvent.setup();
    const onWorkspaceRefresh = vi.fn();
    const onExit = vi.fn();

    render(
      <SetupWizard
        org={ORG_FIXTURE}
        onWorkspaceRefresh={onWorkspaceRefresh}
        onExit={onExit}
      />,
    );

    await screen.findByText('Heavy Industry');
    await user.click(screen.getByRole('button', { name: /Heavy Industry/i }));
    await user.click(screen.getByRole('button', { name: /Tiếp tục với template này/i }));

    await screen.findByText('Use sample data');
    await user.click(screen.getByRole('button', { name: /^Tiếp tục$/i }));

    await screen.findByText('Email thành viên');
    await user.click(screen.getByRole('button', { name: /Skip for now/i }));

    await screen.findByText('Trial 14 ngày');
    await user.click(screen.getByRole('button', { name: /Hoàn tất setup/i }));

    await waitFor(() => {
      expect(mockApplyCurrentOrgTemplate).toHaveBeenCalledTimes(2);
      expect(mockApplyCurrentOrgTemplate).toHaveBeenNthCalledWith(1, 'heavy_industry', false, 'keep');
      expect(mockApplyCurrentOrgTemplate).toHaveBeenNthCalledWith(2, 'heavy_industry', true, 'keep');
      expect(onExit).toHaveBeenCalledTimes(1);
    });

    expect(mockInviteCurrentOrgMember).not.toHaveBeenCalled();
    expect(mockCreateCurrentOrgCheckoutSession).not.toHaveBeenCalled();
  });
});