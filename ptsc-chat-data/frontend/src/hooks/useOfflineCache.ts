import { useCallback } from 'react';
import type { ChatSessionSummary, QueryResponse } from '../types';

const RESULT_PREFIX = 'orca_snapshot_result';
const SESSIONS_PREFIX = 'orca_snapshot_sessions';
const AT_PREFIX = 'orca_snapshot_at';
const SNAPSHOT_PREFIXES = [RESULT_PREFIX, SESSIONS_PREFIX, AT_PREFIX];

export interface OfflineSnapshot {
  result: QueryResponse | null;
  sessions: ChatSessionSummary[];
  snapshotAt: Date | null;
}

const EMPTY_SNAPSHOT: OfflineSnapshot = { result: null, sessions: [], snapshotAt: null };

function scopedKeys(scope: string) {
  return {
    result: `${RESULT_PREFIX}__${scope}`,
    sessions: `${SESSIONS_PREFIX}__${scope}`,
    at: `${AT_PREFIX}__${scope}`,
  };
}

function tryParse<T>(raw: string | null): T | null {
  if (!raw) return null;
  try { return JSON.parse(raw) as T; } catch { return null; }
}

/**
 * Remove every snapshot key across all tenant scopes. Call on sign-out to
 * prevent cross-tenant data leaking into the next user on a shared browser.
 */
export function clearOfflineSnapshots(): void {
  if (typeof localStorage === 'undefined') return;
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const k = localStorage.key(i);
      if (k && SNAPSHOT_PREFIXES.some((p) => k.startsWith(p))) toRemove.push(k);
    }
    toRemove.forEach((k) => localStorage.removeItem(k));
  } catch {
    // ignore storage failures
  }
}

/**
 * Read/write the offline snapshot for a single tenant. Keys are scoped by
 * `scope` (the org id) so one tenant can never read another's cached result.
 * When `scope` is empty (no workspace yet) the hook is a no-op.
 */
export function useOfflineCache(scope: string) {
  const normalizedScope = String(scope || '').trim();

  const save = useCallback((result: QueryResponse | null, sessions: ChatSessionSummary[]) => {
    if (!normalizedScope) return; // never persist without a tenant scope
    const keys = scopedKeys(normalizedScope);
    try {
      if (result) localStorage.setItem(keys.result, JSON.stringify(result));
      localStorage.setItem(keys.sessions, JSON.stringify(sessions));
      localStorage.setItem(keys.at, new Date().toISOString());
    } catch {
      // localStorage quota exceeded — silently skip
    }
  }, [normalizedScope]);

  const load = useCallback((): OfflineSnapshot => {
    if (!normalizedScope) return EMPTY_SNAPSHOT;
    const keys = scopedKeys(normalizedScope);
    try {
      const at = localStorage.getItem(keys.at);
      return {
        result: tryParse<QueryResponse>(localStorage.getItem(keys.result)),
        sessions: tryParse<ChatSessionSummary[]>(localStorage.getItem(keys.sessions)) ?? [],
        snapshotAt: at ? new Date(at) : null,
      };
    } catch {
      return EMPTY_SNAPSHOT;
    }
  }, [normalizedScope]);

  return { save, load };
}
