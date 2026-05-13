import type { EvalRunResult, LogsResponse } from './types';
import { apiFetch, parseErrorMessage, pilotHeaders } from './api';

export async function getLogs(limit = 30): Promise<LogsResponse> {
  const res = await apiFetch(`/logs?limit=${encodeURIComponent(String(limit))}`, { headers: pilotHeaders() });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return res.json();
}

export async function runEvals(): Promise<EvalRunResult> {
  const res = await apiFetch('/evals/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return res.json();
}
