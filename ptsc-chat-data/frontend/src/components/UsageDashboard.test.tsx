import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { UsageDashboard } from './UsageDashboard';
import type { OrgSummaryResponse, OrgUsageResponse } from '../types';

const org: OrgSummaryResponse = {
  org_id: 'org_demo',
  org_name: 'Demo Org',
  industry: 'heavy_industry',
  plan: 'trial',
  role: 'trial',
  billing_status: 'trialing',
};

const usage: OrgUsageResponse = {
  org_id: 'org_demo',
  plan: 'trial',
  billing_status: 'trialing',
  limits: {
    monthly_query_limit: 50,
    rag_doc_limit: 0,
    seat_limit: 1,
  },
  usage: {
    queries_this_month: 15,
    rag_docs_uploaded: 0,
    seats_used: 1,
    cache_hits_this_month: 0,
    estimated_cost_saved_usd: 0,
  },
  utilization: {
    queries_ratio: 0.3,
    rag_docs_ratio: 0,
    seats_ratio: 1,
  },
  near_limit_dimensions: [],
  upgrade_recommended: false,
  notes: [],
};

describe('UsageDashboard', () => {
  afterEach(() => {
    cleanup();
  });

  it('frames savings as analysis time and business value instead of cache cost', () => {
    render(<UsageDashboard usage={usage} org={org} embedded />);

    expect(screen.getByText(/Dựa trên/i)).toBeDefined();
    expect(screen.getAllByText('15').length).toBeGreaterThan(0);
    expect(screen.getByText(/Đã tiết kiệm 7,5 giờ ~ \$188/i)).toBeDefined();
    expect(screen.queryByText(/Tiết kiệm chi phí cache/i)).toBeNull();
    expect(screen.queryByText(/Cache hits tháng này/i)).toBeNull();
  });
});
