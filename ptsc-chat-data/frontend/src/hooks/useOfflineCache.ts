import { useCallback } from 'react';
import type { ChatSessionSummary, QueryResponse } from '../types';

const RESULT_KEY = 'orca_snapshot_result';
const SESSIONS_KEY = 'orca_snapshot_sessions';
const AT_KEY = 'orca_snapshot_at';

export interface OfflineSnapshot {
  result: QueryResponse | null;
  sessions: ChatSessionSummary[];
  snapshotAt: Date | null;
}

function tryParse<T>(raw: string | null): T | null {
  if (!raw) return null;
  try { return JSON.parse(raw) as T; } catch { return null; }
}

export function useOfflineCache() {
  const save = useCallback((result: QueryResponse | null, sessions: ChatSessionSummary[]) => {
    try {
      if (result) localStorage.setItem(RESULT_KEY, JSON.stringify(result));
      localStorage.setItem(SESSIONS_KEY, JSON.stringify(sessions));
      localStorage.setItem(AT_KEY, new Date().toISOString());
    } catch {
      // localStorage quota exceeded — silently skip
    }
  }, []);

  const load = useCallback((): OfflineSnapshot => {
    try {
      const at = localStorage.getItem(AT_KEY);
      return {
        result: tryParse<QueryResponse>(localStorage.getItem(RESULT_KEY)),
        sessions: tryParse<ChatSessionSummary[]>(localStorage.getItem(SESSIONS_KEY)) ?? [],
        snapshotAt: at ? new Date(at) : null,
      };
    } catch {
      return { result: null, sessions: [], snapshotAt: null };
    }
  }, []);

  return { save, load };
}
