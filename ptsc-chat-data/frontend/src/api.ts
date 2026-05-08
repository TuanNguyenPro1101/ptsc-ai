import { QueryResponse, ActionItem, QueryStreamEvent, LogsResponse, EvalRunResult, ChatSessionSummary, ChatSessionDetail, Message, HealthResponse } from './types';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8010/api').replace(/\/$/, '');
const DEFAULT_STREAM_TIMEOUT_MS = 90_000;
const STREAM_CHECKPOINT_MS = [30_000, 60_000] as const;

export interface StreamRequestHandle {
  response: Promise<QueryResponse>;
  cancel: () => void;
}

function getStreamTimeoutMs(): number {
  const value = Number(import.meta.env.VITE_STREAM_TIMEOUT_MS ?? DEFAULT_STREAM_TIMEOUT_MS);
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_STREAM_TIMEOUT_MS;
}

async function parseErrorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  if (body?.detail) return String(body.detail);
  return `Lỗi máy chủ (${res.status})`;
}

export async function checkHealth(signal?: AbortSignal): Promise<HealthResponse> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/health`, { signal });
  } catch {
    throw new Error('Không thể kết nối tới backend demo.');
  }

  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }

  return res.json();
}

function validateStreamEventOrder(event: QueryStreamEvent, seen: Record<string, boolean>): void {
  if (event.event === 'checkpoint' || event.event === 'error') return;
  if (seen.done) {
    throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
  }

  if (event.event === 'request_intent') {
    if (seen.request_intent || seen.message || seen.table || seen.insight || seen.charts) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
    return;
  }

  if (event.event === 'message') {
    if (!seen.request_intent || seen.table || seen.insight || seen.charts) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
    return;
  }

  if (event.event === 'table') {
    if (!seen.request_intent || seen.table || seen.insight || seen.charts) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
    return;
  }

  if (event.event === 'insight') {
    if (!seen.table || seen.insight || seen.charts) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
    return;
  }

  if (event.event === 'charts') {
    if (!seen.table || !seen.insight || seen.charts) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
    return;
  }

  if (event.event === 'done') {
    const directResponseDone = seen.request_intent && seen.message && !seen.table && !seen.insight && !seen.charts;
    const analyticsDone = seen.table && seen.insight && seen.charts;
    if (!(directResponseDone || analyticsDone)) {
      throw new Error('Luồng streaming backend không đúng thứ tự. Vui lòng chạy lại smoke test trước khi demo.');
    }
  }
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

export function askQuestionStream(
  question: string,
  sessionId: string,
  onEvent: (event: QueryStreamEvent) => void,
): StreamRequestHandle {
  const controller = new AbortController();
  const timeoutMs = getStreamTimeoutMs();
  let timeoutId = 0;
  let checkpointIds: number[] = [];
  let cancelledByUser = false;
  const seen: Record<string, boolean> = {
    request_intent: false,
    message: false,
    table: false,
    insight: false,
    charts: false,
    done: false,
  };

  const resetTimeout = () => {
    window.clearTimeout(timeoutId);
    timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  };

  const clearCheckpointTimers = () => {
    checkpointIds.forEach((id) => window.clearTimeout(id));
    checkpointIds = [];
  };

  const scheduleCheckpoints = () => {
    clearCheckpointTimers();
    checkpointIds = STREAM_CHECKPOINT_MS.filter((elapsedMs) => elapsedMs < timeoutMs).map((elapsedMs) =>
      window.setTimeout(() => {
        const remainingMs = Math.max(timeoutMs - elapsedMs, 0);
        onEvent({
          event: 'checkpoint',
          data: {
            elapsedMs,
            remainingMs,
            message: `Truy vấn vẫn đang chạy sau ${Math.round(elapsedMs / 1000)}s. Backend còn khoảng ${Math.round(remainingMs / 1000)}s trước khi timeout.`,
          },
        });
      }, elapsedMs)
    );
  };

  const response = (async (): Promise<QueryResponse> => {
    resetTimeout();
    scheduleCheckpoints();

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
      clearCheckpointTimers();
      if (error instanceof DOMException && error.name === 'AbortError') {
        if (cancelledByUser) {
          throw new Error('Đã hủy truy vấn hiện tại.');
        }
        throw new Error(`Truy vấn quá thời gian chờ (${Math.round(timeoutMs / 1000)}s). Vui lòng thử lại.`);
      }
      throw new Error('Không thể kết nối tới máy chủ. Vui lòng thử lại.');
    }

    if (!res.ok) {
      window.clearTimeout(timeoutId);
      clearCheckpointTimers();
      throw new Error(await parseErrorMessage(res));
    }

    if (!res.body) {
      window.clearTimeout(timeoutId);
      clearCheckpointTimers();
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
            validateStreamEventOrder(payload, seen);
            if (payload.event !== 'checkpoint' && payload.event !== 'error') {
              seen[payload.event] = true;
            }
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
        if (cancelledByUser) {
          throw new Error('Đã hủy truy vấn hiện tại.');
        }
        throw new Error(`Truy vấn quá thời gian chờ (${Math.round(timeoutMs / 1000)}s). Vui lòng thử lại.`);
      }
      throw error;
    } finally {
      window.clearTimeout(timeoutId);
      clearCheckpointTimers();
    }

    if (!finalResponse) {
      throw new Error('Không nhận được phản hồi hoàn tất từ máy chủ.');
    }
    return finalResponse;
  })();

  return {
    response,
    cancel: () => {
      cancelledByUser = true;
      controller.abort();
    },
  };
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
