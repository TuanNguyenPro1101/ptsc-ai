import { QueryResponse, ActionItem, QueryStreamEvent, LogsResponse, EvalRunResult, ChatSessionSummary, ChatSessionDetail, Message, FeedbackRating } from './types';

const CONFIGURED_API_BASE = String(import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '');
const DEFAULT_STREAM_TIMEOUT_MS = 90_000;

function unique(values: string[]): string[] {
  return Array.from(new Set(values.filter(Boolean)));
}

function apiBaseCandidates(): string[] {
  const candidates: string[] = ['/api'];
  if (CONFIGURED_API_BASE) candidates.push(CONFIGURED_API_BASE);

  if (typeof window !== 'undefined' && window.location) {
    const protocol = window.location.protocol || 'http:';
    const hostname = window.location.hostname || '127.0.0.1';
    candidates.push(`${protocol}//${hostname}:8010/api`);

    if (hostname === 'localhost') candidates.push(`${protocol}//127.0.0.1:8010/api`);
    if (hostname === '127.0.0.1') candidates.push(`${protocol}//localhost:8010/api`);
  }

  candidates.push('http://127.0.0.1:8010/api');
  candidates.push('http://localhost:8010/api');
  return unique(candidates.map((item) => item.replace(/\/$/, '')));
}

function connectionError(lastError?: unknown): Error {
  const detail = lastError instanceof Error && lastError.message ? ` (${lastError.message})` : '';
  return new Error(`Không thể kết nối tới máy chủ API. Đã thử: ${apiBaseCandidates().join(', ')}${detail}`);
}

async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  let lastError: unknown = null;

  for (const base of apiBaseCandidates()) {
    try {
      return await fetch(`${base}${normalizedPath}`, init);
    } catch (error) {
      lastError = error;
    }
  }

  throw connectionError(lastError);
}

function pilotHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  const user = String(import.meta.env.VITE_PTSC_USER || '').trim();
  const role = String(import.meta.env.VITE_PTSC_ROLE || '').trim();
  const department = String(import.meta.env.VITE_PTSC_DEPARTMENT || '').trim();
  const key = String(import.meta.env.VITE_PTSC_KEY || '').trim();
  if (key) headers['X-PTSC-Key'] = key;
  if (user) headers['X-PTSC-User'] = user;
  if (role) headers['X-PTSC-Role'] = role;
  if (department) headers['X-PTSC-Department'] = department;
  return headers;
}

function getStreamTimeoutMs(): number {
  const value = Number(import.meta.env.VITE_STREAM_TIMEOUT_MS ?? DEFAULT_STREAM_TIMEOUT_MS);
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_STREAM_TIMEOUT_MS;
}

async function parseErrorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  if (body?.detail) {
    if (typeof body.detail === 'object' && body.detail?.detail) {
      const labels = Array.isArray(body.detail.options)
        ? body.detail.options.map((item: any) => item?.label).filter(Boolean).join(', ')
        : '';
      return labels ? `${body.detail.detail}: ${labels}` : String(body.detail.detail);
    }
    return String(body.detail);
  }
  return `Lỗi máy chủ (${res.status})`;
}

export async function askQuestion(question: string, sessionId: string): Promise<QueryResponse> {
  let res: Response;
  try {
    res = await apiFetch('/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify({ question, session_id: sessionId })
    });
  } catch (error) {
    throw error instanceof Error ? error : connectionError(error);
  }

  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }

  return res.json();
}

export async function askQuestionStream(
  question: string,
  sessionId: string,
  onEvent: (event: QueryStreamEvent) => void,
): Promise<QueryResponse> {
  const controller = new AbortController();
  const timeoutMs = getStreamTimeoutMs();
  let timeoutId = 0;

  const resetTimeout = () => {
    window.clearTimeout(timeoutId);
    timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  };

  resetTimeout();

  let res: Response;
  try {
    res = await apiFetch('/query/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify({ question, session_id: sessionId }),
      signal: controller.signal,
    });
  } catch (error) {
    window.clearTimeout(timeoutId);
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error(`Truy vấn quá thời gian chờ (${Math.round(timeoutMs / 1000)}s). Vui lòng thử lại.`);
    }
    throw error instanceof Error ? error : connectionError(error);
  }

  if (!res.ok) {
    window.clearTimeout(timeoutId);
    throw new Error(await parseErrorMessage(res));
  }

  if (!res.body) {
    window.clearTimeout(timeoutId);
    throw new Error('Máy chủ không hỗ trợ streaming response.');
  }

  const decoder = new TextDecoder('utf-8');
  const reader = res.body.getReader();
  let buffer = '';
  let finalResponse: QueryResponse | null = null;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      resetTimeout();
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() || '';

      for (const chunk of chunks) {
        const dataLine = chunk
          .split('\n')
          .map((line) => line.trim())
          .find((line) => line.startsWith('data: '));
        if (!dataLine) continue;

        try {
          const payload = JSON.parse(dataLine.slice(6)) as QueryStreamEvent;
          onEvent(payload);

          if (payload.event === 'error') {
            throw new Error(payload.data.detail || 'Có lỗi xảy ra khi xử lý streaming.');
          }
          if (payload.event === 'done' && payload.data?.response) {
            finalResponse = payload.data.response;
          }
        } catch (error) {
          if (error instanceof Error) {
            throw error;
          }
        }
      }
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error(`Truy vấn quá thời gian chờ (${Math.round(timeoutMs / 1000)}s). Vui lòng thử lại.`);
    }
    throw error;
  } finally {
    window.clearTimeout(timeoutId);
  }

  if (!finalResponse) {
    throw new Error('Không nhận được phản hồi hoàn tất từ máy chủ.');
  }
  return finalResponse;
}

export async function getSuggestions(): Promise<string[]> {
  try {
    const res = await apiFetch('/suggestions', { headers: pilotHeaders() });
    if (!res.ok) return [];
    const data = await res.json();
    return data.suggestions || [];
  } catch {
      return [];
  }
}

export async function createTask(action: ActionItem): Promise<{task_id: string, message: string}> {
  const res = await apiFetch('/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ action })
  });
  if (!res.ok) throw new Error('Could not create task');
  return res.json();
}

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

export async function submitFeedback(queryId: string, rating: FeedbackRating, reason?: string): Promise<void> {
  const res = await apiFetch('/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ query_id: queryId, rating, reason }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
}

export async function listSessions(): Promise<ChatSessionSummary[]> {
  try {
    const res = await apiFetch('/sessions', { headers: pilotHeaders() });
    if (!res.ok) return [];
    const data = await res.json();
    return data.sessions || [];
  } catch {
    return [];
  }
}

export async function getSession(id: string): Promise<ChatSessionDetail> {
  const res = await apiFetch(`/sessions/${encodeURIComponent(id)}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function saveSession(payload: {
  id: string;
  title: string;
  first_question?: string;
  messages: Message[];
}): Promise<ChatSessionDetail> {
  const res = await apiFetch('/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function renameSessionApi(id: string, title: string): Promise<ChatSessionSummary> {
  const res = await apiFetch(`/sessions/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function deleteSessionApi(id: string): Promise<void> {
  const res = await apiFetch(`/sessions/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
  if (!res.ok && res.status !== 204) throw new Error(await parseErrorMessage(res));
}
