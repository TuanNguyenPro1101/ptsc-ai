import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';

const { mockUseChat } = vi.hoisted(() => ({
  mockUseChat: vi.fn(),
}));

const { mockGetCurrentOrg, mockGetCurrentOrgDashboard, mockGetCurrentOrgFeatures, mockUpdateCurrentOrgWebSearchFeature, mockGetCurrentOrgUsage, mockGetCurrentOrgReadiness, mockGetPendingInvites, mockGetStoredWorkspaceOrgId, mockListTemplates } = vi.hoisted(() => ({
  mockGetCurrentOrg: vi.fn(),
  mockGetCurrentOrgDashboard: vi.fn(),
  mockGetCurrentOrgFeatures: vi.fn(),
  mockUpdateCurrentOrgWebSearchFeature: vi.fn(),
  mockGetCurrentOrgUsage: vi.fn(),
  mockGetCurrentOrgReadiness: vi.fn(),
  mockGetPendingInvites: vi.fn(),
  mockGetStoredWorkspaceOrgId: vi.fn(),
  mockListTemplates: vi.fn(),
}));

vi.mock('./hooks/useChat', () => ({
  useChat: mockUseChat,
}));

vi.mock('./api', () => ({
  getCurrentOrg: mockGetCurrentOrg,
  getCurrentOrgDashboard: mockGetCurrentOrgDashboard,
  getCurrentOrgFeatures: mockGetCurrentOrgFeatures,
  updateCurrentOrgWebSearchFeature: mockUpdateCurrentOrgWebSearchFeature,
  getCurrentOrgUsage: mockGetCurrentOrgUsage,
  getCurrentOrgReadiness: mockGetCurrentOrgReadiness,
  getPendingInvites: mockGetPendingInvites,
  getStoredWorkspaceOrgId: mockGetStoredWorkspaceOrgId,
  listTemplates: mockListTemplates,
}));

vi.mock('./components/ChatPanel', () => ({
  ChatPanel: () => <div data-testid="chat-panel">chat panel</div>,
}));

vi.mock('./components/WorkspaceStatusCard', () => ({
  WorkspaceStatusCard: () => <div data-testid="workspace-status-card">workspace status</div>,
}));

vi.mock('./components/BriefingsPanel', () => ({
  BriefingsPanel: () => <div data-testid="briefings-panel">briefings panel</div>,
}));

vi.mock('./components/SetupWizard', () => ({
  SetupWizard: () => <div data-testid="setup-wizard">setup wizard</div>,
}));

vi.mock('./components/TrialBanner', () => ({
  TrialBanner: () => <div data-testid="trial-banner">trial banner</div>,
}));

vi.mock('./components/UpgradeBanner', () => ({
  UpgradeBanner: () => <div data-testid="upgrade-banner">upgrade banner</div>,
}));

vi.mock('./components/UsageDashboard', () => ({
  UsageDashboard: () => <div data-testid="usage-dashboard">usage dashboard</div>,
}));

vi.mock('./components/PersonaSelector', () => ({
  PersonaSelector: () => <div data-testid="persona-selector">persona</div>,
}));

vi.mock('./components/ResultPanel', () => ({
  ResultPanel: () => <div data-testid="result-panel">result panel</div>,
}));

vi.mock('./components/DashboardView', () => ({
  DashboardView: () => <div data-testid="dashboard-view">dashboard view</div>,
}));

vi.mock('./lib/supabase', () => ({
  supabase: {
    auth: {
      signOut: vi.fn(),
    },
  },
}));

import AppShell from './AppShell';

const ORG_FIXTURE = {
  org_id: 'org_alpha',
  org_name: 'Alpha Org',
  industry: '',
  plan: 'trial',
  billing_status: 'trialing',
  created_at: '2026-05-19T08:00:00Z',
};

const USAGE_FIXTURE = {
  org_id: 'org_alpha',
  plan: 'trial',
  billing_status: 'trialing',
  limits: { monthly_query_limit: 50, seat_limit: 3, rag_doc_limit: 10 },
  usage: {
    queries_this_month: 1,
    seats_used: 1,
    rag_docs_uploaded: 0,
    cache_hits_this_month: 0,
    estimated_cost_saved_usd: 0,
  },
  utilization: { queries_ratio: 0.02, seats_ratio: 0.33, rag_docs_ratio: 0 },
  near_limit_dimensions: [],
  upgrade_recommended: false,
  notes: [],
};

const READINESS_FIXTURE = {
  is_ready: false,
  template_applied: false,
  has_data: false,
  missing_steps: ['template', 'data'],
  checked_at: '2026-05-19T08:05:00Z',
};

const FEATURE_FIXTURE = {
  org_id: 'org_alpha',
  ai_excel_import: {
    feature_key: 'ai_excel_import' as const,
    allowed: true,
    enabled: true,
    locked_reason: null,
    required_tiers: ['growth', 'business'],
    org_tier: 'growth',
  },
  web_search: {
    feature_key: 'web_search' as const,
    allowed: true,
    enabled: true,
    locked_reason: null,
    required_tiers: ['growth', 'business'],
    org_tier: 'growth',
  },
};

