import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Simulate a configured Supabase environment with a refreshable session.
const { refreshAccessToken } = vi.hoisted(() => ({
  refreshAccessToken: vi.fn<() => Promise<string | null>>(),
}));
vi.mock('./lib/supabase', () => ({
  isSupabaseConfigured: true,
  getAccessToken: () => 'stale-token',
  refreshAccessToken,
}));

import { getCurrentOrgUsage } from './api';

const usageBody = {
  org_id: 'org_a',
  plan: 'trial',
  billing_status: 'trialing',
  trial_ends_at: null,
  limits: { monthly_query_limit: 500, seat_limit: 3, rag_doc_limit: 250 },
  usage: { queries_this_month: 1, seats_used: 1, rag_docs_uploaded: 0, cache_hits_this_month: 0, estimated_cost_saved_usd: 0 },
  utilization: { queries_ratio: 0, seats_ratio: 0, rag_docs_ratio: 0 },
  near_limit_dimensions: [],
  upgrade_recommended: false,
  notes: [],
};

function authHeader(call: unknown): string | null {
  const init = (call as [string, RequestInit])[1];
  return new Headers(init?.headers as HeadersInit | undefined).get('Authorization');
}

describe('apiFetch — expired-JWT refresh + retry', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    refreshAccessToken.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('refreshes the token and retries once on a 401, succeeding on retry', async () => {
    fetchMock
      .mockResolvedValueOnce({ ok: false, status: 401, json: async () => ({ detail: 'Signature has expired' }) } as Response)
      .mockResolvedValueOnce({ ok: true, json: async () => usageBody } as Response);
    refreshAccessToken.mockResolvedValue('fresh-token');

    const usage = await getCurrentOrgUsage();

    expect(refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    // Retry must carry the refreshed bearer token, not the stale one.
    expect(authHeader(fetchMock.mock.calls[1])).toBe('Bearer fresh-token');
    expect(usage.org_id).toBe('org_a');
  });

  it('does not retry when the refresh fails (dead refresh token)', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 401, json: async () => ({ detail: 'Signature has expired' }) } as Response);
    refreshAccessToken.mockResolvedValue(null);

    await expect(getCurrentOrgUsage()).rejects.toThrow('Signature has expired');
    expect(refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(1); // no retry
  });

  it('does not refresh on a non-401 error', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 500, json: async () => ({ detail: 'boom' }) } as Response);

    await expect(getCurrentOrgUsage()).rejects.toThrow('boom');
    expect(refreshAccessToken).not.toHaveBeenCalled();
  });
});
