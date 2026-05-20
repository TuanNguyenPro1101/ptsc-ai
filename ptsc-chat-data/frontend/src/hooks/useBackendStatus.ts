import { useCallback, useEffect, useState } from 'react';

const API_BASE = String(import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '') || '/api';
const HEALTH_URL = `${API_BASE}/health`;
const POLL_INTERVAL_MS = 30_000;
const TIMEOUT_MS = 8_000;

export interface BackendStatus {
  isOffline: boolean;
  lastOnlineAt: Date | null;
  /** Call to immediately recheck (e.g. after user clicks "retry") */
  recheck: () => void;
}

export function useBackendStatus(): BackendStatus {
  const [isOffline, setIsOffline] = useState(false);
  const [lastOnlineAt, setLastOnlineAt] = useState<Date | null>(null);

  const check = useCallback(async () => {
    try {
      const signal = AbortSignal.timeout ? AbortSignal.timeout(TIMEOUT_MS) : undefined;
      const r = await fetch(HEALTH_URL, { cache: 'no-store', signal });
      if (r.ok) {
        setIsOffline(false);
        setLastOnlineAt(new Date());
      } else {
        setIsOffline(true);
      }
    } catch {
      setIsOffline(true);
    }
  }, []);

  useEffect(() => {
    check();
    const id = setInterval(check, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [check]);

  return { isOffline, lastOnlineAt, recheck: check };
}
