import { useMemo } from 'react';
import { Message } from '../types';
import { AlertCircle, CheckCircle2, Loader2, Octagon } from 'lucide-react';

type StreamStage = 'planning' | 'sql' | 'insight' | 'charts' | 'done';

const STAGES: { key: StreamStage; label: string }[] = [
  { key: 'planning', label: 'Lập kế hoạch' },
  { key: 'sql', label: 'Truy vấn SQL' },
  { key: 'insight', label: 'Phân tích' },
  { key: 'charts', label: 'Biểu đồ' },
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

function LoadingStepper({ stage, warning }: { stage: StreamStage; warning?: boolean }) {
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
                      ? warning
                        ? 'bg-amber-500 text-white'
                        : 'bg-cyan-500 text-white'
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
                  className={`text-[9px] font-medium whitespace-nowrap ${
                    isDone ? 'text-emerald-600' : isActive ? (warning ? 'text-amber-600' : 'text-cyan-600') : 'text-slate-400'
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

function getErrorGuidance(message: Message): string | null {
  const kind = message.errorKind;
  if (kind === 'timeout') return 'Thử rút gọn câu hỏi hoặc giảm bớt bộ lọc, rồi gửi lại để backend hoàn tất trong giới hạn thời gian.';
  if (kind === 'network') return 'Kiểm tra badge Online/Offline ở đầu panel. Nếu backend vừa restart, đợi vài giây rồi thử lại.';
  if (kind === 'rate_limit') return 'Demo profile đang giới hạn số request mỗi phút. Chờ ít giây rồi thử lại để tránh dồn tải.';
  if (kind === 'stream_contract') return 'Luồng stream từ backend có dấu hiệu lệch contract. Nên chạy lại production_smoke.py trước buổi demo.';
  if (kind === 'cancelled') return 'Bạn có thể gửi lại cùng câu hỏi hoặc rút gọn yêu cầu nếu muốn có phản hồi nhanh hơn.';
  return 'Nếu lỗi lặp lại, kiểm tra query_log.jsonl hoặc failing_queries.jsonl để xác định SQL và nguyên nhân fail.';
}

export function MessageBubble({
  message,
  onRetry,
  onCancel,
}: {
  message: Message;
  onRetry?: (id: string) => void;
  onCancel?: (id: string) => void;
}) {
  const isUser = message.role === 'user';

  const stage = useMemo(() => {
    if (isUser || !message.isLoading) return 'done' as StreamStage;
    return detectStage(message.content || '', true);
  }, [isUser, message.content, message.isLoading]);
  const guidance = useMemo(() => getErrorGuidance(message), [message]);
  const errorToneClassName = message.errorKind === 'cancelled' ? 'text-amber-700' : 'text-red-600';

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

  return (
    <div className={`flex w-full ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div className={`flex flex-col ${isUser ? 'items-end' : 'items-start'} max-w-[85%]`}>
        <div
          className={`px-4 py-3 text-sm leading-relaxed ${
            isUser
              ? 'bg-[var(--accent-navy)] text-white rounded-xl rounded-tr-sm shadow-sm'
              : 'bg-white border border-slate-200 text-slate-800 rounded-xl rounded-tl-sm shadow-sm'
          }`}
        >
          {message.isLoading ? (
            <div className="space-y-2">
              <LoadingStepper stage={stage} warning={message.statusTone === 'warning'} />
              {!!onCancel && message.canCancel && (
                <button
                  type="button"
                  onClick={() => onCancel(message.id)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-amber-700 hover:text-amber-900"
                  aria-label="Hủy truy vấn đang chạy"
                >
                  <Octagon className="h-3.5 w-3.5" />
                  Hủy truy vấn
                </button>
              )}
            </div>
          ) : message.error ? (
            <div className="space-y-2">
              <div className={`flex items-start gap-2 ${errorToneClassName}`}>
                <AlertCircle className="w-4 h-4 mt-0.5" aria-hidden="true" />
                <span>{message.error}</span>
              </div>
              {guidance && <p className="text-xs text-slate-500">{guidance}</p>}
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
            </div>
          ) : (
            <div>
              {message.content}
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
            </div>
          )}
        </div>

        {!message.isLoading && !message.error && (
          <span className={`text-[10px] text-slate-400 mt-1 ${isUser ? 'mr-1' : 'ml-1'}`}>
            {isUser ? '' : 'PTSC Intelligence • '}
            {formattedTime}
          </span>
        )}
      </div>
    </div>
  );
}
