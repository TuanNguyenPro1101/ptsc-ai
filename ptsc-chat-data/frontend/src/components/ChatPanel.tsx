import { useEffect, useRef } from 'react';
import { Message } from '../types';
import { MessageBubble } from './MessageBubble';
import { InputBar } from './InputBar';
import { SuggestionChips } from './SuggestionChips';
import { Trash2 } from 'lucide-react';

interface Props {
  messages: Message[];
  suggestions: string[];
  onSendMessage: (text: string) => void;
  onRetryMessage: (messageId: string) => void;
  onClearHistory: () => void;
}

export function ChatPanel({ messages, suggestions, onSendMessage, onRetryMessage, onClearHistory }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  return (
    <div className="flex flex-col h-full bg-white relative">
      <div className="flex-none p-4 border-b border-slate-100 flex items-center justify-between bg-[var(--accent-navy)] text-white">
        <div className="flex items-center gap-3 min-w-0">
          <img
            src="/logo-ptsc.jpg"
            alt="PTSC logo"
            className="h-8 w-24 rounded bg-white object-contain px-1 py-0.5 shadow-sm"
          />
          <div className="w-[195px] min-w-0">
            <h1 className="inline-flex items-center rounded bg-[#FBBF24] px-2 py-[1px] text-[12px] font-extrabold uppercase tracking-[0.14em] text-slate-900 shadow-sm">
              ORCA
            </h1>
            <div className="mt-1 h-3 overflow-hidden">
              <div className="orca-marquee text-[10px] font-medium tracking-[0.04em] text-slate-100/95">
                <span className="orca-marquee-text">Operational Real-time Chat Analytics</span>
                <span className="orca-marquee-text" aria-hidden="true">Operational Real-time Chat Analytics</span>
              </div>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="hidden sm:flex items-center gap-1.5 rounded bg-white/10 px-2 py-1 text-[10px]">
            <span className="h-2 w-2 rounded-full bg-emerald-300" />
            Online
          </div>
          <span className="hidden sm:inline text-[10px] text-slate-200">v3.0</span>
          <button
            type="button"
            onClick={onClearHistory}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-red-200 bg-red-500 text-white shadow-sm transition-colors hover:bg-red-600 focus:outline-none focus:ring-2 focus:ring-red-200"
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
          <span className="text-[10px] text-slate-400">v1.2.0-stable</span>
        </div>
      </div>
    </div>
  );
}
