import { useState, useEffect, useRef, useCallback } from 'react';
import { ChatSessionSummary, ClarifyOption, InsightResponse, Message, QueryResponse, QueryStreamEvent, StreamStage, WebSearchMode } from '../types';
import {
  askQuestion,
  askQuestionStream,
  deleteSessionApi,
  getSession,
  getSuggestions,
  listSessions,
  renameSessionApi,
  saveSession,
} from '../api';
import { DEFAULT_PERSONA_STORAGE_KEY, readPersonaId } from '../personaStorage';

export function truncateTitle(question: string, maxLen = 50): string {
  const trimmed = (question || '').trim().replace(/\s+/g, ' ');
  if (!trimmed) return 'Đoạn chat mới';
  if (trimmed.length <= maxLen) return trimmed;
  return trimmed.slice(0, maxLen - 1) + '…';
}

const DEFAULT_SUGGESTIONS = [
  'Top 5 khách hàng theo doanh thu hiện tại',
  'Top 5 dự án có lợi nhuận cao nhất',
  'Hợp đồng nào có tiến độ billing chậm?',
];
const SESSION_HISTORY_NOTICE = 'Lịch sử tạm thời không tải được. ORCA đang giữ nguyên danh sách hiện tại.';

const ENABLE_REQUEST_DEDUP = String(import.meta.env.VITE_ENABLE_REQUEST_DEDUP || '').toLowerCase() === 'true';
const EMPTY_INSIGHT_SUMMARY = 'Đang phân tích dữ liệu...';

function createSessionId(): string {
  return crypto.randomUUID().replace(/-/g, '').slice(0, 24);
}

function detectIntent(question: string): 'customer' | 'project' | 'contract' | 'document' | 'margin' | 'progress' | 'generic' {
  const q = question.toLowerCase();
  if (/(tài\s*liệu|tai\s*lieu|báo\s*giá|bao\s*gia|quotation|quote|điều\s*khoản|dieu\s*khoan|moq|nguồn|source|hồ\s*sơ|ho\s*so)/i.test(q)) return 'document';
  if (/(khách\s*hàng|khach\s*hang|customer)/i.test(q)) return 'customer';
  if (/(dự\s*án|du\s*an|project)/i.test(q)) return 'project';
  if (/(hợp\s*đồng|hop\s*dong|contract)/i.test(q)) return 'contract';
  if (/(lợi\s*nhuận|loi\s*nhuan|margin|biên|bien|chi\s*phí|chi\s*phi|cost)/i.test(q)) return 'margin';
  if (/(tiến\s*độ|tien\s*do|trễ|tre|delay|billing)/i.test(q)) return 'progress';
  return 'generic';
}

type QueryMode = 'ranking' | 'comparison' | 'trend' | 'risk' | 'breakdown' | 'generic';

function detectQueryMode(question: string): QueryMode {
  const q = question.toLowerCase();
  if (/(top\s*\d+|xếp\s*hạng|rank|cao\s*nhất|thấp\s*nhất)/i.test(q)) return 'ranking';
  if (/(so\s*sánh|đối\s*chiếu|khác\s*biệt|compare|vs)/i.test(q)) return 'comparison';
  if (/(theo\s*tháng|theo\s*quý|theo\s*năm|xu\s*hướng|trend|qua\s*các\s*kỳ|time\s*series)/i.test(q)) return 'trend';
  if (/(rủi\s*ro|chậm|trễ|công\s*nợ|overdue|risk|cảnh\s*báo)/i.test(q)) return 'risk';
  if (/(chi\s*tiết|phân\s*rã|drill\s*down|breakdown|đào\s*sâu)/i.test(q)) return 'breakdown';
  return 'generic';
}

function detectPrimaryMetric(question: string): 'doanh thu' | 'lợi nhuận' | 'chi phí' | 'billing' {
  const q = question.toLowerCase();
  if (/(lợi\s*nhuận|margin|profit|biên)/i.test(q)) return 'lợi nhuận';
  if (/(chi\s*phí|cost)/i.test(q)) return 'chi phí';
  if (/(billing|công\s*nợ|billed)/i.test(q)) return 'billing';
  return 'doanh thu';
}

function inferTimeFrame(question: string): string {
  const q = question.toLowerCase();
  if (/(theo\s*tháng|tháng|month)/i.test(q)) return 'theo tháng';
  if (/(theo\s*quý|quý|quarter)/i.test(q)) return 'theo quý';
  if (/(theo\s*năm|năm|year)/i.test(q)) return 'theo năm';
  return 'theo thời gian';
}

function contextLabel(intent: ReturnType<typeof detectIntent>): string {
  if (intent === 'customer') return 'nhóm khách hàng này';
  if (intent === 'project') return 'nhóm dự án này';
  if (intent === 'contract') return 'nhóm hợp đồng này';
  if (intent === 'document') return 'các tài liệu vừa tìm thấy';
  return 'nhóm đang phân tích';
}

