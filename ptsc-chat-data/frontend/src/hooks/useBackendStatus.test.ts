import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useBackendStatus } from './useBackendStatus';

const okResponse = { ok: true } as Response;

afterEach(() => {
  vi.restoreAllMocks();
});

describe('useBackendStatus', () => {
  it('does not flip offline on a single transient failure', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new Error('network'));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useBackendStatus());
    // Initial mount triggers one check → 1 failure, still under threshold.
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(result.current.isOffline).toBe(false);
  });

  it('flips offline only after consecutive failures reach the threshold', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new Error('network'));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useBackendStatus());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1)); // failure #1
    expect(result.current.isOffline).toBe(false);

    await act(async () => { await result.current.recheck(); }); // failure #2
    expect(result.current.isOffline).toBe(true);
  });

  it('clears offline and resets the failure count on a healthy poll', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new Error('network'))
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValue(okResponse);
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useBackendStatus());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1)); // fail #1
    await act(async () => { await result.current.recheck(); }); // fail #2 → offline
    expect(result.current.isOffline).toBe(true);

    await act(async () => { await result.current.recheck(); }); // healthy → online
    await waitFor(() => expect(result.current.isOffline).toBe(false));
    expect(result.current.lastOnlineAt).toBeInstanceOf(Date);
  });
});
