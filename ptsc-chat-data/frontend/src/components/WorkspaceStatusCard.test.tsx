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
    expect(screen.getByText('0/2000')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Mở rộng chi tiết sử dụng/i }));

    expect(screen.getByTestId('usage-dashboard')).toBeInTheDocument();
  });

  // The "Quản lý workspace" button moved to the AppShell top bar — the card no
  // longer renders it (PersonaSelector now occupies the header row).
  it('does not render a "Quản lý workspace" button (moved to top bar)', () => {
    render(
      <WorkspaceStatusCard org={ORG_FIXTURE} usage={USAGE_FIXTURE} />,
    );

    expect(screen.queryByRole('button', { name: 'Quản lý workspace' })).not.toBeInTheDocument();
  });
});