const NOISY_SUGGESTION_PATTERN = /^(ok|oke|yes|no|uh|um|hi|hello|xin\s*chào|chào|test|123+|\.{2,}|[-_ ]+)$/i;
const MEANINGFUL_SUGGESTION_PATTERN = /\b(top|doanh\s*thu|lợi\s*nhuận|chi\s*phí|biên\s*lợi\s*nhuận|dự\s*án|hợp\s*đồng|khách\s*hàng|billing|tiến\s*độ|công\s*nợ|so\s*sánh|xu\s*hướng|rủi\s*ro|phân\s*rã|theo\s*tháng|theo\s*quý|theo\s*năm|tài\s*liệu|báo\s*giá|điều\s*khoản|moq|nguồn|quotation|nhiệm\s*vụ|công\s*việc|phòng\s*ban|đơn\s*vị|quá\s*hạn|trạng\s*thái|số\s*lượng|bao\s*nhiêu|tỷ\s*lệ)\b/i;

function normalizeSuggestion(text: string): string {
  return String(text || '').trim().replace(/\s+/g, ' ');
}

export function isMeaningfulSuggestion(text: string): boolean {
  const normalized = normalizeSuggestion(text);
  if (!normalized) return false;
  if (normalized.length < 12 || normalized.length > 140) return false;
  if (NOISY_SUGGESTION_PATTERN.test(normalized)) return false;
  if (/[,:;/\-]$/.test(normalized)) return false;
  if (normalized.split(' ').length < 3 && !/top\s*\d+/i.test(normalized)) return false;
  return MEANINGFUL_SUGGESTION_PATTERN.test(normalized);
}

export function sanitizeSuggestionList(candidates: string[], fallback: string[] = DEFAULT_SUGGESTIONS): string[] {
  const out: string[] = [];
  const seen = new Set<string>();

  for (const raw of candidates) {
    const text = normalizeSuggestion(raw);
    const key = text.toLowerCase();
    if (!isMeaningfulSuggestion(text) || seen.has(key)) continue;
    seen.add(key);
    out.push(text);
    if (out.length === 3) return out;
  }

  for (const raw of fallback) {
    const text = normalizeSuggestion(raw);
    const key = text.toLowerCase();
    if (!text || seen.has(key)) continue;
    seen.add(key);
    out.push(text);
    if (out.length === 3) break;
  }

  return out.slice(0, 3);
}

function uniqueSuggestions(candidates: string[], fallback: string[]): string[] {
  return sanitizeSuggestionList(candidates, fallback);
}

// Vocabulary that marks a PMO task-tracking question. The heavy-industry
// follow-up rewrites below (billing / hợp đồng / doanh thu / đơn vị kinh doanh)
// are nonsense for a PMO workspace — route these to task-tracking follow-ups
// that the deterministic PMO builders actually answer.
// NOTE: "trễ" is deliberately excluded — it's genuinely ambiguous across
// templates ("dự án nào trễ tiến độ" is a legitimate heavy_industry question),
// so it can't be used as a PMO-only signal without a template flag at the call
// site. "việc"/"phòng" are safe: no other template's vocabulary collides with them.
const PMO_QUESTION_PATTERN = /(nhiệm\s*vụ|nhiem\s*vu|\bviệc\b|\bviec\b|ban\s*chủ\s*trì|ban\s*chu\s*tri|nhóm\s*công\s*việc|nhom\s*cong\s*viec|quá\s*hạn|qua\s*han|trọng\s*tâm|trong\s*tam|thường\s*xuyên|thuong\s*xuyen|giao\s*ban|\bobt\b|\bphòng\b|\bphong\b)/i;

function pmoFollowUps(question: string, fallbackBase: string[]): string[] {
  const q = question.toLowerCase();
  if (/(quá\s*hạn|qua\s*han)/i.test(q)) {
    return uniqueSuggestions([
      'Những nhiệm vụ quá hạn này thuộc nhóm công việc nào?',
      'Liệt kê chi tiết các nhiệm vụ quá hạn kèm trạng thái',
      'Có bao nhiêu ban đang có nhiệm vụ quá hạn?',
    ], fallbackBase);
  }
  if (/(tỷ\s*lệ|ty\s*le|báo\s*cáo|bao\s*cao|cập\s*nhật|cap\s*nhat)/i.test(q)) {
    return uniqueSuggestions([
      'Tỷ lệ cập nhật kết quả của từng ban chủ trì là bao nhiêu?',
      'Tỷ lệ nhiệm vụ trọng tâm trên tổng số là bao nhiêu?',
      'Có bao nhiêu nhiệm vụ đang quá hạn, thuộc những ban nào?',
    ], fallbackBase);
  }
  if (/(trọng\s*tâm|trong\s*tam|thường\s*xuyên|thuong\s*xuyen|loại)/i.test(q)) {
    return uniqueSuggestions([
      'Nhiệm vụ trọng tâm phân theo ban chủ trì như thế nào?',
      'Có bao nhiêu nhiệm vụ trọng tâm đang quá hạn?',
      'Mỗi nhóm công việc có bao nhiêu nhiệm vụ?',
    ], fallbackBase);
  }
  return uniqueSuggestions([
    'Có bao nhiêu nhiệm vụ đang quá hạn, thuộc những ban nào?',
    'Mỗi nhóm công việc có bao nhiêu nhiệm vụ?',
    'Tỷ lệ nhiệm vụ đã cập nhật kết quả trong kỳ là bao nhiêu?',
  ], fallbackBase);
}