const DASHBOARD_FIXTURE = {
  org_id: 'org_alpha',
  template: 'mechanical_manufacturing',
  supported: true,
  checked_at: '2026-05-19T08:05:00Z',
  freshness_ts: '2026-05-19T08:04:00Z',
  data_issue_count: 0,
  issues: [],
  cards: [],
  charts: [],
  note: null,
};

describe('AppShell setup and readiness gating', () => {
  beforeEach(() => {
    mockUseChat.mockReturnValue({
      messages: [],
      suggestions: [],
      sendMessage: vi.fn(),
      retryMessage: vi.fn(),
      clarifyMessage: vi.fn(),
      sessionTitle: 'Test session',
      sessions: [],
      currentSessionId: 'session-1',
      newChat: vi.fn(),
      loadSession: vi.fn(),
      renameCurrentSession: vi.fn(),
      renameSession: vi.fn(),
      deleteSession: vi.fn(),
      isAwaitingFirstResponse: false,
    });
    mockGetStoredWorkspaceOrgId.mockReturnValue('org_alpha');
    mockGetCurrentOrgFeatures.mockResolvedValue(FEATURE_FIXTURE);
    mockUpdateCurrentOrgWebSearchFeature.mockResolvedValue(FEATURE_FIXTURE);
    mockGetCurrentOrgUsage.mockResolvedValue(USAGE_FIXTURE);
    mockGetCurrentOrgReadiness.mockResolvedValue(READINESS_FIXTURE);
    mockGetPendingInvites.mockResolvedValue([]);
    mockListTemplates.mockResolvedValue([]);
    mockGetCurrentOrgDashboard.mockResolvedValue(DASHBOARD_FIXTURE);
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('renders the setup wizard on /dashboard/setup for admins', async () => {
    window.history.pushState({}, '', '/dashboard/setup');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'admin' });

    render(<AppShell />);

    expect(await screen.findByTestId('setup-wizard')).toBeInTheDocument();
    expect(screen.getByText('Hoàn tất cấu hình workspace')).toBeInTheDocument();
    expect(screen.getByText('Workspace chưa setup xong')).toBeInTheDocument();
    const scrollRegion = screen.getByTestId('workspace-scroll-region');
    expect(scrollRegion?.className).toContain('overflow-y-auto');
    expect(scrollRegion?.className).not.toContain('lg:overflow-hidden');
  });

  it('keeps the readiness banner hidden for members and shows the empty-state notice instead', async () => {
    window.history.pushState({}, '', '/workspace');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'viewer' });

    render(<AppShell />);

    expect(await screen.findByText('Workspace chưa có dữ liệu')).toBeInTheDocument();
    expect(screen.queryByText('Workspace chưa setup xong')).not.toBeInTheDocument();
    expect(screen.queryByTestId('setup-wizard')).not.toBeInTheDocument();
    expect(screen.queryByTestId('trial-banner')).not.toBeInTheDocument();
    expect(screen.queryByTestId('upgrade-banner')).not.toBeInTheDocument();
  });

  it('redirects members away from the setup route', async () => {
    window.history.pushState({}, '', '/dashboard/setup');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'viewer' });

    render(<AppShell />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/dashboard');
    });
    expect(screen.queryByTestId('setup-wizard')).not.toBeInTheDocument();
  });

  it('hides the readiness banner for admin when the workspace is already ready', async () => {
    window.history.pushState({}, '', '/dashboard');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'admin', industry: 'heavy_industry' });
    mockGetCurrentOrgReadiness.mockResolvedValue({
      ...READINESS_FIXTURE,
      is_ready: true,
      template_applied: true,
      has_data: true,
      missing_steps: [],
    });

    render(<AppShell />);

    await screen.findByTestId('workspace-status-card');
    expect(screen.queryByText('Workspace chưa setup xong')).not.toBeInTheDocument();
  });

  it('lets ready members land in chat without readiness warnings', async () => {
    window.history.pushState({}, '', '/dashboard');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'viewer', industry: 'heavy_industry' });
    mockGetCurrentOrgReadiness.mockResolvedValue({
      ...READINESS_FIXTURE,
      is_ready: true,
      template_applied: true,
      has_data: true,
      missing_steps: [],
    });

    render(<AppShell />);

    await screen.findByTestId('chat-panel');
    expect(screen.queryByText('Workspace chưa setup xong')).not.toBeInTheDocument();
    expect(screen.queryByText('Workspace chưa có dữ liệu')).not.toBeInTheDocument();
  });

  it('shows the curated dashboard for ready mechanical workspaces before chat results exist', async () => {
    window.history.pushState({}, '', '/dashboard');
    mockGetCurrentOrg.mockResolvedValue({ ...ORG_FIXTURE, role: 'viewer', industry: 'mechanical_manufacturing' });
    mockGetCurrentOrgReadiness.mockResolvedValue({
      ...READINESS_FIXTURE,
      is_ready: true,
      template_applied: true,
      has_data: true,
      missing_steps: [],
    });

    render(<AppShell />);

    expect(await screen.findByTestId('dashboard-view')).toBeInTheDocument();
    expect(screen.queryByText('Workspace chưa có dữ liệu')).not.toBeInTheDocument();
  });
});
