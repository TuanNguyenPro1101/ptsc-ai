import { useMemo } from 'react';
import { Message } from '../types';
import { AlertCircle } from 'lucide-react';

export function MessageBubble({ message, onRetry }: { message: Message; onRetry?: (id: string) => void }) {
  const isUser = message.role === 'user';

  const assistantStage = useMemo(() => {
    if (isUser || !message.isLoading) return '';
    const text = (message.content || '').toLowerCase();
    if (text.includes('bảng dữ liệu')) return 'Executing SQL';
    if (text.includes('insight')) return 'Summarizing';
    if (text.includes('biểu đồ')) return 'Generating Charts';
    return 'Planning';
  }, [isUser, message.content, message.isLoading]);

  const entitiesToShow = useMemo(() => {
    const data = message.data;
    if (!data?.entity_resolutions?.length) {
      return [];
    }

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

  return (
    <div className={`flex w-full ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div className={`flex flex-col ${isUser ? 'items-end' : 'items-start'} max-w-[85%]`}>
        <div className={`px-4 py-3 text-sm leading-relaxed ${
            isUser 
              ? 'bg-[var(--accent-navy)] text-white rounded-xl rounded-tr-sm shadow-sm' 
              : 'bg-white border border-slate-200 text-slate-800 rounded-xl rounded-tl-sm shadow-sm'
          }`}
        >
          {message.isLoading ? (
            <div className="space-y-2">
              <div className="inline-flex items-center gap-2 rounded bg-cyan-50 border border-cyan-200 px-2 py-1 text-[11px] font-semibold text-cyan-700">
                <span className="h-1.5 w-1.5 rounded-full bg-cyan-500 animate-pulse" />
                {assistantStage}
              </div>
              <div className="flex items-center gap-1.5 h-5 px-1">
                <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce [animation-delay:-0.3s]"></div>
                <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce [animation-delay:-0.15s]"></div>
                <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce"></div>
              </div>
            </div>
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
            </div>
          ) : (
            <div>
              {message.content}
              {entitiesToShow.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {entitiesToShow.map((e, idx) => (
                    <span key={idx} className="text-[10px] bg-white border border-indigo-200 text-indigo-700 px-2 py-0.5 rounded font-medium whitespace-nowrap">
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
            {new Date().toLocaleTimeString('vi-VN', {hour: '2-digit', minute:'2-digit'})}
          </span>
        )}
      </div>
    </div>
  );
}
