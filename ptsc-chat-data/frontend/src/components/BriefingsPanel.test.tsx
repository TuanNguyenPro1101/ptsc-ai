import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BriefingsPanel } from './BriefingsPanel';

const {
  mockListBriefings,
  mockListCurrentOrgMembers,
  mockSendTestBriefing,
  mockUpdateBriefing,
  mockCreateBriefing,
} = vi.hoisted(() => ({
  mockListBriefings: vi.fn(),
  mockListCurrentOrgMembers: vi.fn(),
  mockSendTestBriefing: vi.fn(),
  mockUpdateBriefing: vi.fn(),
  mockCreateBriefing: vi.fn(),
}));

vi.mock('../api', () => ({
  listBriefings: mockListBriefings,
  listCurrentOrgMembers: mockListCurrentOrgMembers,
  sendTestBriefing: mockSendTestBriefing,
  updateBriefing: mockUpdateBriefing,
  createBriefing: mockCreateBriefing,
}));

const SCHEDULE = {
  id: 7,
  org_id: 'org_alpha',
  owner_user_id: 'user-member-1',
  name: 'ORCA Daily Brief',
  frequency: 'daily',
  send_time: '07:30',
  timezone: 'Asia/Ho_Chi_Minh',
  enabled: true,
  kpi_set: ['revenue_recognized', 'margin'],
  sections: {
    headline: true,
    kpi_table: true,
    anomalies: true,
    data_quality: true,
    evidence_link: true,
    cta: true,
  },
  recipients: ['user-member-1'],
  created_by: 'user-member-1',
  created_at: '2026-05-21T00:00:00Z',
  updated_at: '2026-05-21T00:00:00Z',
};

const MEMBER_ORG = {
  org_id: 'org_alpha',
  org_name: 'Alpha Org',
  industry: 'heavy_industry',
  plan: 'active',
  role: 'viewer',
  tier: 'starter',
};

