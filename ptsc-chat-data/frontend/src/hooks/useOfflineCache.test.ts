import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { ChatSessionSummary, QueryResponse } from '../types';
import { clearOfflineSnapshots, useOfflineCache } from './useOfflineCache';

const result = { question: 'doanh thu?', rows: [{ a: 1 }] } as unknown as QueryResponse;
const sessions = [{ session_id: 's1', title: 'Phiên 1' }] as unknown as ChatSessionSummary[];

beforeEach(() => localStorage.clear());
afterEach(() => localStorage.clear());

describe('useOfflineCache', () => {
  it('round-trips a saved snapshot for the same scope', () => {
    const { result: hook } = renderHook(() => useOfflineCache('org_a'));
    hook.current.save(result, sessions);

    const snap = hook.current.load();
    expect(snap.result).toEqual(result);
    expect(snap.sessions).toEqual(sessions);
    expect(snap.snapshotAt).toBeInstanceOf(Date);
  });

  it('isolates snapshots between tenants — org B never reads org A', () => {
    const { result: hookA } = renderHook(() => useOfflineCache('org_a'));
    hookA.current.save(result, sessions);

    const { result: hookB } = renderHook(() => useOfflineCache('org_b'));
    const snapB = hookB.current.load();
    expect(snapB.result).toBeNull();
    expect(snapB.sessions).toEqual([]);
    expect(snapB.snapshotAt).toBeNull();
  });

  it('is a no-op when scope is empty (no workspace yet)', () => {
    const { result: hook } = renderHook(() => useOfflineCache(''));
    hook.current.save(result, sessions);
    expect(localStorage.length).toBe(0);
    expect(hook.current.load().result).toBeNull();
  });

  it('clearOfflineSnapshots wipes every tenant scope', () => {
    renderHook(() => useOfflineCache('org_a')).result.current.save(result, sessions);
    renderHook(() => useOfflineCache('org_b')).result.current.save(result, sessions);
    expect(localStorage.length).toBeGreaterThan(0);

    clearOfflineSnapshots();

    const keys = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i));
    expect(keys.some((k) => k?.startsWith('orca_snapshot'))).toBe(false);
  });

  it('clearOfflineSnapshots leaves unrelated keys intact', () => {
    localStorage.setItem('orca_org_id', 'org_a');
    renderHook(() => useOfflineCache('org_a')).result.current.save(result, sessions);

    clearOfflineSnapshots();

    expect(localStorage.getItem('orca_org_id')).toBe('org_a');
  });
});
