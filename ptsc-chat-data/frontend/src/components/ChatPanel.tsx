import { useEffect, useRef, useState } from 'react';
import { Message, ChatSessionSummary, ClarifyOption } from '../types';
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
  onClarifyMessage?: (messageId: string, option: ClarifyOption | string) => void;
  sessionTitle: string;
  sessions: ChatSessionSummary[];
  currentSessionId: string;
  onRenameCurrentSession: (newTitle: string) => void;
  onLoadSession: (id: string) => void;
  onRenameSession: (id: string, title: string) => void;
  onDeleteSession: (id: string) => void;
  onNewChat: () => void;
  lockedReason?: string;
  /** Placeholder for the input, adapted to the workspace template. */
  placeholder?: string;
  /** True when the backend is unreachable — drives the header status pill. */
  isOffline?: boolean;
  /** Opens the activation-key modal from the locked-state CTA. */
  onActivate?: () => void;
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
  lockedReason,
  placeholder,
  isOffline = false,
  onActivate,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showHistory, setShowHistory] = useState(false);
  const historyEnabled = String(import.meta.env.VITE_PUBLIC_DEMO_MODE || '').trim().toLowerCase() !== 'true';

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  return (
    <div className="flex flex-col h-full bg-white relative">
      <div className="flex-none p-4 border-b border-slate-100 flex items-center justify-between bg-[var(--accent-navy)] text-white">
        <div className="flex items-center min-w-0">
          <img
            src="/assets/logo-orca-512.png"
            alt="ORCA logo"
            className="mr-3 h-10 w-10 rounded-full bg-white object-cover p-0.5 shadow-sm"
          />
          <div className="min-w-0">
            <h1 className="inline-flex items-center rounded bg-orca-amber px-2.5 py-[2px] text-[14px] font-extrabold uppercase tracking-[0.12em] leading-tight text-slate-900 shadow-sm">
              ORCA
            </h1>
            <p className="mt-0.5 text-[12px] font-medium tracking-[0.06em] text-slate-200 truncate">
              Analytics & Insights
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="hidden sm:flex items-center gap-1.5 rounded bg-white/10 px-2 py-1 text-[10px]">
            <span className={`h-2 w-2 rounded-full ${isOffline ? 'bg-amber-300' : 'bg-emerald-300'}`} />
            {isOffline ? 'Mất kết nối' : 'Online'}
          </div>
        </div>
      </div>

      <div className="flex-none relative">
        <SessionBar
          title={sessionTitle}
          hasMessages={messages.length > 0}
          onRename={onRenameCurrentSession}
          onShowHistory={() => {
            if (historyEnabled) {
              setShowHistory((v) => !v);
            }
          }}
          onNewChat={onNewChat}
          historyEnabled={historyEnabled}
        />
        {historyEnabled && showHistory && (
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
        {lockedReason ? (
          <div className={`rounded-lg border px-4 py-3 text-center ${isOffline ? 'border-amber-200 bg-amber-50' : 'border-red-200 bg-red-50'}`}>
            <p className={`text-sm font-medium ${isOffline ? 'text-amber-800' : 'text-red-800'}`}>{lockedReason}</p>
            {!isOffline && onActivate && (
              <button
                type="button"
                onClick={onActivate}
                className="mt-2 inline-block rounded-md bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 transition-colors"
              >
                Nhập key kích hoạt
              </button>
            )}
          </div>
        ) : (
          <>
            <div className="mb-3 pb-3 border-b border-slate-100">
              <SuggestionChips suggestions={suggestions} onSelect={onSendMessage} />
            </div>
            <InputBar onSend={onSendMessage} disabled={messages[messages.length - 1]?.isLoading} placeholder={placeholder} />
          </>
        )}
      </div>
    </div>
  );
}