export function buildContextualSuggestions(question: string, baseSuggestions: string[]): string[] {
  const normalizedBase = sanitizeSuggestionList(baseSuggestions, DEFAULT_SUGGESTIONS);
  const fallbackBase = normalizedBase.length === 3 ? normalizedBase : DEFAULT_SUGGESTIONS;

  const trimmedQuestion = question.trim();
  if (!trimmedQuestion) {
    return sanitizeSuggestionList(fallbackBase, DEFAULT_SUGGESTIONS);
  }

  if (PMO_QUESTION_PATTERN.test(trimmedQuestion)) {
    return pmoFollowUps(trimmedQuestion, fallbackBase);
  }

  const intent = detectIntent(trimmedQuestion);
  const mode = detectQueryMode(trimmedQuestion);
  const metric = detectPrimaryMetric(trimmedQuestion);
  const alternateMetric = metric === 'doanh thu' ? 'lợi nhuận' : 'doanh thu';
  const timeFrame = inferTimeFrame(trimmedQuestion);
  const scope = contextLabel(intent);

  if (intent === 'document') {
    return uniqueSuggestions(
      [
        'So sánh các báo giá vừa tìm thấy theo giá, MOQ và thời gian giao hàng',
        'Điều khoản hoặc ghi chú quan trọng nhất trong các tài liệu này là gì?',
        'Tóm tắt nguồn chính và điểm khác biệt giữa các tài liệu vừa tìm thấy',
      ],
      fallbackBase,
    );
  }

  if (mode === 'ranking') {
    return uniqueSuggestions(
      [
        `Nếu giữ nguyên phạm vi, thứ hạng ${scope} theo ${alternateMetric} thay đổi thế nào?`,
        `Xu hướng ${metric} ${timeFrame} của ${scope} đang tăng hay giảm?`,
        `Đối tượng nào trong ${scope} có rủi ro billing hoặc công nợ cao nhất?`,
      ],
      fallbackBase,
    );
  }

  if (mode === 'comparison') {
    return uniqueSuggestions(
      [
        `Tiêu chí nào tạo khác biệt lớn nhất giữa ${scope}?`,
        `So sánh đồng thời ${metric} và ${alternateMetric} ${timeFrame} của ${scope}`,
        `Nhóm nào trong ${scope} hiệu quả tốt nhưng đang có dấu hiệu chậm billing?`,
      ],
      fallbackBase,
    );
  }

  if (mode === 'trend') {
    return uniqueSuggestions(
      [
        `Mốc nào ${timeFrame} khiến ${metric} của ${scope} biến động mạnh nhất?`,
        `Yếu tố chính nào đang kéo ${metric} của ${scope} lên hoặc xuống?`,
        `Nếu xu hướng hiện tại giữ nguyên, ${scope} sẽ thay đổi ra sao ở kỳ tới?`,
      ],
      fallbackBase,
    );
  }

  if (mode === 'risk') {
    return uniqueSuggestions(
      [
        `Đối tượng nào trong ${scope} cần ưu tiên xử lý ngay để giảm rủi ro?`,
        `Top 3 nguyên nhân gây chậm tiến độ hoặc billing trong ${scope} là gì?`,
        `Kế hoạch hành động 30 ngày để cải thiện KPI của ${scope} nên bắt đầu từ đâu?`,
      ],
      fallbackBase,
    );
  }

  if (mode === 'breakdown') {
    return uniqueSuggestions(
      [
        `Phân rã ${metric} của ${scope} theo khách hàng, dự án và hợp đồng liên quan`,
        `Đơn vị kinh doanh nào đóng góp lớn nhất và nhỏ nhất trong ${scope}?`,
        `${scope} đang phụ thuộc vào vài đối tượng chính hay phân bổ đều?`,
      ],
      fallbackBase,
    );
  }

  if (intent === 'customer') {
    return uniqueSuggestions(
      [
        'Phân tích nhóm khách hàng này theo lợi nhuận thay vì doanh thu',
        `So sánh doanh thu ${timeFrame} của nhóm khách hàng đang nhắc tới`,
        'Khách hàng nào trong nhóm này có billing chậm hoặc rủi ro công nợ cao?',
      ],
      fallbackBase,
    );
  }

  if (intent === 'project') {
    return uniqueSuggestions(
      [
        'So sánh chi tiết doanh thu, chi phí và lợi nhuận của chính nhóm dự án này',
        'Dự án nào trong nhóm này có biên lợi nhuận cao nhất và thấp nhất?',
        `Dự án nào trong nhóm này biến động ${metric} mạnh nhất ${timeFrame}?`,
      ],
      fallbackBase,
    );
  }

  if (intent === 'contract') {
    return uniqueSuggestions(
      [
        'Hợp đồng nào trong nhóm này có chênh lệch lớn giữa contract_value và billed_value?',
        `Hợp đồng nào trong nhóm này ghi nhận billing chậm nhất ${timeFrame}?`,
        'Nhóm hợp đồng này có hợp đồng nào tiệm cận rủi ro trễ tiến độ không?',
      ],
      fallbackBase,
    );
  }

  if (intent === 'margin') {
    return uniqueSuggestions(
      [
        'Yếu tố nào ảnh hưởng mạnh nhất tới biên lợi nhuận trong nhóm đang phân tích?',
        'So sánh biên lợi nhuận theo dự án, khách hàng và đơn vị kinh doanh liên quan',
        'Mốc thời gian nào biên lợi nhuận giảm sâu nhất và nguyên nhân chính là gì?',
      ],
      fallbackBase,
    );
  }

  if (intent === 'progress') {
    return uniqueSuggestions(
      [
        'Trong nhóm này, đối tượng nào có tiến độ hoặc billing chậm nhất?',
        'Theo thời gian, mức độ chậm đang cải thiện hay xấu đi?',
        'Đối tượng nào có xu hướng chậm lặp lại qua nhiều kỳ?',
      ],
      fallbackBase,
    );
  }

  // Pure-generic question with no detected domain vocabulary: the heavy-industry
  // rewrites above (billing / hợp đồng / dự án …) don't fit non-heavy workspaces.
  // Keep the workspace's own base suggestions instead of inventing off-domain ones.
  return sanitizeSuggestionList(fallbackBase, DEFAULT_SUGGESTIONS);
}

