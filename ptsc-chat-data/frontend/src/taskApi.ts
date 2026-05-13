import type { ActionItem } from './types';
import { apiFetch, pilotHeaders } from './api';

export async function createTask(action: ActionItem): Promise<{task_id: string, message: string}> {
  const res = await apiFetch('/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ action }),
  });
  if (!res.ok) throw new Error('Could not create task');
  return res.json();
}
