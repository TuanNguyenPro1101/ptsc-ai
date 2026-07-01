import { getAccessToken, isSupabaseConfigured, refreshAccessToken } from './lib/supabase';
import { clearOfflineSnapshots } from './hooks/useOfflineCache';
import {
  QueryResponse,
  QueryStreamEvent,
  ChatSessionSummary,
  ChatSessionDetail,
  Message,
  ChartDrillRequest,
  ChartDrillResponse,
  FeedbackRating,
  WebSearchMode,
  TemplateCatalogEntry,
  OrgFeatureSettingsResponse,
  OrgSummaryResponse,
  OrgReadinessResponse,
  OrgMemberInviteResponse,
  OrgUsageResponse,
  OrgTemplateApplyResponse,
  OrgSetupStateResponse,
  OrgMemberRecord,
  BriefingListResponse,
  BriefingSchedule,
  DataImportPreviewResponse,
  DataImportCommitResponse,
  OrgDefinitionsResponse,
  BillingPriceSelectionResponse,
  BillingCheckoutSessionResponse,
  BillingPortalSessionResponse,
  OrgActivationResponse,
  PendingInviteAcceptResponse,
  PendingInviteDetail,
} from './types';
import { PUBLIC_DEMO_MODE } from './publicDemo';

const CONFIGURED_API_BASE = String(import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '');
const DEFAULT_API_TIMEOUT_MS = 20_000;
const DEFAULT_STREAM_TIMEOUT_MS = 90_000;
const IMPORT_PREVIEW_TIMEOUT_MS = 60_000;
const IMPORT_AI_MAP_TIMEOUT_MS = 90_000;
const IMPORT_COMMIT_TIMEOUT_MS = 60_000;
const ORG_ID_STORAGE_KEY = 'orca_org_id';
const ORG_ROLE_STORAGE_KEY = 'orca_org_role';
const WINDOWS_1252_REVERSE_MAP = new Map<string, number>([
  ['€', 0x80], ['‚', 0x82], ['ƒ', 0x83], ['„', 0x84], ['…', 0x85], ['†', 0x86], ['‡', 0x87],
  ['ˆ', 0x88], ['‰', 0x89], ['Š', 0x8a], ['‹', 0x8b], ['Œ', 0x8c], ['Ž', 0x8e], ['‘', 0x91],
  ['’', 0x92], ['“', 0x93], ['”', 0x94], ['•', 0x95], ['–', 0x96], ['—', 0x97], ['˜', 0x98],
  ['™', 0x99], ['š', 0x9a], ['›', 0x9b], ['œ', 0x9c], ['ž', 0x9e], ['Ÿ', 0x9f],
]);
const MOJIBAKE_TOKEN_PATTERN = /(?:[ÃÂÄÅÆ]|áº|á»|â€|â€™|â€œ|â€)/;

function unique(values: string[]): string[] {
  return Array.from(new Set(values.filter(Boolean)));
}

function isLocalHostname(hostname: string): boolean {
  const normalized = String(hostname || '').trim().toLowerCase();
  return normalized === 'localhost' || normalized === '127.0.0.1' || normalized === '::1';
}

function isLocalApiBase(base: string): boolean {
  try {
    const parsed = new URL(base);
    return isLocalHostname(parsed.hostname);
  } catch {
    return false;
  }
}

function shouldUseConfiguredApiBase(locationLike: ApiLocationLike | null): boolean {
  if (!CONFIGURED_API_BASE) return false;
  if (!locationLike) return true;
  if (!isLocalApiBase(CONFIGURED_API_BASE)) return true;
  return isLocalHostname(locationLike.hostname);
}

function appendLocalApiCandidates(candidates: string[], protocol: string, hostname: string): void {
  if (!isLocalHostname(hostname)) return;
  candidates.push(`${protocol}//${hostname}:8000/api`);
  candidates.push(`${protocol}//${hostname}:8010/api`);

  if (hostname === 'localhost' || hostname === '::1') {
    candidates.push(`${protocol}//127.0.0.1:8000/api`);
    candidates.push(`${protocol}//127.0.0.1:8010/api`);
  }
  if (hostname === '127.0.0.1') {
    candidates.push(`${protocol}//localhost:8000/api`);
    candidates.push(`${protocol}//localhost:8010/api`);
  }
}

type ApiLocationLike = Pick<Location, 'protocol' | 'hostname'>;

function apiBaseCandidates(locationOverride?: ApiLocationLike): string[] {
  const candidates: string[] = [];
  const locationLike = locationOverride || (typeof window !== 'undefined' ? window.location : null);
  if (shouldUseConfiguredApiBase(locationLike)) candidates.push(CONFIGURED_API_BASE);
  candidates.push('/api');

  if (locationLike) {
    const protocol = locationLike.protocol || 'http:';
    const hostname = locationLike.hostname || '127.0.0.1';
    appendLocalApiCandidates(candidates, protocol, hostname);
  }
  return unique(candidates.map((item) => item.replace(/\/$/, '')));
}