describe('BriefingsPanel', () => {
  beforeEach(() => {
    mockUpdateBriefing.mockResolvedValue(SCHEDULE);
    mockCreateBriefing.mockResolvedValue(SCHEDULE);
    mockSendTestBriefing.mockResolvedValue({ ok: true, status: 'sent' });
    mockListCurrentOrgMembers.mockResolvedValue([
      { org_id: 'org_alpha', user_id: 'user-admin-1', user_email: 'admin@example.com', role: 'admin', joined_at: '2026-05-21T00:00:00Z' },
      { org_id: 'org_alpha', user_id: 'user-member-1', user_email: 'member@example.com', role: 'viewer', joined_at: '2026-05-21T00:00:00Z' },
    ]);
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    window.history.pushState({}, '', '/workspace');
  });

  it('shows self-only recipient view for members', async () => {
    mockListBriefings.mockResolvedValue({
      items: [SCHEDULE],
      history: [],
      org_tier: 'starter',
      flag_enabled: true,
      actor_user_id: 'user-member-1',
    });

    render(<BriefingsPanel org={MEMBER_ORG} userEmail="member@example.com" />);

    expect(await screen.findByText('Executive daily briefing')).toBeInTheDocument();
    expect(screen.getByText('member@example.com')).toBeInTheDocument();
    expect(screen.queryByText('admin@example.com')).not.toBeInTheDocument();
  });

  it('shows internal recipient checklist for growth admins', async () => {
    mockListBriefings.mockResolvedValue({
      items: [{ ...SCHEDULE, owner_user_id: 'user-admin-1', recipients: ['user-admin-1', 'user-member-1'] }],
      history: [
        {
          run_id: 88,
          briefing_id: 44,
          scheduled_at: '2026-05-21T00:30:00Z',
          generated_at: '2026-05-21T00:31:00Z',
          status: 'sent',
          delivery_count: 1,
          owner_user_id: 'user-other-admin',
          name: 'Finance Brief',
          recipient_email: 'member@example.com',
          recipient_user_id: 'user-member-1',
          delivery_status: 'sent',
        },
      ],
      org_tier: 'growth',
      flag_enabled: true,
      actor_user_id: 'user-admin-1',
    });

    render(
      <BriefingsPanel
        org={{ ...MEMBER_ORG, role: 'admin', tier: 'growth' }}
        userEmail="admin@example.com"
      />
    );

    expect(await screen.findByText('admin@example.com')).toBeInTheDocument();
    expect(screen.getAllByText('member@example.com')).toHaveLength(2);
    expect(screen.getByText('Org delivery history')).toBeInTheDocument();
    expect(screen.getByText((content) => content.includes('Run #88'))).toBeInTheDocument();
    expect(mockListCurrentOrgMembers).toHaveBeenCalledOnce();
  });

  it('sends test email to the current user flow and refreshes history', async () => {
    const refreshed = {
      items: [SCHEDULE],
      history: [
        {
          run_id: 55,
          briefing_id: 7,
          scheduled_at: '2026-05-21T00:30:00Z',
          generated_at: '2026-05-21T00:30:10Z',
          status: 'sent',
          delivery_count: 1,
          owner_user_id: 'user-member-1',
          name: 'ORCA Daily Brief',
          recipient_email: 'member@example.com',
          recipient_user_id: 'user-member-1',
          delivery_status: 'sent',
        },
      ],
      org_tier: 'starter',
      flag_enabled: true,
      actor_user_id: 'user-member-1',
    };
    mockListBriefings
      .mockResolvedValueOnce({
        items: [SCHEDULE],
        history: [],
        org_tier: 'starter',
        flag_enabled: true,
        actor_user_id: 'user-member-1',
      })
      .mockResolvedValueOnce(refreshed);

    const user = userEvent.setup();
    render(<BriefingsPanel org={MEMBER_ORG} userEmail="member@example.com" />);

    await user.click(await screen.findByRole('button', { name: 'Send test' }));

    await waitFor(() => {
      expect(mockSendTestBriefing).toHaveBeenCalledWith(7);
    });
    expect(await screen.findByText(/Đã gửi test tới chính bạn/)).toBeInTheDocument();
    expect(await screen.findByText((content) => content.includes('Run #55'))).toBeInTheDocument();
  });

  it('shows preview-only notice when email provider is not configured', async () => {
    mockSendTestBriefing.mockResolvedValue({ ok: true, status: 'provider_not_configured' });
    mockListBriefings.mockResolvedValue({
      items: [SCHEDULE],
      history: [],
      org_tier: 'starter',
      flag_enabled: true,
      actor_user_id: 'user-member-1',
    });

    const user = userEvent.setup();
    render(<BriefingsPanel org={MEMBER_ORG} userEmail="member@example.com" />);

    await user.click(await screen.findByRole('button', { name: 'Send test' }));

    await waitFor(() => {
      expect(mockSendTestBriefing).toHaveBeenCalledWith(7);
    });
    expect(await screen.findByText(/chưa gửi email vì nhà cung cấp email chưa được cấu hình/i)).toBeInTheDocument();
  });

  it('highlights the panel on briefing deep link and hides it when the user route returns 404', async () => {
    window.history.pushState({}, '', '/workspace?tab=briefings');
    mockListBriefings.mockResolvedValueOnce({
      items: [SCHEDULE],
      history: [],
      org_tier: 'starter',
      flag_enabled: true,
      actor_user_id: 'user-member-1',
    });

    const { container, rerender } = render(<BriefingsPanel org={MEMBER_ORG} userEmail="member@example.com" />);
    const panel = await screen.findByText('Executive daily briefing');
    expect(panel.closest('#briefings-panel')).toHaveClass('ring-2');

    mockListBriefings.mockResolvedValueOnce(null);
    rerender(<BriefingsPanel org={{ ...MEMBER_ORG, org_id: 'org_beta' }} userEmail="member@example.com" />);
    await waitFor(() => {
      expect(container).toBeEmptyDOMElement();
    });
  });

  it('renders non-owned schedules as read-only for admins', async () => {
    mockListBriefings.mockResolvedValue({
      items: [{ ...SCHEDULE, owner_user_id: 'user-member-1' }],
      history: [],
      org_tier: 'growth',
      flag_enabled: true,
      actor_user_id: 'user-admin-1',
    });

    render(
      <BriefingsPanel
        org={{ ...MEMBER_ORG, role: 'admin', tier: 'growth' }}
        userEmail="admin@example.com"
      />
    );

    expect(await screen.findByText(/chế độ chỉ đọc/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send test' })).toBeDisabled();
    expect(screen.getByLabelText('Enabled')).toBeDisabled();
  });
});
