import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { WorkspaceHub } from './WorkspaceHub';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

// Mock child components to isolate hub logic
vi.mock('./SetupWizard', () => ({
  SetupWizard: () => <div data-testid="setup-wizard">SetupWizard</div>,
}));
vi.mock('./ArtifactsPanel', () => ({
  ArtifactsPanel: () => <div data-testid="artifacts-panel">ArtifactsPanel</div>,
}));
vi.mock('./OrgGlossaryPanel', () => ({
  OrgGlossaryPanel: ({ isAdmin }: { isAdmin: boolean }) => (
    <div data-testid="glossary-panel">GlossaryPanel admin={String(isAdmin)}</div>
  ),
}));
vi.mock('./BriefingsPanel', () => ({
  BriefingsPanel: () => <div data-testid="briefings-panel">BriefingsPanel</div>,
}));
vi.mock('./DataHealthCard', () => ({
  DataHealthCard: () => <div data-testid="data-health">DataHealthCard</div>,
}));
vi.mock('../api', () => ({
  getOrgDocuments: vi.fn().mockResolvedValue([]),
  uploadOrgDocument: vi.fn().mockResolvedValue({ doc_id: '1', title: 'test.pdf', doc_type: 'pdf', chunks: 3 }),
  deleteOrgDocument: vi.fn().mockResolvedValue(undefined),
}));

const baseOrg: OrgSummaryResponse = {
  org_id: 'org-1',
  org_name: 'Test Org',
  industry: 'heavy_industry',
  plan: 'growth',
  role: 'admin',
};

const baseUsage: OrgUsageResponse = {
  org_id: 'org-1',
  plan: 'growth',
  limits: { monthly_query_limit: 1000, seat_limit: 10, rag_doc_limit: 20 },
  usage: { queries_this_month: 50, seats_used: 3, rag_docs_uploaded: 2, cache_hits_this_month: 10, estimated_cost_saved_usd: 0.5 },
  utilization: { queries_ratio: 0.05, seats_ratio: 0.3, rag_docs_ratio: 0.1 },
  near_limit_dimensions: [],
  upgrade_recommended: false,
  notes: [],
};

function getHub() {
  // In strict mode there may be multiple; grab the first
  const hubs = screen.getAllByTestId('workspace-hub');
  return hubs[0];
}

describe('WorkspaceHub', () => {
  const onClose = vi.fn();
  const onRefresh = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('does not render when open=false', () => {
    const { container } = render(
      <WorkspaceHub open={false} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    expect(container.innerHTML).toBe('');
  });

  it('shows 5 tabs for admin', () => {
    render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    const hub = getHub();
    const tabs = within(hub).getAllByRole('tab');
    const tabNames = tabs.map(t => t.textContent?.trim());
    expect(tabNames).toContain('Thiết lập');
    expect(tabNames).toContain('Thành viên');
    expect(tabNames).toContain('Báo cáo');
    expect(tabNames).toContain('Từ điển');
    expect(tabNames).toContain('Briefings');
    expect(tabs).toHaveLength(5);
  });

  it('shows only 3 tabs for member (no Thiết lập / Từ điển)', () => {
    const { container } = render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={false} org={{ ...baseOrg, role: 'member' }} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    const tabs = container.querySelectorAll('[role="tab"]');
    const tabNames = Array.from(tabs).map(t => t.textContent?.trim());
    expect(tabNames).toContain('Thành viên');
    expect(tabNames).toContain('Báo cáo');
    expect(tabNames).toContain('Briefings');
    expect(tabNames).not.toContain('Thiết lập');
    expect(tabNames).not.toContain('Từ điển');
  });

  it('switches tab content on click', () => {
    render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    const hub = getHub();

    // Default tab is setup for admin
    expect(within(hub).getByTestId('setup-wizard')).toBeInTheDocument();

    // Switch to reports
    fireEvent.click(within(hub).getByRole('tab', { name: /báo cáo/i }));
    expect(within(hub).getByTestId('artifacts-panel')).toBeInTheDocument();
    expect(within(hub).getByTestId('data-health')).toBeInTheDocument();

    // Switch to glossary
    fireEvent.click(within(hub).getByRole('tab', { name: /từ điển/i }));
    expect(within(hub).getByTestId('glossary-panel')).toBeInTheDocument();

    // Switch to briefings
    fireEvent.click(within(hub).getByRole('tab', { name: /briefings/i }));
    expect(within(hub).getByTestId('briefings-panel')).toBeInTheDocument();
  });

  it('calls onClose when X button is clicked', () => {
    render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    const hub = getHub();
    const closeBtn = within(hub).getByLabelText('Đóng');
    fireEvent.click(closeBtn);
    expect(onClose).toHaveBeenCalled();
  });

  it('calls onClose on Escape key', () => {
    render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('shows RAG upload section in setup tab when usage is available', () => {
    const { container } = render(
      <WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />,
    );
    // RAG upload section shows "Tài liệu RAG" heading
    const ragHeadings = container.querySelectorAll('h3');
    const ragTexts = Array.from(ragHeadings).map(h => h.textContent);
    expect(ragTexts.some(t => t?.includes('Tài liệu RAG'))).toBe(true);
  });
});
