import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const {
  mockApplyCurrentOrgTemplate,
  mockCommitCurrentOrgImport,
  mockGetCurrentOrg,
  mockGetCurrentOrgSetupState,
  mockInviteCurrentOrgMember,
  mockListCurrentOrgMembers,
  mockListTemplates,
  mockPreviewCurrentOrgImport,
  mockRunCurrentOrgImportAiMap,
  mockUpdateCurrentOrgProfile,
  mockUpdateCurrentOrgSetupState,
  mockGetCurrentOrgDataCoverage,
  mockGetOrgDocuments,
  mockUploadOrgDocument,
  mockDeleteOrgDocument,
} = vi.hoisted(() => ({
  mockApplyCurrentOrgTemplate: vi.fn(),
  mockCommitCurrentOrgImport: vi.fn(),
  mockGetCurrentOrg: vi.fn(),
  mockGetCurrentOrgSetupState: vi.fn(),
  mockInviteCurrentOrgMember: vi.fn(),
  mockListCurrentOrgMembers: vi.fn(),
  mockListTemplates: vi.fn(),
  mockPreviewCurrentOrgImport: vi.fn(),
  mockRunCurrentOrgImportAiMap: vi.fn(),
  mockUpdateCurrentOrgProfile: vi.fn(),
  mockUpdateCurrentOrgSetupState: vi.fn(),
  mockGetCurrentOrgDataCoverage: vi.fn(() => Promise.resolve({ tables: {}, questions: [] })),
  mockGetOrgDocuments: vi.fn(() => Promise.resolve([])),
  mockUploadOrgDocument: vi.fn(),
  mockDeleteOrgDocument: vi.fn(),
}));

vi.mock('../api', () => ({
  applyCurrentOrgTemplate: mockApplyCurrentOrgTemplate,
  buildAbsoluteApiUrl: (path: string) => `http://127.0.0.1:8010/api${path.startsWith('/') ? path : `/${path}`}`,
  commitCurrentOrgImport: mockCommitCurrentOrgImport,
  getCurrentOrg: mockGetCurrentOrg,
  getCurrentOrgSetupState: mockGetCurrentOrgSetupState,
  getCurrentOrgDataCoverage: mockGetCurrentOrgDataCoverage,
  getOrgDocuments: mockGetOrgDocuments,
  uploadOrgDocument: mockUploadOrgDocument,
  deleteOrgDocument: mockDeleteOrgDocument,
  inviteCurrentOrgMember: mockInviteCurrentOrgMember,
  listCurrentOrgMembers: mockListCurrentOrgMembers,
  listTemplates: mockListTemplates,
  previewCurrentOrgImport: mockPreviewCurrentOrgImport,
  runCurrentOrgImportAiMap: mockRunCurrentOrgImportAiMap,
  updateCurrentOrgProfile: mockUpdateCurrentOrgProfile,
  updateCurrentOrgSetupState: mockUpdateCurrentOrgSetupState,
}));

import { SetupWizard } from './SetupWizard';

const ORG_FIXTURE = {
  org_id: 'org_alpha',
  org_name: 'Alpha Org',
  industry: '',
  plan: 'active',
  setup_step: '',
  setup_template: '',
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
    assets: { schema_sql: true, data_contract: true, excel_template: 'excel_template.xlsx' },
  },
];

const CLEAN_PREVIEW = {
  file_name: 'heavy.xlsx',
  file_size_bytes: 100,
  template_slug: 'heavy_industry',
  plan: 'active',
  supported: true,
  table_summaries: [{ table_name: 'fact_project_finance', row_count: 1, columns: ['project_id', 'revenue'] }],
  missing_tables: [],
  errors: [],
  notes: [],
  ai_summary: null,
  summary: { block_count: 0, warn_count: 1, can_commit: true, committable_tables_count: 1, skipped_tables_count: 0 },
  requires_ai_mapping: false,
  ai_mapping_available: true,
  ai_mapping_locked_reason: null,
  suggested_action: 'ready_for_commit',
};

