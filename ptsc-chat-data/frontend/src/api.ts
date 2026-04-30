import { QueryResponse, ActionItem, QueryStreamEvent, LogsResponse, EvalRunResult } from './types';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api').replace(/\/$/, '');
const DEFAULT_STREAM_TIMEOUT_MS = 90_000;

function getStreamTimeoutMs(): number {
  const value = Number(import.meta.env.VITE_STREAM_TIMEOUT_MS ?? DEFAULT_STREAM_TIMEOUT_MS);
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_STREAM_TIMEOUT_MS;
}

async function parseErrorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  if (body?.detail) return String(body.detail);
  return `Lỗi máy chủ (${res.status})`;
}

export async function askQuestion(question: string, sessionId: string): Promise<QueryResponse> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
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
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  let res: Response;
  try {
    res = await fetch(`${API_BASE}/query/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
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