function buildEmptyInsight(): InsightResponse {
  return {
    summary: EMPTY_INSIGHT_SUMMARY,
    trends: [],
    anomalies: [],
    causes: [],
    actions: [],
    confidence: 0,
    data_sources: [],
  };
}

function hasRenderableInsight(data: QueryResponse): boolean {
  const summary = String(data.insight?.summary || '').trim();
  return Boolean(summary && summary !== EMPTY_INSIGHT_SUMMARY);
}

function hasUsablePartialResponse(data: QueryResponse): boolean {
  return Boolean(
    data.sql ||
    data.columns.length ||
    data.rows.length ||
    (data.entity_resolutions?.length ?? 0) ||
    (data.rag_hits?.length ?? 0) ||
    (data.external_sources?.length ?? 0)
  );
}

export function normalizeCompletedResponse(data: QueryResponse): QueryResponse {
  if (!hasUsablePartialResponse(data) || hasRenderableInsight(data) || data.direct_response) {
    return data;
  }

  return {
    ...data,
    insight: {
      ...(data.insight || buildEmptyInsight()),
      summary: 'Đã có bảng dữ liệu, nhưng phần phân tích diễn giải chưa hoàn tất.',
      confidence: data.insight?.confidence || 0.55,
    },
  };
}

export function buildAssistantBubbleContent(data: QueryResponse): string {
  const sourceCount = data.rag_hits?.length || 0;
  const externalCount = data.external_sources?.length || 0;
  if (data.response_type === 'rag') {
    if (sourceCount > 0) {
      return `Đã tìm thấy ${sourceCount} nguồn tài liệu liên quan. Xem câu trả lời chi tiết ở khung kết quả.`;
    }
    return 'Chưa tìm thấy tài liệu phù hợp. Xem chi tiết ở khung kết quả.';
  }

  if (data.response_type === 'web_fusion') {
    if (data.web_search_status === 'locked') {
      return data.web_search_notice || 'Workspace hiện tại chưa có quyền dùng Web Search.';
    }
    if (data.web_search_status === 'off') {
      return data.web_search_notice || 'Web Search đang tắt; kết quả này chỉ dùng dữ liệu nội bộ.';
    }
    if (data.web_search_status === 'failed') {
      return data.web_search_notice || 'Web Search tạm thời không khả dụng; đang dùng dữ liệu nội bộ.';
    }
    if (externalCount > 0) {
      return `Đã tổng hợp ${externalCount} nguồn ngoài workspace. Xem chi tiết ở khung kết quả.`;
    }
    return data.web_search_notice || 'Chưa có nguồn ngoài workspace đủ phù hợp để trích dẫn cho câu hỏi này.';
  }

  if (data.query_mode === 'hybrid_sql_rag') {
    if (sourceCount > 0) {
      return `Đã kết hợp dữ liệu bảng và ${sourceCount} nguồn tài liệu. Xem phân tích chi tiết ở khung kết quả.`;
    }
    return 'Đã phân tích dữ liệu bảng; phần tài liệu chưa có nguồn đủ phù hợp.';
  }

  return data.direct_response || 'Đã phân tích xong dữ liệu.';
}

/**
 * Map a live stream event to the pipeline stage that is now in progress.
 * Driven by real backend events so the loading stepper no longer has to
 * guess the stage by string-matching Vietnamese status text.
 */
function streamEventToStage(event: QueryStreamEvent['event']): StreamStage {
  switch (event) {
    case 'request_intent':
      return 'sql';
    case 'table':
    case 'rag_sources':
    case 'web_sources':
    case 'message':
      return 'insight';
    case 'insight':
    case 'charts':
      return 'charts';
    case 'done':
      return 'done';
    default:
      return 'planning';
  }
}

interface UseChatOptions {
  personaStorageKey?: string;
  seedSuggestions?: string[];
}