function absoluteApiBaseCandidates(locationOverride?: ApiLocationLike): string[] {
  const candidates: string[] = [];
  const locationLike = locationOverride || (typeof window !== 'undefined' ? window.location : null);
  if (/^https?:\/\//i.test(CONFIGURED_API_BASE) && shouldUseConfiguredApiBase(locationLike)) {
    candidates.push(CONFIGURED_API_BASE);
  }

  if (locationLike) {
    const protocol = locationLike.protocol || 'http:';
    const hostname = locationLike.hostname || '127.0.0.1';
    appendLocalApiCandidates(candidates, protocol, hostname);
  }
  return unique(candidates.map((item) => item.replace(/\/$/, '')));
}

function connectionError(lastError?: unknown): Error {
  const detail = lastError instanceof Error && lastError.message ? ` (${lastError.message})` : '';
  return new Error(`Không thể kết nối tới máy chủ API. Đã thử: ${apiBaseCandidates().join(', ')}${detail}`);
}

function readStoredValue(key: string): string {
  if (typeof window === 'undefined') return '';
  try {
    return String(window.localStorage.getItem(key) || '').trim();
  } catch {
    return '';
  }
}

export function getStoredWorkspaceOrgId(): string {
  return readStoredValue(ORG_ID_STORAGE_KEY);
}

