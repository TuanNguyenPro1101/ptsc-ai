import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { WorkspaceHub } from './WorkspaceHub';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

vi.mock('./SetupWizard', () => ({ SetupWizard: () => <div data-testid="setup-wizard">SetupWizard</div> }));
vi.mock('./ArtifactsPanel', () => ({ ArtifactsPanel: () => <div data-testid="artifacts-panel">ArtifactsPanel</div> }));
vi.mock('./OrgGlossaryPanel', () => ({ OrgGlossaryPanel: () => <div data-testid="glossary-panel">Glossary</div> }));
vi.mock('./BriefingsPanel', () => ({ BriefingsPanel: () => <div data-testid="briefings-panel">Briefings</div> }));
vi.mock('./DataHealthCard', () => ({ DataHealthCard: () => <div data-testid="data-health">Health</div> }));
vi.mock('../api', () => ({
  getOrgDocuments: vi.fn().mockResolvedValue([]),
  uploadOrgDocument: vi.fn().mockResolvedValue({ doc_id: '1', title: 'test.pdf', doc_type: 'pdf', chunks: 3 }),
  deleteOrgDocument: vi.fn().mockResolvedValue(undefined),
  listCurrentOrgMembers: vi.fn().mockResolvedValue([]),
  inviteCurrentOrgMember: vi.fn().mockResolvedValue({ invite_id: 'inv1' }),
}));

const baseOrg: OrgSummaryResponse = { org_id: 'org-1', org_name: 'Test Org', industry: 'heavy_industry', plan: 'growth', role: 'admin' };
const baseUsage: OrgUsageResponse = {
  org_id: 'org-1', plan: 'growth',
  limits: { monthly_query_limit: 1000, seat_limit: 10, rag_doc_limit: 20 },
  usage: { queries_this_month: 50, seats_used: 3, rag_docs_uploaded: 2, cache_hits_this_month: 10, estimated_cost_saved_usd: 0.5 },
  utilization: { queries_ratio: 0.05, seats_ratio: 0.3, rag_docs_ratio: 0.1 },
  near_limit_dimensions: [], upgrade_recommended: false, notes: [],
};

function getHub() { return screen.getAllByTestId('workspace-hub')[0]; }

describe('WorkspaceHub', () => {
  const onClose = vi.fn();
  const onRefresh = vi.fn();
  beforeEach(() => vi.clearAllMocks());

  it('does not render when open=false', () => {
    const { container } = render(<WorkspaceHub open={false} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    expect(container.innerHTML).toBe('');
  });

  it('shows 5 tabs for admin (desktop nav)', () => {
    render(<WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    const hub = getHub();
    const tabs = within(hub).getAllByRole('tab');
    // Desktop + mobile tabs both render, so filter unique labels
    const labels = [...new Set(tabs.map(t => t.textContent?.trim()))];
    expect(labels).toContain('Tổng quan');
    expect(labels).toContain('Dữ liệu & RAG');
    expect(labels).toContain('Thành viên');
    expect(labels).toContain('Từ điển');
    expect(labels).toContain('Báo cáo & Briefings');
  });

  it('shows 3 tabs for member', () => {
    const { container } = render(<WorkspaceHub open={true} onClose={onClose} isAdmin={false} org={{ ...baseOrg, role: 'member' }} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    const tabs = container.querySelectorAll('[role="tab"]');
    const labels = [...new Set(Array.from(tabs).map(t => t.textContent?.trim()))];
    expect(labels).toContain('Tổng quan');
    expect(labels).toContain('Thành viên');
    expect(labels).toContain('Báo cáo & Briefings');
    expect(labels).not.toContain('Dữ liệu & RAG');
    expect(labels).not.toContain('Từ điển');
  });

  it('default tab is overview showing org name', () => {
    render(<WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    const hub = getHub();
    expect(within(hub).getAllByText('Test Org')[0]).toBeInTheDocument();
  });

  it('calls onClose when X clicked', () => {
    render(<WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    fireEvent.click(screen.getAllByTestId('workspace-hub')[0].querySelector('[aria-label="Đóng"]')!);
    expect(onClose).toHaveBeenCalled();
  });

  it('calls onClose on Escape', () => {
    render(<WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('header shows template label', () => {
    render(<WorkspaceHub open={true} onClose={onClose} isAdmin={true} org={baseOrg} usage={baseUsage} onWorkspaceRefresh={onRefresh} />);
    const hub = getHub();
    expect(within(hub).getAllByText(/Công nghiệp nặng/).length).toBeGreaterThan(0);
  });
});
