import { useCallback, useEffect, useRef, useState } from 'react';

const API_BASE = String(import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '') || '/api';
const HEALTH_URL = `${API_BASE}/health`;
const POLL_INTERVAL_MS = 30_000;
const TIMEOUT_MS = 8_000;
/** Consecutive failed polls before we declare the backend offline. Guards
 * against a single transient blip locking the whole UI for up to 30s. */
const FAILURE_THRESHOLD = 2;

export interface BackendStatus {
  isOffline: boolean;
  /** True while a health check is in flight (drives the retry spinner). */
  isChecking: boolean;
  lastOnlineAt: Date | null;
  /** Call to immediately recheck (e.g. after user clicks "retry") */
  recheck: () => void;
}

export function useBackendStatus(): BackendStatus {
  const [isOffline, setIsOffline] = useState(false);
  const [isChecking, setIsChecking] = useState(false);
  const [lastOnlineAt, setLastOnlineAt] = useState<Date | null>(null);
  const failureCount = useRef(0);

  const check = useCallback(async () => {
    setIsChecking(true);
    try {
      const signal = AbortSignal.timeout ? AbortSignal.timeout(TIMEOUT_MS) : undefined;
      const r = await fetch(HEALTH_URL, { cache: 'no-store', signal });
      if (r.ok) {
        failureCount.current = 0;
        setIsOffline(false);
        setLastOnlineAt(new Date());
      } else {
        failureCount.current += 1;
        if (failureCount.current >= FAILURE_THRESHOLD) setIsOffline(true);
      }
    } catch {
      failureCount.current += 1;
      if (failureCount.current >= FAILURE_THRESHOLD) setIsOffline(true);
    } finally {
      setIsChecking(false);
    }
  }, []);

  useEffect(() => {
    check();
    const id = setInterval(check, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [check]);

  return { isOffline, isChecking, lastOnlineAt, recheck: check };
}