export function useChat(options: UseChatOptions = {}) {
  const personaStorageKey = options.personaStorageKey || DEFAULT_PERSONA_STORAGE_KEY;
  const seedSuggestions = options.seedSuggestions || [];
  const seedSuggestionsKey = seedSuggestions.join('\n');
  const [messages, setMessages] = useState<Message[]>([]);
  const [isAwaitingFirstResponse, setIsAwaitingFirstResponse] = useState(false);
  const [baseSuggestions, setBaseSuggestions] = useState<string[]>(DEFAULT_SUGGESTIONS);
  const [lastUserQuestion, setLastUserQuestion] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>(DEFAULT_SUGGESTIONS);
  const [sessionId, setSessionId] = useState(() => {
    let id = localStorage.getItem('ptsc_session_id');
    if (!id || id.length < 8) {
      id = createSessionId();
      localStorage.setItem('ptsc_session_id', id);
    }
    return id;
  });
  const [sessionTitle, setSessionTitle] = useState<string>('');
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [sessionHistoryNotice, setSessionHistoryNotice] = useState('');
  const firstQuestionRef = useRef<string>('');
  const sessionTitleRef = useRef<string>('');
  const messagesRef = useRef<Message[]>([]);
  const isRequestInFlightRef = useRef(false);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    sessionTitleRef.current = sessionTitle;
  }, [sessionTitle]);

  const refreshSessions = useCallback(async () => {
    try {
      const list = await listSessions();
      setSessions(list);
      setSessionHistoryNotice('');
      return list;
    } catch (error) {
      setSessionHistoryNotice(SESSION_HISTORY_NOTICE);
      throw error;
    }
  }, []);

  const persistSession = useCallback(
    async (
      idOverride?: string,
      messagesOverride?: Message[],
      titleOverride?: string,
      firstQuestionOverride?: string,
    ) => {
      const id = idOverride ?? sessionId;
      const msgs = messagesOverride ?? messagesRef.current;
      if (!msgs.length) return;
      const title = (titleOverride ?? sessionTitleRef.current) || truncateTitle(firstQuestionOverride ?? firstQuestionRef.current);
      const firstQuestion = firstQuestionOverride ?? firstQuestionRef.current ?? '';
      try {
        await saveSession({ id, title, first_question: firstQuestion || undefined, messages: msgs });
        await refreshSessions();
      } catch (error) {
        console.error('Failed to persist session', error);
      }
    },
    [sessionId, refreshSessions],
  );

  useEffect(() => {
    refreshSessions().catch(console.error);
  }, [refreshSessions]);

  useEffect(() => {
    getSuggestions()
      .then((apiSuggestions) => {
        const reduced = sanitizeSuggestionList(apiSuggestions, DEFAULT_SUGGESTIONS);
        if (reduced.length === 3) {
          setBaseSuggestions(reduced);
        }
      })
      .catch(console.error);
  }, []);

  useEffect(() => {
    const scoped = sanitizeSuggestionList(seedSuggestions, DEFAULT_SUGGESTIONS);
    if (scoped.length === 3) {
      setBaseSuggestions(scoped);
    }
  }, [seedSuggestionsKey]);

  useEffect(() => {
    setSuggestions(sanitizeSuggestionList(buildContextualSuggestions(lastUserQuestion, baseSuggestions), DEFAULT_SUGGESTIONS));
  }, [lastUserQuestion, baseSuggestions]);

  const getErrorMessage = (error: unknown): string => {
    if (error instanceof Error && error.message) {
      return error.message;
    }
    return 'Có lỗi xảy ra khi xử lý yêu cầu.';
  };

  const emptyInsight: InsightResponse = buildEmptyInsight();

  const buildSeedResponse = (question: string): QueryResponse => ({
    query_id: '',
    question,
    sql: '',
    columns: [],
    column_labels: {},
    rows: [],
    charts: [],
    chart_config: undefined,
    insight: { ...emptyInsight },
    entity_resolutions: [],
    cached: false,
    latency_ms: 0,
    query_mode: 'generic',
  });

  const updateMessageSnapshot = (messageId: string, updater: (message: Message) => Message): Message[] => {
    const nextMessages = messagesRef.current.map(message => (
      message.id === messageId ? updater(message) : message
    ));
    messagesRef.current = nextMessages;
    setMessages(nextMessages);
    return nextMessages;
  };

  const hasPartialResponse = (data: QueryResponse): boolean => hasUsablePartialResponse(data);

  const finalizePartialResponse = (data: QueryResponse, error: unknown): QueryResponse => {
    const message = getErrorMessage(error).toLowerCase();
    const timedOut = (error instanceof DOMException && error.name === 'AbortError') || message.includes('thời gian chờ');
    const summary = timedOut
      ? 'Đã có bảng dữ liệu, nhưng insight và biểu đồ chưa hoàn tất trước thời gian chờ.'
      : 'Đã có bảng dữ liệu, nhưng phần insight hoặc biểu đồ chưa hoàn tất.';

    return {
      ...data,
      charts: data.charts || [],
      partial: true,
      insight:
        !data.insight.summary || data.insight.summary === emptyInsight.summary
          ? { ...data.insight, summary }
          : data.insight,
    };
  };

  const mergeStreamEvent = (base: QueryResponse, event: QueryStreamEvent): QueryResponse => {
    if (event.event === 'table') {
      return {
        ...base,
        ...event.data,
        insight: base.insight || { ...emptyInsight },
        charts: base.charts || [],
        columns: event.data.columns || base.columns,
        rows: event.data.rows || base.rows,
        sql: event.data.sql || base.sql,
        question: event.data.question || base.question,
      } as QueryResponse;
    }

    // W3b: stream insight summary word-by-word before full insight resolves.
    // Append delta tokens to insight.summary so the bubble renders incrementally.
    if (event.event === 'insight_summary_delta') {
      const currentSummary = base.insight?.summary || '';
      const isPlaceholder = currentSummary === EMPTY_INSIGHT_SUMMARY || currentSummary === '';
      const nextSummary = isPlaceholder ? event.data.delta : currentSummary + event.data.delta;
      return {
        ...base,
        insight: {
          ...(base.insight || { ...emptyInsight }),
          summary: nextSummary,
        },
      };
    }

    if (event.event === 'insight') {
      return {
        ...base,
        insight: event.data.insight,
      };
    }

    if (event.event === 'rag_sources') {
      const nextInsight = event.data.insight || base.insight || { ...emptyInsight };
      return {
        ...base,
        query_id: event.data.query_id || base.query_id,
        question: event.data.question || base.question,
        direct_response: event.data.direct_response || base.direct_response,
        request_intent: event.data.request_intent || base.request_intent,
        latency_ms: event.data.latency_ms ?? base.latency_ms,
        columns: base.columns?.length ? base.columns : (event.data.columns || []),
        rows: base.rows?.length ? base.rows : (event.data.rows || []),
        charts: base.charts?.length ? base.charts : (event.data.charts || []),
        chart_config: base.chart_config || event.data.chart_config,
        insight: nextInsight,
        rag_hits: event.data.rag_hits || base.rag_hits || [],
        response_type: base.response_type === 'analytics' ? base.response_type : (event.data.response_type || 'rag'),
        query_mode: base.query_mode === 'hybrid_sql_rag' ? base.query_mode : (event.data.query_mode || base.query_mode),
      } as QueryResponse;
    }

    if (event.event === 'web_sources') {
      return {
        ...base,
        query_id: event.data.query_id || base.query_id,
        question: event.data.question || base.question,
        request_intent: event.data.request_intent || base.request_intent,
        response_type: event.data.response_type || base.response_type || 'web_fusion',
        external_sources: event.data.external_sources || base.external_sources || [],
        web_search_status: event.data.web_search_status ?? base.web_search_status,
        web_search_notice: event.data.web_search_notice ?? base.web_search_notice,
        data_period_notice: event.data.data_period_notice ?? base.data_period_notice,
        latency_ms: event.data.latency_ms ?? base.latency_ms,
      } as QueryResponse;
    }

    if (event.event === 'charts') {
      return {
        ...base,
        charts: event.data.charts || [],
        chart_config: event.data.chart_config,
      };
    }

    if (event.event === 'request_intent') {
      return {
        ...base,
        request_intent: event.data.request_intent,
        query_mode: event.data.request_intent.request_intent,
      };
    }

    if (event.event === 'message') {
      return {
        ...base,
        direct_response: event.data.message,
        insight: {
          ...base.insight,
          summary: event.data.message,
          confidence: base.request_intent?.confidence ?? base.insight.confidence,
        },
      };
    }

    if (event.event === 'done') {
      return normalizeCompletedResponse(event.data.response);
    }

    return base;
  };

  const sendMessage = async (text: string, opts?: { clarificationEntitySetId?: string; webSearchMode?: WebSearchMode }) => {
    if (!text.trim()) return;
    if (ENABLE_REQUEST_DEDUP && isRequestInFlightRef.current) return;
    if (ENABLE_REQUEST_DEDUP) {
      isRequestInFlightRef.current = true;
    }

    setLastUserQuestion(text.trim());

    const now = new Date().toISOString();
    const userMsg: Message = {
      id: Date.now().toString(),
      role: 'user',
      content: text,
      webSearchMode: opts?.webSearchMode,
      createdAt: now,
    };
    const assistMsgId = (Date.now() + 1).toString();
    const assistMsg: Message = {
      id: assistMsgId,
      role: 'assistant',
      content: '',
      isLoading: true,
      requestText: text,
      webSearchMode: opts?.webSearchMode,
      createdAt: now,
      stage: 'planning',
    };

    const isFirstMessage = messagesRef.current.length === 0;
    if (isFirstMessage) {
      firstQuestionRef.current = text.trim();
      const generatedTitle = truncateTitle(text.trim());
      setSessionTitle(generatedTitle);
      sessionTitleRef.current = generatedTitle;
    }

    const initialMessages = [...messagesRef.current, userMsg, assistMsg];
    messagesRef.current = initialMessages;
    setMessages(initialMessages);
    setIsAwaitingFirstResponse(true);

    let currentData = buildSeedResponse(text.trim());
    let pendingClarifyOptions: ClarifyOption[] | undefined;
    let hasShownFirstResponse = false;

    const markFirstResponseVisible = () => {
      if (hasShownFirstResponse) return;
      hasShownFirstResponse = true;
      setIsAwaitingFirstResponse(false);
    };

    try {
      let streamed = false;

      const personaId = readPersonaId(personaStorageKey);
      const streamedFinal = await askQuestionStream(text, sessionId, (event) => {
        if (event.event === 'error') {
          if (Array.isArray(event.data.options) && event.data.options.length > 0) {
            pendingClarifyOptions = event.data.options;
          }
          return;
        }
        streamed = true;
        currentData = mergeStreamEvent(currentData, event);

        const statusText =
          event.event === 'table'
            ? 'Đã có bảng dữ liệu, đang sinh insight và biểu đồ...'
            : event.event === 'rag_sources'
              ? buildAssistantBubbleContent(currentData)
            : event.event === 'insight'
              ? 'Đã có insight, đang hoàn thiện biểu đồ...'
              : event.event === 'charts'
                ? 'Đang hoàn thiện kết quả...'
                : event.event === 'message'
                  ? buildAssistantBubbleContent(currentData)
                : 'Đã phân tích xong dữ liệu.';

        setMessages(prev => prev.map(m =>
          m.id === assistMsgId
            ? { ...m, data: currentData, content: statusText, isLoading: event.event !== 'done', stage: streamEventToStage(event.event), webSearchMode: opts?.webSearchMode }
            : m
        ));
        markFirstResponseVisible();
      }, personaId, opts?.clarificationEntitySetId, opts?.webSearchMode);

      const normalizedFinal = normalizeCompletedResponse(streamedFinal);
      let messagesToPersist = updateMessageSnapshot(assistMsgId, message => ({
        ...message,
        isLoading: false,
        data: normalizedFinal,
        content: buildAssistantBubbleContent(normalizedFinal),
      }));
      markFirstResponseVisible();

      if (!streamed) {
        const fallback = normalizeCompletedResponse(
          await askQuestion(text, sessionId, personaId, opts?.clarificationEntitySetId, opts?.webSearchMode)
        );
        messagesToPersist = updateMessageSnapshot(assistMsgId, message => ({
          ...message,
          isLoading: false,
          data: fallback,
          content: buildAssistantBubbleContent(fallback),
          webSearchMode: opts?.webSearchMode,
        }));
        markFirstResponseVisible();
      }

      await persistSession(undefined, messagesToPersist);
    } catch (error: unknown) {
      if (hasPartialResponse(currentData)) {
        const partialData = finalizePartialResponse(currentData, error);
        const messagesToPersist = updateMessageSnapshot(assistMsgId, message => ({
          ...message,
          isLoading: false,
          error: undefined,
          data: partialData,
          content: 'Đã có bảng dữ liệu; phần phân tích nâng cao chưa hoàn tất.',
        }));
        markFirstResponseVisible();
        await persistSession(undefined, messagesToPersist);
        return;
      }
      setMessages(prev => prev.map(m =>
        m.id === assistMsgId
          ? { ...m, isLoading: false, error: getErrorMessage(error), content: "Có lỗi xảy ra khi xử lý yêu cầu.", clarifyOptions: pendingClarifyOptions }
          : m
      ));
      setIsAwaitingFirstResponse(false);
    } finally {
      if (ENABLE_REQUEST_DEDUP) {
        isRequestInFlightRef.current = false;
      }
    }
  };

  const retryMessage = async (messageId: string) => {
    const target = messages.find(m => m.id === messageId && m.requestText);
    if (!target?.requestText) return;
    if (ENABLE_REQUEST_DEDUP && isRequestInFlightRef.current) return;
    if (ENABLE_REQUEST_DEDUP) {
      isRequestInFlightRef.current = true;
    }

    setLastUserQuestion(target.requestText);

    setMessages(prev => prev.map(m =>
      m.id === messageId
        ? { ...m, isLoading: true, error: undefined, data: undefined, content: '', stage: 'planning' }
        : m
    ));
    setIsAwaitingFirstResponse(true);

    let currentData = buildSeedResponse(target.requestText);
    let hasShownFirstResponse = false;

    const markFirstResponseVisible = () => {
      if (hasShownFirstResponse) return;
      hasShownFirstResponse = true;
      setIsAwaitingFirstResponse(false);
    };
    const personaIdRetry = readPersonaId(personaStorageKey);
    const retryWebSearchMode = target.webSearchMode;

    try {
      const streamedFinal = await askQuestionStream(target.requestText, sessionId, (event) => {
        if (event.event === 'error') {
          return;
        }
        currentData = mergeStreamEvent(currentData, event);
        setMessages(prev => prev.map(m =>
          m.id === messageId
            ? { ...m, data: currentData, isLoading: event.event !== 'done', content: 'Đang cập nhật kết quả...', stage: streamEventToStage(event.event), webSearchMode: retryWebSearchMode }
            : m
        ));
        markFirstResponseVisible();
      }, personaIdRetry, undefined, retryWebSearchMode);

      const normalizedFinal = normalizeCompletedResponse(streamedFinal);
      const messagesToPersist = updateMessageSnapshot(messageId, message => ({
        ...message,
        isLoading: false,
        data: normalizedFinal,
        content: buildAssistantBubbleContent(normalizedFinal),
        webSearchMode: retryWebSearchMode,
      }));
      markFirstResponseVisible();
      await persistSession(undefined, messagesToPersist);
    } catch (error: unknown) {
      if (hasPartialResponse(currentData)) {
        const partialData = finalizePartialResponse(currentData, error);
        const messagesToPersist = updateMessageSnapshot(messageId, message => ({
          ...message,
          isLoading: false,
          error: undefined,
          data: partialData,
          content: 'Da co bang du lieu; phan phan tich nang cao chua hoan tat.',
        }));
        markFirstResponseVisible();
        await persistSession(undefined, messagesToPersist);
        return;
      }
      try {
        const data = normalizeCompletedResponse(await askQuestion(target.requestText, sessionId, personaIdRetry, undefined, retryWebSearchMode));
        const messagesToPersist = updateMessageSnapshot(messageId, message => ({
          ...message,
          isLoading: false,
          data,
          content: buildAssistantBubbleContent(data),
          webSearchMode: retryWebSearchMode,
        }));
        markFirstResponseVisible();
        await persistSession(undefined, messagesToPersist);
      } catch (innerError: unknown) {
        setMessages(prev => prev.map(m =>
          m.id === messageId
            ? { ...m, isLoading: false, error: getErrorMessage(innerError || error), content: 'Có lỗi xảy ra khi xử lý yêu cầu.' }
            : m
        ));
        setIsAwaitingFirstResponse(false);
      }
    } finally {
      if (ENABLE_REQUEST_DEDUP) {
        isRequestInFlightRef.current = false;
      }
    }
  };

  const clarifyMessage = useCallback(
    (messageId: string, option: ClarifyOption | string) => {
      const target = messagesRef.current.find(m => m.id === messageId && m.requestText);
      if (!target?.requestText) return;
      const selected = typeof option === 'string'
        ? target.clarifyOptions?.find(o => o.label === option)
        : option;
      if (selected?.id) {
        sendMessage(target.requestText, { clarificationEntitySetId: selected.id, webSearchMode: target.webSearchMode }).catch(console.error);
        return;
      }
      const label = typeof option === 'string' ? option : option.label;
      const clarified = `${label}: ${target.requestText}`;
      sendMessage(clarified, { webSearchMode: target.webSearchMode }).catch(console.error);
    },
    [],
  );

  const resetToNewSession = useCallback(() => {
    const newId = createSessionId();
    setSessionId(newId);
    localStorage.setItem('ptsc_session_id', newId);
    setMessages([]);
    messagesRef.current = [];
    setLastUserQuestion('');
    firstQuestionRef.current = '';
    setSessionTitle('');
    sessionTitleRef.current = '';
    return newId;
  }, []);

  const newChat = useCallback(async () => {
    const currentMessages = messagesRef.current;
    if (currentMessages.length > 0) {
      try {
        await persistSession(sessionId, currentMessages);
      } catch (error) {
        console.error('Failed to persist current session before creating new chat', error);
      }
    }
    resetToNewSession();
  }, [persistSession, resetToNewSession, sessionId]);

  const loadSession = useCallback(
    async (id: string) => {
      const currentMessages = messagesRef.current;
      if (currentMessages.length > 0 && sessionId !== id) {
        try {
          await persistSession(sessionId, currentMessages);
        } catch (error) {
          console.error('Failed to persist current session before loading another', error);
        }
      }
      try {
        const detail = await getSession(id);
        setSessionId(detail.id);
        localStorage.setItem('ptsc_session_id', detail.id);
        const restoredMessages = (detail.messages || []).map((msg) => ({
          ...msg,
          isLoading: false,
        })) as Message[];
        setMessages(restoredMessages);
        messagesRef.current = restoredMessages;
        setSessionTitle(detail.title);
        sessionTitleRef.current = detail.title;
        firstQuestionRef.current = detail.first_question || '';
        setLastUserQuestion(detail.first_question || '');
      } catch (error) {
        console.error('Failed to load session', error);
        setSessionHistoryNotice(SESSION_HISTORY_NOTICE);
      }
    },
    [persistSession, sessionId],
  );

  // Restore the persisted session's messages on mount (page refresh). The session
  // id is recovered from localStorage above, but `messages` starts empty — without
  // this the conversation disappears on refresh even though it is durable
  // server-side. Runs once; a missing/empty session just leaves the chat empty.
  const didRestoreOnMountRef = useRef(false);
  useEffect(() => {
    if (didRestoreOnMountRef.current) return;
    didRestoreOnMountRef.current = true;
    const persistedId = localStorage.getItem('ptsc_session_id');
    if (persistedId) {
      loadSession(persistedId).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const renameCurrentSession = useCallback(
    async (newTitle: string) => {
      const trimmed = newTitle.trim();
      if (!trimmed) return;
      setSessionTitle(trimmed);
      sessionTitleRef.current = trimmed;
      if (messagesRef.current.length === 0) return;
      try {
        await renameSessionApi(sessionId, trimmed);
        await refreshSessions();
      } catch (error) {
        console.error('Failed to rename current session', error);
      }
    },
    [sessionId, refreshSessions],
  );

  const renameSession = useCallback(
    async (id: string, newTitle: string) => {
      const trimmed = newTitle.trim();
      if (!trimmed) return;
      try {
        await renameSessionApi(id, trimmed);
        if (id === sessionId) {
          setSessionTitle(trimmed);
          sessionTitleRef.current = trimmed;
        }
        await refreshSessions();
      } catch (error) {
        console.error('Failed to rename session', error);
      }
    },
    [sessionId, refreshSessions],
  );

  const deleteSession = useCallback(
    async (id: string) => {
      try {
        await deleteSessionApi(id);
        if (id === sessionId) {
          resetToNewSession();
        }
        await refreshSessions();
      } catch (error) {
        console.error('Failed to delete session', error);
      }
    },
    [sessionId, refreshSessions, resetToNewSession],
  );

  return {
    messages,
    suggestions,
    sendMessage,
    retryMessage,
    clarifyMessage,
    sessionTitle,
    sessions,
    currentSessionId: sessionId,
    sessionHistoryNotice,
    newChat,
    loadSession,
    renameCurrentSession,
    renameSession,
    deleteSession,
    isAwaitingFirstResponse,
  };
}