export function buildAbsoluteApiUrl(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${absoluteApiBaseCandidates()[0]}${normalizedPath}`;
}

export function persistWorkspaceIdentity(payload: Pick<OrgSummaryResponse, 'org_id' | 'role'>): void {
  if (typeof window === 'undefined') return;
  try {
    const orgId = String(payload.org_id || '').trim();
    const role = String(payload.role || '').trim();
    if (orgId) {
      window.localStorage.setItem(ORG_ID_STORAGE_KEY, orgId);
    } else {
      window.localStorage.removeItem(ORG_ID_STORAGE_KEY);
    }
    if (role) {
      window.localStorage.setItem(ORG_ROLE_STORAGE_KEY, role);
    } else {
      window.localStorage.removeItem(ORG_ROLE_STORAGE_KEY);
    }
  } catch {
    // ignore storage failures
  }
}

export function clearWorkspaceIdentity(): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(ORG_ID_STORAGE_KEY);
    window.localStorage.removeItem(ORG_ROLE_STORAGE_KEY);
    clearOfflineSnapshots();
  } catch {
    // ignore storage failures
  }
}

function withBearer(init: RequestInit, token: string): RequestInit {
  const headers = new Headers(init.headers as HeadersInit | undefined);
  headers.set('Authorization', `Bearer ${token}`);
  return { ...init, headers };
}

type ApiFetchInit = RequestInit & { timeoutMs?: number };

async function apiFetch(path: string, init?: ApiFetchInit): Promise<Response> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const { timeoutMs, ...requestInit } = init ?? {};
  const resolvedTimeoutMs = typeof timeoutMs === 'number' && timeoutMs > 0 ? timeoutMs : DEFAULT_API_TIMEOUT_MS;
  // Default 20 s budget across all candidates — prevents indefinite hang on Railway cold
  // starts (which can hold an open TCP connection for 30-60 s with no HTTP response).
  const timeoutSignal = !requestInit.signal && AbortSignal.timeout
    ? AbortSignal.timeout(resolvedTimeoutMs)
    : undefined;
  const fetchInit: RequestInit = timeoutSignal ? { ...requestInit, signal: timeoutSignal } : requestInit;

  const attempt = async (reqInit: RequestInit): Promise<Response> => {
    let lastError: unknown = null;
    for (const base of apiBaseCandidates()) {
      try {
        return await fetch(`${base}${normalizedPath}`, reqInit);
      } catch (error) {
        lastError = error;
      }
    }
    throw connectionError(lastError);
  };

  const response = await attempt(fetchInit);

  // Transparent recovery from an expired Supabase access token: refresh the
  // session once and retry with a fresh bearer token. Covers the window where
  // the cached token expired (e.g. tab idle > 1h) before gotrue's background
  // auto-refresh ran. A non-token 401 simply 401s again after the retry.
  if (response.status === 401 && isSupabaseConfigured) {
    const fresh = await refreshAccessToken();
    if (fresh) {
      return attempt(withBearer(fetchInit, fresh));
    }
  }

  return response;
}

function pilotHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  const user = String(import.meta.env.VITE_APP_USER || '').trim();
  const role = String(import.meta.env.VITE_APP_ROLE || '').trim() || readStoredValue(ORG_ROLE_STORAGE_KEY);
  const department = String(import.meta.env.VITE_APP_DEPARTMENT || '').trim();
  const orgId = String(import.meta.env.VITE_APP_ORG_ID || '').trim() || readStoredValue(ORG_ID_STORAGE_KEY);
  if (user) headers['X-App-User'] = user;
  if (role) headers['X-App-Role'] = role;
  if (department) headers['X-App-Department'] = department;
  if (orgId) headers['X-App-Org-Id'] = orgId;
  const supabaseToken = isSupabaseConfigured ? getAccessToken() : null;
  if (supabaseToken) headers.Authorization = `Bearer ${supabaseToken}`;
  return headers;
}

function buildLocalSessionDetail(payload: {
  id: string;
  title: string;
  first_question?: string;
  messages: Message[];
}): ChatSessionDetail {
  const timestamp = new Date().toISOString();
  return {
    id: payload.id,
    title: payload.title,
    first_question: payload.first_question || null,
    created_at: timestamp,
    updated_at: timestamp,
    message_count: payload.messages.length,
    messages: payload.messages,
  };
}

function encodeWindows1252Token(token: string): Uint8Array | null {
  const bytes: number[] = [];

  for (const ch of token) {
    const code = ch.codePointAt(0) ?? 0;
    if (code <= 0xff) {
      bytes.push(code);
      continue;
    }
    const mapped = WINDOWS_1252_REVERSE_MAP.get(ch);
    if (mapped === undefined) {
      return null;
    }
    bytes.push(mapped);
  }

  return Uint8Array.from(bytes);
}

function repairMojibakeToken(token: string): string {
  let current = token;

  for (let i = 0; i < 2; i += 1) {
    if (!MOJIBAKE_TOKEN_PATTERN.test(current)) {
      break;
    }
    const bytes = encodeWindows1252Token(current);
    if (!bytes) {
      break;
    }
    const decoded = new TextDecoder('utf-8', { fatal: false }).decode(bytes);
    if (!decoded || decoded === current || decoded.includes('\uFFFD')) {
      break;
    }
    current = decoded;
  }

  return current;
}

function repairMojibakeText(text: string): string {
  if (!text || !MOJIBAKE_TOKEN_PATTERN.test(text)) {
    return text;
  }
  return text.replace(/\S+/g, (token) => (
    MOJIBAKE_TOKEN_PATTERN.test(token) ? repairMojibakeToken(token) : token
  ));
}

function normalizeApiPayload<T>(value: T): T {
  if (typeof value === 'string') {
    return repairMojibakeText(value) as T;
  }
  if (Array.isArray(value)) {
    return value.map((item) => normalizeApiPayload(item)) as T;
  }
  if (!value || typeof value !== 'object') {
    return value;
  }

  const normalizedEntries = Object.entries(value as Record<string, unknown>).map(([key, entry]) => [
    key,
    normalizeApiPayload(entry),
  ]);

  return Object.fromEntries(normalizedEntries) as T;
}

function getStreamTimeoutMs(): number {
  const value = Number(import.meta.env.VITE_STREAM_TIMEOUT_MS ?? DEFAULT_STREAM_TIMEOUT_MS);
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_STREAM_TIMEOUT_MS;
}

async function parseErrorMessage(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  if (body?.detail) {
    if (typeof body.detail === 'object' && body.detail?.summary && Array.isArray(body.detail.errors)) {
      const firstIssue = body.detail.errors[0];
      if (firstIssue?.message_vi) {
        return String(firstIssue.message_vi);
      }
      const blockCount = Number(body.detail.summary?.block_count || 0);
      return blockCount > 0
        ? `File import còn ${blockCount} lỗi chặn cần sửa trước khi tiếp tục.`
        : 'File import chưa hợp lệ.';
    }
    if (typeof body.detail === 'object' && body.detail?.detail) {
      const labels = Array.isArray(body.detail.options)
        ? body.detail.options.map((item: any) => item?.label).filter(Boolean).join(', ')
        : '';
      return labels ? `${body.detail.detail}: ${labels}` : String(body.detail.detail);
    }
    // Structured backend error objects (e.g. the import FK-dependency 409) carry a
    // human-readable `message`; render that instead of String(object) → "[object Object]".
    if (typeof body.detail === 'object' && body.detail?.message) {
      return String(body.detail.message);
    }
    return String(body.detail);
  }
  return `Lỗi máy chủ (${res.status})`;
}

export async function askQuestion(
  question: string,
  sessionId: string,
  personaId?: string,
  clarificationEntitySetId?: string,
  webSearchMode?: WebSearchMode,
): Promise<QueryResponse> {
  let res: Response;
  try {
    const body: Record<string, unknown> = {
      question,
      session_id: sessionId,
      persona_id: personaId || undefined,
    };
    if (clarificationEntitySetId) {
      body.clarification_entity_set_id = clarificationEntitySetId;
    }
    if (webSearchMode) {
      body.web_search_mode = webSearchMode;
    }
    res = await apiFetch('/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify(body)
    });
  } catch (error) {
    throw error instanceof Error ? error : connectionError(error);
  }

  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }

  return normalizeApiPayload(await res.json());
}

// C2 (Phase 2): pipeline-backed chart drill-down. Sends the click/brush context
// to /api/query/drill, which runs a guarded finer-grain query with lineage.
export async function drillChart(req: ChartDrillRequest): Promise<ChartDrillResponse> {
  let res: Response;
  try {
    res = await apiFetch('/query/drill', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify(req),
    });
  } catch (error) {
    throw error instanceof Error ? error : connectionError(error);
  }
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  return res.json() as Promise<ChartDrillResponse>;
}

export async function askQuestionStream(
  question: string,
  sessionId: string,
  onEvent: (event: QueryStreamEvent) => void,
  personaId?: string,
  clarificationEntitySetId?: string,
  webSearchMode?: WebSearchMode,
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
    const body: Record<string, unknown> = {
      question,
      session_id: sessionId,
      persona_id: personaId || undefined,
    };
    if (clarificationEntitySetId) {
      body.clarification_entity_set_id = clarificationEntitySetId;
    }
    if (webSearchMode) {
      body.web_search_mode = webSearchMode;
    }
    res = await apiFetch('/query/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
      body: JSON.stringify(body),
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
          const payload = normalizeApiPayload(JSON.parse(dataLine.slice(6)) as QueryStreamEvent);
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
  return normalizeApiPayload(finalResponse);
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

export async function submitFeedback(
  queryId: string,
  rating: FeedbackRating,
  detail?: { reason?: string; queryMode?: string; answerPreview?: string }
): Promise<void> {
  const reason = detail?.reason?.trim();
  const res = await apiFetch('/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      query_id: queryId,
      rating,
      reason: reason || undefined,
      query_mode: detail?.queryMode || undefined,
      answer_preview: detail?.answerPreview || undefined,
    }),
  });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
}

export async function listSessions(): Promise<ChatSessionSummary[]> {
  if (PUBLIC_DEMO_MODE) {
    return [];
  }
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
  if (PUBLIC_DEMO_MODE) {
    throw new Error('Lịch sử chat không khả dụng trong bản demo công khai.');
  }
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
  if (PUBLIC_DEMO_MODE) {
    return buildLocalSessionDetail(payload);
  }
  const res = await apiFetch('/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function renameSessionApi(id: string, title: string): Promise<ChatSessionSummary> {
  if (PUBLIC_DEMO_MODE) {
    const timestamp = new Date().toISOString();
    return {
      id,
      title,
      first_question: null,
      created_at: timestamp,
      updated_at: timestamp,
      message_count: 0,
    };
  }
  const res = await apiFetch(`/sessions/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function deleteSessionApi(id: string): Promise<void> {
  if (PUBLIC_DEMO_MODE) {
    return;
  }
  const res = await apiFetch(`/sessions/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
  if (!res.ok && res.status !== 204) throw new Error(await parseErrorMessage(res));
}

export interface UserMemoryEntry {
  id: string;
  kind: string;
  key: string;
  hits: number;
  last_seen_at: string;
}

export async function getUserMemory(): Promise<UserMemoryEntry[]> {
  if (PUBLIC_DEMO_MODE) {
    return [];
  }
  try {
    const res = await apiFetch('/users/me/memory', { headers: pilotHeaders() });
    if (!res.ok) return [];
    return (await res.json()) as UserMemoryEntry[];
  } catch {
    return [];
  }
}

export async function deleteUserMemoryEntry(id: string): Promise<void> {
  await apiFetch(`/users/me/memory/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
}

export async function deleteAllUserMemory(): Promise<void> {
  await apiFetch('/users/me/memory', {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
}

export async function listTemplates(): Promise<TemplateCatalogEntry[]> {
  const res = await apiFetch('/templates/catalog', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const payload = normalizeApiPayload(await res.json());
  return payload.templates || [];
}

export interface PersonaItem {
  id: string;
  label: string;
  focus: string[];
  narrative_style: string;
  default_period: string | null;
  default_metrics: string[];
  time_horizon?: string | null;
  decision_context?: string | null;
  example_insight?: string | null;
}

export async function listPersonas(templateSlug: string): Promise<PersonaItem[]> {
  const safe = encodeURIComponent(String(templateSlug || '').trim().toLowerCase());
  if (!safe) return [];
  const res = await apiFetch(`/templates/${safe}/personas`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const payload = normalizeApiPayload(await res.json());
  return (payload.personas || []) as PersonaItem[];
}

export async function getCurrentOrg(): Promise<OrgSummaryResponse> {
  const res = await apiFetch('/orgs/current', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const payload = normalizeApiPayload(await res.json());
  persistWorkspaceIdentity(payload);
  return payload;
}

export async function getCurrentOrgFeatures(): Promise<OrgFeatureSettingsResponse> {
  const res = await apiFetch('/orgs/current/features', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateCurrentOrgWebSearchFeature(enabled: boolean): Promise<OrgFeatureSettingsResponse> {
  const res = await apiFetch('/orgs/current/features/web-search', {
    method: 'PATCH',
    headers: { ...pilotHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateCurrentOrgAiExcelImportFeature(enabled: boolean): Promise<OrgFeatureSettingsResponse> {
  const res = await apiFetch('/orgs/current/features/ai-excel-import', {
    method: 'PATCH',
    headers: { ...pilotHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function activateOrg(key: string): Promise<OrgActivationResponse> {
  const res = await apiFetch('/orgs/current/activate', {
    method: 'POST',
    headers: { ...pilotHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ key }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return (await res.json()) as OrgActivationResponse;
}

export async function postSignupSync(): Promise<OrgSummaryResponse> {
  const res = await apiFetch('/auth/post-signup', {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const payload = normalizeApiPayload(await res.json());
  persistWorkspaceIdentity(payload);
  return payload;
}

export async function updateCurrentOrgProfile(payload: {
  orgName?: string;
  industry?: string;
  companySize?: string;
  country?: string;
  phone?: string;
  onboardingCompleted?: boolean;
}): Promise<OrgSummaryResponse> {
  const res = await apiFetch('/orgs/current', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      org_name: payload.orgName,
      industry: payload.industry,
      company_size: payload.companySize,
      country: payload.country,
      phone: payload.phone,
      onboarding_completed: payload.onboardingCompleted,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateCurrentOrgVnTax(payload: {
  vnCompanyLegalName?: string | null;
  vnTaxCode?: string | null;
  vnTaxAddress?: string | null;
  vnVatRate?: number | null;
  vnInvoiceEmail?: string | null;
}): Promise<OrgSummaryResponse> {
  const res = await apiFetch('/orgs/current/vn-tax', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      vn_company_legal_name: payload.vnCompanyLegalName,
      vn_tax_code: payload.vnTaxCode,
      vn_tax_address: payload.vnTaxAddress,
      vn_vat_rate: payload.vnVatRate,
      vn_invoice_email: payload.vnInvoiceEmail,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getCurrentOrgUsage(): Promise<OrgUsageResponse> {
  const res = await apiFetch('/orgs/current/usage', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getCurrentOrgReadiness(): Promise<OrgReadinessResponse> {
  const res = await apiFetch('/orgs/current/readiness', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getCurrentOrgSetupState(): Promise<OrgSetupStateResponse> {
  const res = await apiFetch('/orgs/current/setup', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getCurrentOrgDashboard(): Promise<import('./types').OrgDashboardResponse> {
  const res = await apiFetch('/orgs/current/dashboard', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateCurrentOrgSetupState(payload: {
  setupStep?: string;
  setupTemplate?: string;
  onboardingCompleted?: boolean;
}): Promise<OrgSetupStateResponse> {
  const res = await apiFetch('/orgs/current/setup', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      setup_step: payload.setupStep,
      setup_template: payload.setupTemplate,
      onboarding_completed: payload.onboardingCompleted,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function applyCurrentOrgTemplate(
  templateSlug: string,
  bootstrapSampleCorpus = false,
  mode: 'fresh' | 'keep' = 'keep',
): Promise<OrgTemplateApplyResponse> {
  const res = await apiFetch('/orgs/current/template', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      template_slug: templateSlug,
      bootstrap_sample_corpus: bootstrapSampleCorpus,
      mode,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function listCurrentOrgMembers(): Promise<OrgMemberRecord[]> {
  const res = await apiFetch('/orgs/current/members', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function listBriefings(): Promise<BriefingListResponse | null> {
  const res = await apiFetch('/briefings', { headers: pilotHeaders() });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createBriefing(payload: {
  name?: string;
  enabled?: boolean;
  kpiSet?: string[];
  sections?: Record<string, boolean>;
  recipients?: string[];
} = {}): Promise<BriefingSchedule> {
  const res = await apiFetch('/briefings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      name: payload.name,
      enabled: payload.enabled,
      kpi_set: payload.kpiSet,
      sections: payload.sections,
      recipients: payload.recipients,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateBriefing(
  scheduleId: number,
  payload: {
    name?: string;
    enabled?: boolean;
    kpiSet?: string[];
    sections?: Record<string, boolean>;
    recipients?: string[];
  },
): Promise<BriefingSchedule> {
  const res = await apiFetch(`/briefings/${scheduleId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      name: payload.name,
      enabled: payload.enabled,
      kpi_set: payload.kpiSet,
      sections: payload.sections,
      recipients: payload.recipients,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function sendTestBriefing(scheduleId: number): Promise<{
  ok: boolean;
  status: string;
  delivery_count?: number;
  sent?: number;
  failed?: number;
}> {
  const res = await apiFetch(`/briefings/${scheduleId}/send-test`, {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createCurrentOrgMember(payload: {
  userId: string;
  userEmail?: string;
  role?: 'admin' | 'analyst' | 'viewer';
}): Promise<OrgMemberRecord> {
  const res = await apiFetch('/orgs/current/members', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      user_id: payload.userId,
      user_email: payload.userEmail,
      role: payload.role || 'viewer',
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function inviteCurrentOrgMember(payload: {
  email: string;
  role?: 'admin' | 'analyst' | 'viewer';
}): Promise<OrgMemberInviteResponse> {
  const res = await apiFetch('/orgs/current/members/invite', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      email: payload.email,
      role: payload.role || 'viewer',
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getPendingInvites(): Promise<PendingInviteDetail[]> {
  const res = await apiFetch('/invites/pending', { headers: pilotHeaders() });
  if (!res.ok) return [];
  return normalizeApiPayload(await res.json());
}

export async function acceptPendingInvite(orgId: string): Promise<PendingInviteAcceptResponse> {
  const res = await apiFetch('/invites/pending/accept', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ org_id: orgId }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function declinePendingInvite(orgId: string): Promise<void> {
  const res = await apiFetch('/invites/pending/decline', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ org_id: orgId }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export interface CurrentOrgImportOptions {
  description?: string;
  mappingPlanId?: string;
  mappingPlanJson?: unknown;
}

function appendImportFiles(formData: FormData, files: File | File[]): void {
  const normalized = Array.isArray(files) ? files : [files];
  normalized.forEach((file, index) => {
    const key = normalized.length === 1 && index === 0 ? 'file' : 'files';
    formData.append(key, file);
  });
}

function appendImportOptions(formData: FormData, options?: CurrentOrgImportOptions): void {
  if (!options) return;
  if (options.description) formData.append('description', options.description);
  if (options.mappingPlanId) formData.append('mapping_plan_id', options.mappingPlanId);
  if (options.mappingPlanJson) {
    formData.append('mapping_plan_json', JSON.stringify(options.mappingPlanJson));
  }
}

export async function previewCurrentOrgImport(
  files: File | File[],
  options?: CurrentOrgImportOptions,
): Promise<DataImportPreviewResponse> {
  const formData = new FormData();
  appendImportFiles(formData, files);
  appendImportOptions(formData, options);
  const res = await apiFetch('/orgs/current/data/import-preview', {
    method: 'POST',
    headers: { ...pilotHeaders() },
    body: formData,
    timeoutMs: IMPORT_PREVIEW_TIMEOUT_MS,
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function runCurrentOrgImportAiMap(
  files: File | File[],
  options?: CurrentOrgImportOptions,
): Promise<DataImportPreviewResponse> {
  const formData = new FormData();
  appendImportFiles(formData, files);
  appendImportOptions(formData, options);
  const res = await apiFetch('/orgs/current/data/import-ai-map', {
    method: 'POST',
    headers: { ...pilotHeaders() },
    body: formData,
    timeoutMs: IMPORT_AI_MAP_TIMEOUT_MS,
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function commitCurrentOrgImport(
  files: File | File[],
  options?: CurrentOrgImportOptions,
): Promise<DataImportCommitResponse> {
  const formData = new FormData();
  appendImportFiles(formData, files);
  appendImportOptions(formData, options);
  const res = await apiFetch('/orgs/current/data/import', {
    method: 'POST',
    headers: { ...pilotHeaders() },
    body: formData,
    timeoutMs: IMPORT_COMMIT_TIMEOUT_MS,
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getCurrentOrgDataCoverage(): Promise<import('./types').DataCoverageResponse> {
  const res = await apiFetch('/orgs/current/data-coverage', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return res.json();
}

export async function getOrgDocuments(): Promise<import('./types').OrgDocumentRecord[]> {
  const res = await apiFetch('/orgs/current/documents', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function uploadOrgDocument(file: File): Promise<import('./types').OrgDocumentUploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const res = await apiFetch('/orgs/current/documents', {
    method: 'POST',
    headers: pilotHeaders(),
    body: form,
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function addOrgDocumentFromUrl(url: string): Promise<import('./types').OrgDocumentUploadResponse> {
  const res = await apiFetch('/orgs/current/documents/from-url', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ url }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function deleteOrgDocument(docId: string): Promise<void> {
  const res = await apiFetch(`/orgs/current/documents/${docId}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
  if (!res.ok && res.status !== 204) throw new Error(await parseErrorMessage(res));
}

export async function getCurrentOrgDefinitions(): Promise<OrgDefinitionsResponse> {
  const res = await apiFetch('/orgs/current/definitions', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateCurrentOrgDefinitions(payload: {
  metrics?: Array<{
    name: string;
    label?: string;
    description?: string;
    formulaExpression?: string;
    grain?: string;
    owner?: string;
    tags?: string[];
    aliases?: string[];
    clearOverride?: boolean;
  }>;
  columns?: Array<{
    tableName: string;
    columnName: string;
    label?: string;
    description?: string;
    clearOverride?: boolean;
  }>;
}): Promise<OrgDefinitionsResponse> {
  const res = await apiFetch('/orgs/current/definitions', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      metrics: (payload.metrics || []).map((item) => ({
        name: item.name,
        label: item.label,
        description: item.description,
        formula_expression: item.formulaExpression,
        grain: item.grain,
        owner: item.owner,
        tags: item.tags,
        aliases: item.aliases,
        clear_override: item.clearOverride,
      })),
      columns: (payload.columns || []).map((item) => ({
        table_name: item.tableName,
        column_name: item.columnName,
        label: item.label,
        description: item.description,
        clear_override: item.clearOverride,
      })),
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function autoSuggestColumnDescription(payload: {
  tableName: string;
  columnName: string;
  sampleValues?: string[];
}): Promise<{ suggestedDescription: string; rateLimited: boolean }> {
  const res = await apiFetch('/orgs/current/definitions/auto-suggest', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      table_name: payload.tableName,
      column_name: payload.columnName,
      sample_values: payload.sampleValues ?? [],
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const data = normalizeApiPayload(await res.json());
  return { suggestedDescription: data.suggestedDescription || '', rateLimited: !!data.rateLimited };
}

export async function selectCurrentOrgPlan(payload: {
  plan: 'starter' | 'growth' | 'business';
  currency?: 'USD' | 'VND';
  cycle?: 'monthly' | 'yearly';
  startTrial?: boolean;
}): Promise<BillingPriceSelectionResponse> {
  const res = await apiFetch('/orgs/current/billing/selection', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      plan: payload.plan,
      currency: payload.currency || 'USD',
      cycle: payload.cycle || 'monthly',
      start_trial: payload.startTrial ?? true,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createCurrentOrgCheckoutSession(payload: {
  plan: 'starter' | 'growth' | 'business';
  currency?: 'USD' | 'VND';
  cycle?: 'monthly' | 'yearly';
  startTrial?: boolean;
  successUrl?: string;
  cancelUrl?: string;
}): Promise<BillingCheckoutSessionResponse> {
  const res = await apiFetch('/orgs/current/billing/checkout-session', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({
      plan: payload.plan,
      currency: payload.currency || 'USD',
      cycle: payload.cycle || 'monthly',
      start_trial: payload.startTrial ?? true,
      success_url: payload.successUrl,
      cancel_url: payload.cancelUrl,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createCurrentOrgPortalSession(returnUrl?: string): Promise<BillingPortalSessionResponse> {
  const res = await apiFetch('/orgs/current/billing/portal-session', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify({ return_url: returnUrl }),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

// ─── W9 Control-Plane API ──────────────────────────────────────────────────────

export async function listArtifacts(type?: string): Promise<import('./types').ArtifactListResponse> {
  const params = type ? `?type=${encodeURIComponent(type)}` : '';
  const res = await apiFetch(`/artifacts${params}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getArtifact(id: string): Promise<import('./types').ArtifactDetail> {
  const res = await apiFetch(`/artifacts/${encodeURIComponent(id)}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function archiveArtifact(id: string): Promise<void> {
  const res = await apiFetch(`/artifacts/${encodeURIComponent(id)}/archive`, {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export function getArtifactExportUrl(id: string): string {
  return buildAbsoluteApiUrl(`/artifacts/${encodeURIComponent(id)}/export`);
}

export async function exportArtifactAsHtml(id: string): Promise<void> {
  const res = await apiFetch(`/artifacts/${encodeURIComponent(id)}/export`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  const html = await res.text();
  const blob = new Blob([html], { type: 'text/html' });
  const url = URL.createObjectURL(blob);
  window.open(url, '_blank');
  // Revoke after a short delay to allow the tab to load
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export async function listArtifactSeries(enabledOnly?: boolean): Promise<import('./types').ArtifactSeriesListResponse> {
  const params = enabledOnly ? '?enabled_only=true' : '';
  const res = await apiFetch(`/artifacts/series${params}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createArtifactSeries(payload: {
  kind: string;
  title: string;
  frequency?: string;
  enabled?: boolean;
  config?: Record<string, any>;
}): Promise<import('./types').ArtifactSeries> {
  const res = await apiFetch('/artifacts/series', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getArtifactSeries(id: string): Promise<import('./types').ArtifactSeriesDetailResponse> {
  const res = await apiFetch(`/artifacts/series/${encodeURIComponent(id)}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateArtifactSeries(
  id: string,
  payload: { title?: string; frequency?: string; enabled?: boolean; config?: Record<string, any> | null },
): Promise<import('./types').ArtifactSeries> {
  const res = await apiFetch(`/artifacts/series/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function deleteArtifactSeries(id: string): Promise<void> {
  const res = await apiFetch(`/artifacts/series/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export async function previewArtifactSeries(
  id: string,
  payload?: { period_key?: string | null },
): Promise<import('./types').ArtifactSeriesPreviewResponse> {
  const res = await apiFetch(`/artifacts/series/${encodeURIComponent(id)}/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(payload || {}),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function listOrgMemory(params?: { category?: string; status?: string }): Promise<import('./types').OrgMemoryListResponse> {
  const qs = new URLSearchParams();
  if (params?.category) qs.set('category', params.category);
  if (params?.status) qs.set('status', params.status);
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const res = await apiFetch(`/org-memory${suffix}`, { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function exportOrgMemory(): Promise<import('./types').OrgMemoryListResponse> {
  const res = await apiFetch('/org-memory/export', { headers: pilotHeaders() });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function createOrgMemoryEntry(body: {
  category: string;
  key: string;
  value?: string;
  aliases?: string[];
  source?: string;
  confidence?: number;
  formula_expression?: string;
  value_type?: string;
}): Promise<import('./types').OrgMemoryEntry> {
  const res = await apiFetch('/org-memory', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function updateOrgMemoryEntry(id: string, body: {
  category?: string;
  key?: string;
  value?: string;
  aliases?: string[];
  source?: string;
  confidence?: number;
  status?: string;
  formula_expression?: string;
  value_type?: string;
}): Promise<import('./types').OrgMemoryEntry> {
  const res = await apiFetch(`/org-memory/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function approveOrgMemoryEntry(id: string): Promise<void> {
  const res = await apiFetch(`/org-memory/${encodeURIComponent(id)}/approve`, {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export async function deleteOrgMemoryEntry(id: string): Promise<void> {
  const res = await apiFetch(`/org-memory/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export async function deprecateOrgMemoryEntry(id: string): Promise<void> {
  const res = await apiFetch(`/org-memory/${encodeURIComponent(id)}/deprecate`, {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
}

export async function runDataQualityAgent(): Promise<import('./types').DataHealthResult> {
  const res = await apiFetch('/agents/data-quality/run', {
    method: 'POST',
    headers: pilotHeaders(),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function runInvestigationAgent(body: { metric: string; period: string }): Promise<import('./types').InvestigationResult> {
  const res = await apiFetch('/agents/investigation/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...pilotHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

// ─── Superadmin ops ───────────────────────────────────────────────────────────

export interface OrgCohortRow {
  org_id: string;
  org_name: string;
  industry: string;
  plan: string;
  tier?: string | null;
  seat_limit?: number | null;
  created_at: string;
  activated_at?: string | null;
  is_activated: boolean;
  has_data: boolean;
  active_imported_at?: string | null;
  pilot_expires_at?: string | null;
  query_count: number;
  admin_email?: string | null;
}

export interface OrgCohortResponse {
  summary: { total_orgs: number; activated: number; with_data: number; total_queries: number };
  orgs: OrgCohortRow[];
}

export interface OpsKeyRow {
  key: string;
  tier: string;
  seat_limit: number;
  issued_to_email?: string | null;
  issued_by: string;
  issued_at: string;
  redeemed_by_org_id?: string | null;
  redeemed_at?: string | null;
  notes?: string | null;
}

export interface OpsKeysResponse { keys: OpsKeyRow[]; total: number; }

export async function getOpsCohort(): Promise<OrgCohortResponse> {
  const res = await apiFetch('/ops/cohort');
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function getOpsKeys(): Promise<OpsKeysResponse> {
  const res = await apiFetch('/ops/keys');
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export async function issueOpsKey(payload: {
  tier: 'starter' | 'growth' | 'business';
  email?: string;
  notes?: string;
}): Promise<OpsKeyRow> {
  const res = await apiFetch('/ops/keys', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseErrorMessage(res));
  return normalizeApiPayload(await res.json());
}

export { apiFetch, parseErrorMessage, pilotHeaders, apiBaseCandidates, absoluteApiBaseCandidates };
