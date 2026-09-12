import { useMemo, useState, type KeyboardEvent } from 'react';
import { Message, FeedbackRating, ClarifyOption } from '../types';
import { AlertCircle, CheckCircle2, Loader2, ThumbsDown, ThumbsUp } from 'lucide-react';
import { submitFeedback } from '../api';

type StreamStage = 'planning' | 'sql' | 'insight' | 'charts' | 'done';

const STAGES: { key: StreamStage; label: string }[] = [
  { key: 'planning', label: 'Lập kế hoạch' },
  { key: 'sql', label: 'Truy vấn SQL' },
  { key: 'insight', label: 'Phân tích' },
  { key: 'charts', label: 'Biểu đồ' },
];

const DISLIKE_REASONS = [
  'Sai số liệu',
  'Không đúng ý',
  'Thiếu nguồn/dữ liệu',
  'Format khó đọc',
  'Trả lời quá dài/ngắn',
  'Khác',
];

function detectStage(content: string, isLoading: boolean): StreamStage {
  if (!isLoading) return 'done';
  if (content.includes('biểu đồ') || content.includes('hoàn thiện')) return 'charts';
  if (content.includes('insight')) return 'insight';
  if (content.includes('bảng dữ liệu')) return 'sql';
  return 'planning';
}

function stageIndex(stage: StreamStage): number {
  return STAGES.findIndex(s => s.key === stage);
}