describe('SetupWizard', () => {
  beforeEach(() => {
    mockListTemplates.mockResolvedValue(TEMPLATE_FIXTURES);
    mockGetCurrentOrgSetupState.mockResolvedValue({
      org_id: 'org_alpha',
      setup_step: 'template',
      setup_template: null,
      setup_updated_at: null,
      onboarding_completed_at: null,
    });
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE });
    mockUpdateCurrentOrgProfile.mockResolvedValue({ ...ORG_FIXTURE });
    mockListCurrentOrgMembers.mockResolvedValue([]);
    mockInviteCurrentOrgMember.mockResolvedValue({ invite_id: 'invite_test', invited_at: '', expires_at: '' });
    mockApplyCurrentOrgTemplate.mockResolvedValue({});
    mockUpdateCurrentOrgSetupState.mockResolvedValue({
      org_id: 'org_alpha',
      setup_step: 'upload',
      setup_template: 'heavy_industry',
      setup_updated_at: '2026-05-22T10:00:00Z',
      onboarding_completed_at: null,
    });
    mockPreviewCurrentOrgImport.mockResolvedValue(CLEAN_PREVIEW);
    mockRunCurrentOrgImportAiMap.mockResolvedValue(CLEAN_PREVIEW);
    mockCommitCurrentOrgImport.mockResolvedValue({
      org: {
        ...ORG_FIXTURE,
        industry: 'heavy_industry',
        active_import_batch_id: 'batch_001',
      },
      batch_id: 'batch_001',
      file_name: 'heavy.xlsx',
      file_size_bytes: 100,
      template_slug: 'heavy_industry',
      imported_tables: { fact_project_finance: 1 },
      warnings: [],
      activated: true,
      notes: [],
    });
  });

  it('shows AI mapping CTA for premium workspaces and runs the ai-map endpoint', async () => {
    const user = userEvent.setup();
    mockPreviewCurrentOrgImport.mockResolvedValueOnce({
      ...CLEAN_PREVIEW,
      requires_ai_mapping: true,
      summary: { block_count: 1, warn_count: 1, can_commit: false },
    });

    render(
      <SetupWizard
        org={ORG_FIXTURE}
        aiExcelImportState={{
          feature_key: 'ai_excel_import',
          allowed: true,
          enabled: true,
          locked_reason: null,
          required_tiers: ['growth', 'business'],
          org_tier: 'growth',
        }}
        onWorkspaceRefresh={vi.fn()}
        onExit={vi.fn()}
      />,
    );

    await screen.findByText('Heavy Industry');
    await user.click(screen.getByRole('button', { name: /Heavy Industry/i }));
    await user.click(screen.getByRole('button', { name: /Khóa template và tiếp tục/i }));

    const file = new File(['demo'], 'messy.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    await user.upload(screen.getByLabelText(/Chọn file Excel để kiểm tra/i), file);
    await user.click(screen.getByRole('button', { name: /Kiểm tra file/i }));
    expect(await screen.findByText(/cần AI hỗ trợ/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Dùng AI để mapping/i }));

    await waitFor(() => {
      expect(mockRunCurrentOrgImportAiMap).toHaveBeenCalledWith(file);
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('allows moving to review with block errors when ≥1 table is committable (partial import)', async () => {
    // Partial-import flow (C7): block errors on SOME sheets are not a hard stop as long as
    // at least one table is committable — blocked sheets are skipped, valid sheets commit.
    const user = userEvent.setup();
    mockPreviewCurrentOrgImport.mockResolvedValueOnce({
      ...CLEAN_PREVIEW,
      errors: [
        {
          sheet: 'fact_project_finance',
          row: 2,
          column: 'project_id',
          code: 'required_missing',
          severity: 'block',
          message_vi: 'Thiếu dữ liệu bắt buộc.',
          fix_vi: 'Điền lại project_id.',
        },
      ],
      summary: { block_count: 1, warn_count: 0, can_commit: false, committable_tables_count: 1, skipped_tables_count: 1 },
    });

    render(
      <SetupWizard
        org={ORG_FIXTURE}
        onWorkspaceRefresh={vi.fn()}
        onExit={vi.fn()}
      />,
    );

    await screen.findByText('Heavy Industry');
    await user.click(screen.getByRole('button', { name: /Heavy Industry/i }));
    await user.click(screen.getByRole('button', { name: /Khóa template và tiếp tục/i }));

    const file = new File(['demo'], 'heavy.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    await user.upload(screen.getByLabelText(/Chọn file Excel để kiểm tra/i), file);
    await user.click(screen.getByRole('button', { name: /Kiểm tra file/i }));

    // The block error is surfaced …
    expect(await screen.findByText('Thiếu dữ liệu bắt buộc.')).toBeInTheDocument();
    // … but the user can still proceed to review (partial import), not hard-blocked.
    expect(screen.getByRole('button', { name: /Sang bước review/i })).not.toBeDisabled();
  });

  it('blocks moving to review when NO table is committable (data too messy)', async () => {
    // C7: when zero tables are committable, proceeding would import nothing — block it.
    // ORCA has already applied its best mapping by this point, so the message tells the
    // user the data itself needs fixing.
    const user = userEvent.setup();
    mockPreviewCurrentOrgImport.mockResolvedValueOnce({
      ...CLEAN_PREVIEW,
      errors: [
        {
          sheet: 'fact_project_finance',
          row: 2,
          column: 'project_id',
          code: 'required_missing',
          severity: 'block',
          message_vi: 'Thiếu dữ liệu bắt buộc.',
          fix_vi: 'Điền lại project_id.',
        },
      ],
      summary: { block_count: 1, warn_count: 0, can_commit: false, committable_tables_count: 0, skipped_tables_count: 1 },
    });

    render(
      <SetupWizard
        org={ORG_FIXTURE}
        onWorkspaceRefresh={vi.fn()}
        onExit={vi.fn()}
      />,
    );

    await screen.findByText('Heavy Industry');
    await user.click(screen.getByRole('button', { name: /Heavy Industry/i }));
    await user.click(screen.getByRole('button', { name: /Khóa template và tiếp tục/i }));

    const file = new File(['demo'], 'heavy.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    await user.upload(screen.getByLabelText(/Chọn file Excel để kiểm tra/i), file);
    await user.click(screen.getByRole('button', { name: /Kiểm tra file/i }));

    expect(await screen.findByText('Thiếu dữ liệu bắt buộc.')).toBeInTheDocument();
    // Zero committable → blocked, with a message that ORCA already tried its best.
    expect(screen.getByRole('button', { name: /Sang bước review/i })).toBeDisabled();
    expect(screen.getByText(/ORCA đã thử map hết khả năng/i)).toBeInTheDocument();
  });

  it('runs the gated template -> preview -> review -> commit flow', async () => {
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
    await user.click(screen.getByRole('button', { name: /Khóa template và tiếp tục/i }));

    await waitFor(() => {
      expect(mockApplyCurrentOrgTemplate).toHaveBeenCalledWith('heavy_industry', false, 'keep');
      expect(mockUpdateCurrentOrgSetupState).toHaveBeenCalledWith({
        setupStep: 'upload',
        setupTemplate: 'heavy_industry',
        onboardingCompleted: false,
      });
    });

    const downloadLink = screen.getByRole('link', { name: /Tải mẫu Excel/i });
    expect(downloadLink).toHaveAttribute('href', expect.stringContaining(':8010/api/templates/heavy_industry/excel'));

    const file = new File(['demo'], 'heavy.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    await user.upload(screen.getByLabelText(/Chọn file Excel để kiểm tra/i), file);
    await user.click(screen.getByRole('button', { name: /Kiểm tra file/i }));

    expect(await screen.findByText(/0 block/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Sang bước review/i }));

    await waitFor(() => {
      expect(mockUpdateCurrentOrgSetupState).toHaveBeenCalledWith({
        setupStep: 'review',
        setupTemplate: 'heavy_industry',
        onboardingCompleted: false,
      });
    });

    expect(screen.getByRole('button', { name: /Commit import vào workspace/i })).toBeDisabled();
    await user.click(screen.getByRole('checkbox'));
    await user.click(screen.getByRole('button', { name: /Commit import vào workspace/i }));

    await waitFor(() => {
      expect(mockCommitCurrentOrgImport).toHaveBeenCalledWith(file);
      expect(mockUpdateCurrentOrgSetupState).toHaveBeenCalledWith({
        setupStep: 'done',
        setupTemplate: 'heavy_industry',
        onboardingCompleted: true,
      });
    });

    expect(await screen.findByText('Dữ liệu riêng đã sẵn sàng')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Trải nghiệm ngay/i }));
    expect(onExit).toHaveBeenCalledTimes(1);
    expect(onWorkspaceRefresh).toHaveBeenCalled();
  });

  it('resumes the saved review step from backend setup state', async () => {
    mockGetCurrentOrgSetupState.mockResolvedValueOnce({
      org_id: 'org_alpha',
      setup_step: 'review',
      setup_template: 'heavy_industry',
      setup_updated_at: '2026-05-22T10:00:00Z',
      onboarding_completed_at: null,
    });
    window.localStorage.setItem(
      'orca_setup_preview:org_alpha',
      JSON.stringify(CLEAN_PREVIEW),
    );

    render(
      <SetupWizard
        org={ORG_FIXTURE}
        onWorkspaceRefresh={vi.fn()}
        onExit={vi.fn()}
      />,
    );

    // First-run org (no prior import) → softened first-import framing.
    expect(await screen.findByText('Xác nhận nạp dữ liệu lần đầu')).toBeInTheDocument();
    expect(screen.getByText(/File đã bị mất khỏi phiên trình duyệt/i)).toBeInTheDocument();
  });
});
