import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';

vi.mock('../api', () => ({
  listArtifacts: vi.fn(),
  getArtifact: vi.fn(),
  archiveArtifact: vi.fn(),
  listArtifactSeries: vi.fn(),
  getArtifactSeries: vi.fn(),
  createArtifactSeries: vi.fn(),
  updateArtifactSeries: vi.fn(),
  previewArtifactSeries: vi.fn(),
  getArtifactExportUrl: (id: string) => `/api/artifacts/${id}/export`,
}));

import { listArtifacts, getArtifact, listArtifactSeries, getArtifactSeries, previewArtifactSeries } from '../api';
import { ArtifactsPanel } from './ArtifactsPanel';

const mockList = listArtifacts as unknown as ReturnType<typeof vi.fn>;
const mockGet = getArtifact as unknown as ReturnType<typeof vi.fn>;
const mockListSeries = listArtifactSeries as unknown as ReturnType<typeof vi.fn>;
const mockGetSeries = getArtifactSeries as unknown as ReturnType<typeof vi.fn>;
const mockPreviewSeries = previewArtifactSeries as unknown as ReturnType<typeof vi.fn>;
const baseOrg = { org_id: 'org-1', org_name: 'Test Org', industry: 'heavy_industry', plan: 'growth', role: 'admin' } as const;

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ArtifactsPanel', () => {
  it('renders empty state with helpful message', async () => {
    mockList.mockResolvedValue({ artifacts: [], count: 0 });
    render(<ArtifactsPanel org={baseOrg} />);
    await waitFor(() => {
      expect(screen.getByText(/Chưa có báo cáo/)).toBeInTheDocument();
    });
  });

  it('renders artifact list with type badges', async () => {
    mockList.mockResolvedValue({
      artifacts: [
        { id: '1', type: 'investigation', title: 'Revenue Q1', status: 'saved', summary: 'Test', created_by: 'ORCA', created_at: '2024-01-01T00:00:00Z' },
        { id: '2', type: 'data_health', title: 'Scan Jan', status: 'saved', summary: null, created_by: 'ORCA', created_at: '2024-01-02T00:00:00Z' },
      ],
      count: 2,
    });
    render(<ArtifactsPanel org={baseOrg} />);
    await waitFor(() => {
      expect(screen.getByText('Revenue Q1')).toBeInTheDocument();
      expect(screen.getByText('Scan Jan')).toBeInTheDocument();
      // Type labels appear in both filter buttons and badges
      expect(screen.getAllByText('Điều tra').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Sức khỏe dữ liệu').length).toBeGreaterThanOrEqual(1);
    });
  });

  it('navigates to detail view on click', async () => {
    mockList.mockResolvedValue({
      artifacts: [{ id: '1', type: 'investigation', title: 'Test Report', status: 'saved', summary: '', created_by: 'ORCA', created_at: '2024-01-01T00:00:00Z' }],
      count: 1,
    });
    mockGet.mockResolvedValue({
      id: '1', type: 'investigation', title: 'Test Report', status: 'saved',
      summary: 'Summary here', created_by: 'ORCA', created_at: '2024-01-01T00:00:00Z',
      content: { variance: 10 }, evidence: [{ source_type: 'sql', source_ref: '', citation: 'SQL evidence', confidence: 0.9 }],
      lineage: { query_id: 'q1', semantic_version: 'v1', dataset_version: 'd1', cache_key: 'c1', prompt_version: 'p1' },
    });
    render(<ArtifactsPanel org={baseOrg} />);
    await waitFor(() => screen.getByText('Test Report'));
    fireEvent.click(screen.getByText('Test Report'));
    await waitFor(() => {
      expect(screen.getByText('← Quay lại')).toBeInTheDocument();
      expect(screen.getByText('Bằng chứng')).toBeInTheDocument();
      expect(screen.getByText('SQL evidence')).toBeInTheDocument();
    });
  });

  it('shows error state with retry button', async () => {
    mockList.mockRejectedValue(new Error('Network error'));
    render(<ArtifactsPanel org={baseOrg} />);
    await waitFor(() => {
      expect(screen.getByText(/Network error/)).toBeInTheDocument();
      expect(screen.getByText('Thử lại')).toBeInTheDocument();
    });
  });

  it('renders recurring series mode with degraded preview badge', async () => {
    mockListSeries.mockResolvedValue({
      series: [
        {
          id: 'ser_1',
          tenant_id: 'org-1',
          kind: 'board_pack',
          title: 'Board pack hàng tháng',
          frequency: 'monthly',
          enabled: true,
          owner_user_id: 'owner@example.com',
          config: {},
          created_at: '2026-07-01T00:00:00Z',
          updated_at: '2026-07-01T00:00:00Z',
        },
      ],
      count: 1,
    });
    mockGetSeries.mockResolvedValue({
      series: {
        id: 'ser_1',
        tenant_id: 'org-1',
        kind: 'board_pack',
        title: 'Board pack hàng tháng',
        frequency: 'monthly',
        enabled: true,
        owner_user_id: 'owner@example.com',
        config: {},
        created_at: '2026-07-01T00:00:00Z',
        updated_at: '2026-07-01T00:00:00Z',
      },
      runs: [
        {
          id: 'run_1',
          series_id: 'ser_1',
          tenant_id: 'org-1',
          period_key: '2026-07',
          artifact_id: 'art_1',
          status: 'degraded',
          data_as_of: '2026-07-01T00:00:00+00:00',
          batch_id: 'batch-1',
          error: 'missing_rows:sales_revenue',
          created_at: '2026-07-01T00:00:00Z',
        },
      ],
    });
    mockPreviewSeries.mockResolvedValue({
      series: {
        id: 'ser_1',
        tenant_id: 'org-1',
        kind: 'board_pack',
        title: 'Board pack hàng tháng',
        frequency: 'monthly',
        enabled: true,
        owner_user_id: 'owner@example.com',
        config: {},
        created_at: '2026-07-01T00:00:00Z',
        updated_at: '2026-07-01T00:00:00Z',
      },
      period_key: '2026-07',
      preview: true,
      reused: false,
      run: null,
      artifact: {
        id: '',
        type: 'board_pack',
        title: 'Board pack hàng tháng · 2026-07',
        status: 'degraded',
        summary: 'missing_rows:sales_revenue',
        created_by: 'agent',
        created_at: '',
        content: {},
        evidence: [],
        lineage: { query_id: '', semantic_version: '', dataset_version: 'heavy_industry', cache_key: '', prompt_version: 'v1' },
      },
      status: 'degraded',
      data_as_of: null,
      batch_id: 'batch-1',
      error: 'missing_rows:sales_revenue',
    });

    render(<ArtifactsPanel org={baseOrg} mode="series" />);

    expect(await screen.findByText('Board pack hàng tháng')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByTestId('series-preview-card')).toBeInTheDocument();
    expect(screen.getAllByText(/Held \/ degraded/).length).toBeGreaterThan(0);
  });
});
