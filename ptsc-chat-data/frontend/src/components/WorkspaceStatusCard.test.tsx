import { cleanup, render, screen } from '@testing-library/react';
import { afterEach } from 'vitest';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

vi.mock('./PersonaSelector', () => ({
  PersonaSelector: () => <div data-testid="persona-selector">persona</div>,
}));

vi.mock('./UsageDashboard', () => ({
  UsageDashboard: () => <div data-testid="usage-dashboard">usage dashboard</div>,
}));

import { WorkspaceStatusCard } from './WorkspaceStatusCard';

afterEach(() => {
  cleanup();
});

const ORG_FIXTURE = {
  org_id: 'org_alpha',
  org_name: 'Alpha Org',
  industry: 'mechanical_manufacturing',
  plan: 'active',
  role: 'admin',
  trial_ends_at: '2026-06-01T00:00:00Z',
  billing_status: 'active',
};

const USAGE_FIXTURE = {
  org_id: 'org_alpha',
  plan: 'active',
  limits: {
    monthly_query_limit: 2000,
    seat_limit: 10,
    rag_doc_limit: 50,
  },
  usage: {
    queries_this_month: 0,
    seats_used: 1,
    rag_docs_uploaded: 0,
    cache_hits_this_month: 0,
    estimated_cost_saved_usd: 0,
  },
  utilization: {
    queries_ratio: 0,
    seats_ratio: 0.1,
    rag_docs_ratio: 0,
  },
  near_limit_dimensions: [],
  upgrade_recommended: false,
  notes: [],
};

describe('WorkspaceStatusCard', () => {
  it('starts collapsed until the user expands it', async () => {
    const user = userEvent.setup();
    render(<WorkspaceStatusCard org={ORG_FIXTURE} usage={USAGE_FIXTURE} />);

    expect(screen.queryByTestId('usage-dashboard')).not.toBeInTheDocument();
    expect(screen.getByText('0/2000 truy vấn')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Mở rộng chi tiết sử dụng/i }));

    expect(screen.getByTestId('usage-dashboard')).toBeInTheDocument();
  });

  it('shows a setup shortcut for admins', () => {
    render(
      <WorkspaceStatusCard
        org={{
          ...ORG_FIXTURE,
          active_imported_at: '2026-05-22T14:25:52Z',
          active_import_batch_id: 'mechanical_manufacturing-20260522142547',
          onboarding_completed_at: '2026-05-22T14:25:55Z',
        }}
        usage={USAGE_FIXTURE}
      />,
    );

    const link = screen.getByRole('link', { name: 'Mở setup' });
    expect(link).toHaveAttribute('href', '/dashboard/setup');
  });

  it('hides the setup shortcut for non-admin roles', () => {
    render(
      <WorkspaceStatusCard
        org={{ ...ORG_FIXTURE, role: 'viewer' }}
        usage={USAGE_FIXTURE}
      />,
    );

    expect(screen.queryByRole('link', { name: /setup/i })).not.toBeInTheDocument();
  });
});