function LoadingStepper({ stage }: { stage: StreamStage }) {
  const activeIdx = stageIndex(stage);

  return (
    <div className="py-1">
      <div className="flex items-center gap-0">
        {STAGES.map((s, idx) => {
          const isDone = idx < activeIdx;
          const isActive = idx === activeIdx;
          const isLast = idx === STAGES.length - 1;

          return (
            <div key={s.key} className="flex items-center">
              <div className="flex flex-col items-center gap-1">
                <div
                  className={`h-5 w-5 rounded-full flex items-center justify-center transition-all ${
                    isDone
                      ? 'bg-emerald-500 text-white'
                      : isActive
                      ? 'bg-rail text-orca-amber'
                      : 'bg-slate-200 text-slate-400'
                  }`}
                >
                  {isDone ? (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  ) : isActive ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <span className="h-1.5 w-1.5 rounded-full bg-current" />
                  )}
                </div>
                <span
                  className={`text-[10px] font-medium whitespace-nowrap ${
                    isDone ? 'text-emerald-600' : isActive ? 'text-rail' : 'text-slate-500'
                  }`}
                >
                  {s.label}
                </span>
              </div>
              {!isLast && (
                <div
                  className={`h-px w-6 mx-0.5 mb-4 transition-colors ${
                    idx < activeIdx ? 'bg-emerald-400' : 'bg-slate-200'
                  }`}
                />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function clarificationOptions(message: Message): ClarifyOption[] {
  if (Array.isArray(message.clarifyOptions) && message.clarifyOptions.length > 0) {
    return message.clarifyOptions.filter((o) => o.label).slice(0, 3);
  }
  // Fallback: parse Vietnamese entity labels from error string (legacy path).
  const text = String(message.error || '');
  const colonIdx = text.lastIndexOf(':');
  if (colonIdx === -1) return [];
  return text
    .slice(colonIdx + 1)
    .split(',')
    .map((item) => item.trim().replace(/\?$/, ''))
    .filter(Boolean)
    .slice(0, 3)
    .map((label) => ({ id: '', label }));
}

export function MessageBubble({
  message,
  onRetry,
  onClarify,
  isSelected = false,
  onSelect,
}: {
  message: Message;
  onRetry?: (id: string) => void;
  onClarify?: (messageId: string, option: ClarifyOption | string) => void;
  isSelected?: boolean;
  onSelect?: (queryId: string | null) => void;
}) {
  const isUser = message.role === 'user';
  const [feedback, setFeedback] = useState<FeedbackRating | null>(null);
  const [feedbackError, setFeedbackError] = useState('');
  const [submittingFeedback, setSubmittingFeedback] = useState(false);
  const [dislikeOpen, setDislikeOpen] = useState(false);
  const [dislikeReason, setDislikeReason] = useState('');

  const stage = useMemo(() => {
    if (isUser || !message.isLoading) return 'done' as StreamStage;
    // Prefer the stage set from real stream events; fall back to content
    // parsing only for legacy messages that predate event-driven stages.
    return (message.stage as StreamStage | undefined) ?? detectStage(message.content || '', true);
  }, [isUser, message.isLoading, message.stage, message.content]);

  const entitiesToShow = useMemo(() => {
    const data = message.data;
    if (!data?.entity_resolutions?.length) return [];

    const questionLower = (message.requestText || data.question || '').toLowerCase();
    const sqlLower = (data.sql || '').toLowerCase();
    const rowText = JSON.stringify(data.rows?.slice(0, 30) || []).toLowerCase();

    const filtered = data.entity_resolutions.filter((entity) => {
      const canonical = (entity.canonical || '').toLowerCase().trim();
      const rawInput = (entity.raw_input || '').toLowerCase().trim();
      const method = (entity.resolution_method || '').toLowerCase();
      if (!canonical) return false;

      const confident = method === 'alias' || entity.confidence >= 0.86;
      const relatedByData = sqlLower.includes(canonical) || rowText.includes(canonical);
      const relatedByAliasMention = method === 'alias' && rawInput.length >= 4 && questionLower.includes(rawInput);
      const related = relatedByData || relatedByAliasMention;

      return confident && related;
    });

    const uniqueByCanonical = Array.from(
      new Map(filtered.map((entity) => [entity.canonical, entity])).values()
    );

    return uniqueByCanonical.slice(0, 3);
  }, [message.data, message.requestText]);

  const formattedTime = useMemo(() => {
    const ts = message.createdAt;
    if (!ts) return '';
    return new Date(ts).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
  }, [message.createdAt]);

  // Out-of-scope / capability-gap answers render their full menu (scope + suggested
  // questions) in the analysis panel; keep the chat bubble concise so the long text
  // isn't duplicated on both sides. `out_of_scope` is the request-intent short-circuit
  // (e.g. financing questions); `capability_gap` is the missing-data path.
  const displayContent = useMemo(() => {
    const mode = message.data?.query_mode;
    const isAbstain = mode === 'capability_gap' || mode === 'out_of_scope';
    if (!isUser && !message.isLoading && isAbstain) {
      return 'Câu hỏi này nằm ngoài phạm vi dữ liệu hiện tại. Xem gợi ý câu hỏi phù hợp ở phần phân tích bên cạnh.';
    }
    return message.content;
  }, [isUser, message.isLoading, message.data?.query_mode, message.content]);

  const submitRating = async (rating: FeedbackRating, reason?: string) => {
    const queryId = message.data?.query_id;
    if (!queryId || submittingFeedback) return;
    setSubmittingFeedback(true);
    setFeedbackError('');
    try {
      await submitFeedback(queryId, rating, {
        reason,
        queryMode: message.data?.query_mode,
        answerPreview: message.content,
      });
      setFeedback(rating);
      setDislikeOpen(false);
      setDislikeReason('');
    } catch (error) {
      setFeedbackError(error instanceof Error ? error.message : 'Không lưu được góp ý.');
    } finally {
      setSubmittingFeedback(false);
    }
  };

  const onFeedback = async (rating: FeedbackRating) => {
    if (rating === 'down') {
      setFeedbackError('');
      setDislikeOpen(true);
      return;
    }
    await submitRating('up');
  };

  const showFeedback = !isUser && !message.isLoading && !message.error && Boolean(message.data?.query_id);
  // Clicking a past turn puts its result back in the panel. Only turns that
  // actually carry a result are clickable.
  const replayableQueryId = !isUser && !message.isLoading && !message.error
    ? message.data?.query_id || null
    : null;
  const clarifyOptions = useMemo(() => clarificationOptions(message), [message.error, message.clarifyOptions]);

  return (
    <div className={`flex w-full ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div className={`flex flex-col ${isUser ? 'items-end' : 'items-start'} max-w-[85%]`}>
        <div
          {...(replayableQueryId
            ? {
                role: 'button' as const,
                tabIndex: 0,
                'aria-pressed': isSelected,
                title: 'Xem lại kết quả của câu hỏi này',
                onClick: () => onSelect?.(replayableQueryId),
                onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    onSelect?.(replayableQueryId);
                  }
                },
              }
            : {})}
          className={`px-4 py-3 text-sm leading-relaxed transition-all ${
            isUser
              ? 'bg-rail text-paper rounded-2xl rounded-tr-sm shadow-sm'
              : 'bg-paper border border-line-soft text-ink rounded-2xl rounded-tl-sm shadow-sm'
          } ${replayableQueryId ? 'cursor-pointer' : ''} ${
            isSelected ? 'ring-2 ring-orca-amber ring-offset-1' : ''
          }`}
        >
          {message.isLoading ? (
            <LoadingStepper stage={stage} />
          ) : message.error ? (
            <div className="space-y-2">
              <div className="flex items-start gap-2 text-red-600">
                <AlertCircle className="w-4 h-4 mt-0.5" aria-hidden="true" />
                <span>{message.error}</span>
              </div>
              {!!onRetry && !!message.requestText && (
                <button
                  type="button"
                  onClick={() => onRetry(message.id)}
                  className="text-xs font-medium text-red-700 hover:text-red-900 underline underline-offset-2"
                  aria-label="Thử lại câu hỏi vừa thất bại"
                >
                  Thử lại
                </button>
              )}
              {!!onClarify && clarifyOptions.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {clarifyOptions.map((option) => (
                    <button
                      key={option.id || option.label}
                      type="button"
                      onClick={() => onClarify(message.id, option)}
                      className="rounded border border-cyan-200 bg-cyan-50 px-2 py-1 text-xs font-medium text-cyan-800 hover:bg-cyan-100"
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div>
              {displayContent}
              {entitiesToShow.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {entitiesToShow.map((e, idx) => (
                    <span
                      key={idx}
                      className="text-[10px] bg-white border border-indigo-200 text-indigo-700 px-2 py-0.5 rounded font-medium whitespace-nowrap"
                    >
                      🔍 {e.canonical}
                    </span>
                  ))}
                </div>
              )}
              {message.data?.decision?.mode === 'auto_with_explain' && message.data.decision.explanation && (
                <div className="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  {message.data.decision.explanation}
                </div>
              )}
              {message.data?.partial && (
                <div className="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  Kết quả tạm thời: bảng dữ liệu đã có, phần insight hoặc biểu đồ chưa hoàn tất.
                </div>
              )}
            </div>
          )}
        </div>

        {!message.isLoading && !message.error && (
          <div className={`mt-1 flex items-center gap-2 ${isUser ? 'self-end' : 'self-start'}`}>
          <span className={`text-[10px] text-slate-400 ${isUser ? 'mr-1' : 'ml-1'}`}>
            {isUser ? '' : 'ORCA Intelligence • '}
            {formattedTime}
          </span>
            {showFeedback && (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onFeedback('up')}
                  disabled={submittingFeedback}
                  className={`rounded-lg border p-1.5 transition-all active:scale-90 ${
                    feedback === 'up'
                      ? 'border-emerald-300 bg-emerald-50 text-emerald-700'
                      : 'border-slate-200 bg-white text-slate-400 hover:border-emerald-200 hover:bg-emerald-50 hover:text-emerald-600'
                  }`}
                  aria-label="Đánh giá câu trả lời hữu ích"
                  title="Hữu ích"
                >
                  <ThumbsUp className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => onFeedback('down')}
                  disabled={submittingFeedback}
                  className={`rounded-lg border p-1.5 transition-all active:scale-90 ${
                    feedback === 'down'
                      ? 'border-red-300 bg-red-50 text-red-700'
                      : 'border-slate-200 bg-white text-slate-400 hover:border-red-200 hover:bg-red-50 hover:text-red-600'
                  }`}
                  aria-label="Đánh giá câu trả lời chưa đúng"
                  title="Chưa đúng"
                >
                  <ThumbsDown className="h-3.5 w-3.5" />
                </button>
                {feedbackError && <span className="text-[10px] text-red-600">{feedbackError}</span>}
              </div>
            )}
          </div>
        )}
        {showFeedback && dislikeOpen && (
          <div className="mt-2 w-[min(360px,85vw)] rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-lg">
            <p className="font-semibold text-slate-800">Vì sao câu trả lời chưa tốt?</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {DISLIKE_REASONS.map((reason) => (
                <button
                  key={reason}
                  type="button"
                  onClick={() => setDislikeReason(reason)}
                  className={`rounded-full border px-2 py-1 text-[11px] transition-colors ${
                    dislikeReason === reason
                      ? 'border-red-200 bg-red-50 text-red-700'
                      : 'border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  {reason}
                </button>
              ))}
            </div>
            <textarea
              value={dislikeReason}
              onChange={(event) => setDislikeReason(event.target.value)}
              rows={3}
              maxLength={1000}
              placeholder="Anh/chị có thể nói rõ hơn để ORCA sửa tốt hơn..."
              className="mt-2 w-full resize-none rounded-md border border-slate-200 px-2 py-1.5 text-xs outline-none focus:border-cyan-400 focus:ring-2 focus:ring-cyan-100"
            />
            <div className="mt-2 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setDislikeOpen(false);
                  setDislikeReason('');
                }}
                disabled={submittingFeedback}
                className="rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-500 hover:bg-slate-50"
              >
                Hủy
              </button>
              <button
                type="button"
                onClick={() => submitRating('down')}
                disabled={submittingFeedback}
                className="rounded-md border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
              >
                Bỏ qua lý do
              </button>
              <button
                type="button"
                onClick={() => submitRating('down', dislikeReason)}
                disabled={submittingFeedback}
                className="rounded-md bg-rail px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-60"
              >
                Gửi góp ý
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
