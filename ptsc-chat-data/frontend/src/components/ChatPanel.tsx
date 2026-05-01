import { useEffect, useRef, useState } from 'react';
import { Message } from '../types';
import { MessageBubble } from './MessageBubble';
import { InputBar } from './InputBar';
import { SuggestionChips } from './SuggestionChips';
import { Trash2, X } from 'lucide-react';

interface Props {
  messages: Message[];
  suggestions: string[];
  onSendMessage: (text: string) => void;
  onRetryMessage: (messageId: string) => void;
  onClearHistory: () => void;
}

function ConfirmClearModal({ onConfirm, onCancel }: { onConfirm: () => void; onCancel: () => void }) {
  return (
    <div className="absolute inset-0 z-50 flex items-center justify-center bg-black/40 rounded-none" role="dialog" aria-modal="true" aria-labelledby="confirm-clear-title">
      <div className="bg-white rounded-xl shadow-xl border border-slate-200 p-5 mx-4 w-full max-w-xs">
        <div className="flex items-start justify-between mb-3">
          <h3 id="confirm-clear-title" className="text-sm font-bold text-slate-900">Xóa lịch sử trò chuyện?</h3>
          <button type="button" onClick={onCancel} className="text-slate-400 hover:text-slate-600 -mt-0.5 -mr-1" aria-label="Đóng">
            <X className="h-4 w-4" />
          </button>
        </div>
        <p className="text-xs text-slate-500 leading-relaxed mb-4">
          Toàn bộ lịch sử và phiên phân tích hiện tại sẽ bị xóa. Hành động này không thể hoàn tác.
        </p>
        <div className="flex gap-2 justify-end">
          <button
            type="button"
            onClick={onCancel}
            className="px-3 py-1.5 text-xs font-semibold text-slate-600 bg-slate-100 hover:bg-slate-200 rounded-md transition-colors"
          >
            Hủy
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="px-3 py-1.5 text-xs font-semibold text-white bg-red-500 hover:bg-red-600 rounded-md transition-colors"
          >
            Xóa
          </button>
        </div>
      </div>
    </div>
  );
}

export function ChatPanel({ messages, suggestions, onSendMessage, onRetryMessage, onClearHistory }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showClearConfirm, setShowClearConfirm] = useState(false);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleConfirmClear = () => {
    setShowClearConfirm(false);
    onClearHistory();
  };

  return (
    <div className="flex flex-col h-full bg-white relative">
      {showClearConfirm && (
        <ConfirmClearModal
          onConfirm={handleConfirmClear}
          onCancel={() => setShowClearConfirm(false)}
        />
      )}

      <div className="flex-none p-4 border-b border-slate-100 flex items-center justify-between bg-[var(--accent-navy)] text-white">
        <div className="flex items-center gap-3 min-w-0">
          <img
            src="/logo-ptsc.jpg"
            alt="PTSC logo"
            className="h-8 w-24 rounded bg-white object-contain px-1 py-0.5 shadow-sm"
          />
          <div className="min-w-0">
            <h1 className="inline-flex items-center rounded bg-[#FBBF24] px-2 py-[1px] text-[12px] font-extrabold uppercase tracking-[0.14em] text-slate-900 shadow-sm">
              ORCA
            </h1>
            <p className="mt-0.5 text-[10px] font-medium tracking-wide text-slate-200 truncate">
              Executive Analytics
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="hidden sm:flex items-center gap-1.5 rounded bg-white/10 px-2 py-1 text-[10px]">
            <span className="h-2 w-2 rounded-full bg-emerald-300" />
            Online
          </div>
          <button
            type="button"
            onClick={() => setShowClearConfirm(true)}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-white/20 bg-white/10 text-white shadow-sm transition-colors hover:bg-red-500/80 focus:outline-none focus:ring-2 focus:ring-white/30"
            aria-label="Xóa lịch sử trò chuyện"
            title="Xóa lịch sử trò chuyện"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-6 bg-[var(--bg-soft)]" ref={scrollRef}>
        {messages.map(msg => <MessageBubble key={msg.id} message={msg} onRetry={onRetryMessage} />)}
      </div>

      <div className="flex-none p-4 border-t border-slate-200 bg-white placeholder-container">
        <div className="mb-3 pb-3 border-b border-slate-100">
          <SuggestionChips suggestions={suggestions} onSelect={onSendMessage} />
        </div>
        <InputBar onSend={onSendMessage} disabled={messages[messages.length - 1]?.isLoading} />
        <div className="mt-2 flex justify-between items-center px-1">
          <span className="text-[10px] text-slate-400 font-medium italic">Shift+Enter để xuống dòng</span>
          <span className="text-[10px] text-slate-400">v4.0.0</span>
        </div>
      </div>
    </div>
  );
}
