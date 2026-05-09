import { QueryResponse, ActionItem, QueryStreamEvent, LogsResponse, EvalRunResult, ChatSessionSummary, ChatSessionDetail, Message, FeedbackRating } from './types';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8010/api').replace(/\/$/, '');
const DEFAULT_STREAM_TIMEOUT_MS = 90_000;

function pilotHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  const user = String(import.meta.env.VITE_PTSC_USER || '').trim();
  const role = String(import.meta.env.VITE_PTSC_ROLE || '').trim();
  if (user) headers['X-PTSC-User'] = user;
  if (role) headers['X-PTSC-Role'] = role;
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
    res = await fetch(`${API_BASE}/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify({ question, session_id: sessionId })
    });
  } catch {
    throw new Error('Không thể kết nối tới máy chủ. Vui lòng thử lại.');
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
    res = await fetch(`${API_BASE}/query/stream`, {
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
    throw new Error('Không thể kết nối tới máy chủ. Vui lòng thử lại.');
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
    const res = await fetch(`${API_BASE}/suggestions`);
    if (!res.ok) return [];
    const data = await res.json();
    return data.suggestions || [];
  } catch {
      return [];
  }
}

export async function createTask(action: ActionItem): Promise<{task_id: string, message: string}> {
  const res = await fetch(`${API_BASE}/tasks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action })
  });
  if (!res.ok) throw new Error('Could not create task');
  return res.json();
}

export async function getLogs(limit = 30): Promise<LogsResponse> {
  const res = await fetch(`${API_BASE}/logs?limit=${encodeURIComponent(String(limit))}`);
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return res.json();
}

export async function runEvals(): Promise<EvalRunResult> {
  const res = await fetch(`${API_BASE}/evals/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return res.json();
}

export async function submitFeedback(queryId: string, rating: FeedbackRating, reason?: string): Promise<void> {
  const res = await fetch(`${API_BASE}/feedback`, {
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
    const res = await fetch(`${API_BASE}/sessions`);
    if (!res.ok) return [];
    const data = await res.json();
    return data.sessions || [];
  } catch {
    return [];
  }
}

export async function getSession(id: string): Promise<ChatSessionDetail> {
  const res = await fetch(`${API_BASE}/sessions/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function saveSession(payload: {
  id: string;
  title: string;
  first_question?: string;
  messages: Message[];
}): Promise<ChatSessionDetail> {
  const res = await fetch(`${API_BASE}/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function renameSessionApi(id: string, title: string): Promise<ChatSessionSummary> {
  const res = await fetch(`${API_BASE}/sessions/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function deleteSessionApi(id: string): Promise<void> {
  const res = await fetch(`${API_BASE}/sessions/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
  if (!res.ok && res.status !== 204) throw new Error(await parseErrorMessage(res));
}
