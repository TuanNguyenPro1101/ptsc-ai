import { useEffect, useRef, useState } from 'react';
import { Message, ChatSessionSummary } from '../types';
import { MessageBubble } from './MessageBubble';
import { InputBar } from './InputBar';
import { SuggestionChips } from './SuggestionChips';
import { SessionBar } from './SessionBar';
import { HistoryDropdown } from './HistoryDropdown';

interface Props {
  messages: Message[];
  suggestions: string[];
  onSendMessage: (text: string) => void;
  onRetryMessage: (messageId: string) => void;
  onClarifyMessage?: (messageId: string, option: string) => void;
  sessionTitle: string;
  sessions: ChatSessionSummary[];
  currentSessionId: string;
  onRenameCurrentSession: (newTitle: string) => void;
  onLoadSession: (id: string) => void;
  onRenameSession: (id: string, title: string) => void;
  onDeleteSession: (id: string) => void;
  onNewChat: () => void;
}

export function ChatPanel({
  messages,
  suggestions,
  onSendMessage,
  onRetryMessage,
  onClarifyMessage,
  sessionTitle,
  sessions,
  currentSessionId,
  onRenameCurrentSession,
  onLoadSession,
  onRenameSession,
  onDeleteSession,
  onNewChat,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showHistory, setShowHistory] = useState(false);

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
        </div>
      </div>

      <div className="flex-none relative">
        <SessionBar
          title={sessionTitle}
          hasMessages={messages.length > 0}
          onRename={onRenameCurrentSession}
          onShowHistory={() => setShowHistory((v) => !v)}
          onNewChat={onNewChat}
        />
        {showHistory && (
          <HistoryDropdown
            sessions={sessions}
            currentSessionId={currentSessionId}
            onSelect={(id) => {
              onLoadSession(id);
              setShowHistory(false);
            }}
            onRename={onRenameSession}
            onDelete={onDeleteSession}
            onClose={() => setShowHistory(false)}
          />
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-6 bg-[var(--bg-soft)]" ref={scrollRef}>
        {messages.map(msg => (
          <MessageBubble
            key={msg.id}
            message={msg}
            onRetry={onRetryMessage}
            onClarify={onClarifyMessage}
          />
        ))}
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
