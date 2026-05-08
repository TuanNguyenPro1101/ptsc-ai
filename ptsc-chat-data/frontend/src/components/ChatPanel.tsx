import { useEffect, useRef, useState } from 'react';
import { Message, ChatSessionSummary, HealthResponse } from '../types';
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
  onCancelMessage?: (messageId: string) => void;
  sessionTitle: string;
  sessions: ChatSessionSummary[];
  currentSessionId: string;
  onRenameCurrentSession: (newTitle: string) => void;
  onLoadSession: (id: string) => void;
  onRenameSession: (id: string, title: string) => void;
  onDeleteSession: (id: string) => void;
  onNewChat: () => void;
  backendStatus: 'checking' | 'online' | 'offline';
  backendMessage: string;
  backendHealth: HealthResponse | null;
}

export function ChatPanel({
  messages,
  suggestions,
  onSendMessage,
  onRetryMessage,
  onCancelMessage,
  sessionTitle,
  sessions,
  currentSessionId,
  onRenameCurrentSession,
  onLoadSession,
  onRenameSession,
  onDeleteSession,
  onNewChat,
  backendStatus,
  backendMessage,
  backendHealth,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showHistory, setShowHistory] = useState(false);
  const inputDisabled = Boolean(messages[messages.length - 1]?.isLoading) || backendStatus !== 'online';
  const statusBadgeClassName =
    backendStatus === 'online'
      ? 'bg-white/10 text-white'
      : backendStatus === 'checking'
        ? 'bg-amber-400/20 text-amber-100'
        : 'bg-red-500/20 text-red-100';
  const statusDotClassName =
    backendStatus === 'online'
      ? 'bg-emerald-300'
      : backendStatus === 'checking'
        ? 'bg-amber-300 animate-pulse'
        : 'bg-red-300';
  const statusLabel =
    backendStatus === 'online' ? 'Online' : backendStatus === 'checking' ? 'Checking' : 'Offline';
  const rateLimit = backendHealth?.checks?.rate_limit;
  const healthWarningChecks = backendStatus === 'online'
    ? Object.entries(backendHealth?.checks || {}).filter(([, value]) => value?.status && value.status !== 'ok')
    : [];

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  return (
    <div className="flex flex-col h-full bg-white relative">
      <div className="flex-none border-b border-slate-100 bg-[var(--accent-navy)] px-4 py-4 text-white">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h1 className="inline-flex items-center rounded bg-[#FBBF24] px-2.5 py-1 text-[12px] font-extrabold uppercase tracking-[0.16em] text-slate-900 shadow-sm">
              ORCA
            </h1>
            <p className="mt-1 text-[11px] font-medium tracking-[0.18em] text-slate-200">
              Executive Analytics
            </p>
          </div>
          <div className="flex items-center gap-2 self-center">
            <div className={`hidden sm:flex items-center gap-1.5 rounded px-2 py-1 text-[10px] ${statusBadgeClassName}`}>
              <span className={`h-2 w-2 rounded-full ${statusDotClassName}`} />
              {statusLabel}
            </div>
            {rateLimit && (
              <div
                className={`hidden md:flex items-center gap-1.5 rounded px-2 py-1 text-[10px] ${
                  rateLimit.enabled ? 'bg-emerald-500/15 text-emerald-100' : 'bg-amber-400/20 text-amber-100'
                }`}
              >
                <span className={`h-2 w-2 rounded-full ${rateLimit.enabled ? 'bg-emerald-300' : 'bg-amber-300'}`} />
                {rateLimit.enabled ? `${rateLimit.max_requests}/${rateLimit.window_seconds}s` : 'Rate limit off'}
              </div>
            )}
          </div>
        </div>
      </div>

      {(backendStatus !== 'online' || healthWarningChecks.length > 0) && (
        <div className="flex-none border-b border-amber-200 bg-amber-50 px-4 py-2 text-[11px] text-amber-900">
          <span className="font-semibold">
            {backendStatus === 'checking'
              ? 'Đang kiểm tra backend.'
              : backendStatus === 'offline'
                ? 'Không kết nối được tới backend.'
                : 'Backend reachable nhưng đang có cảnh báo.'}
          </span>{' '}
          <span>
            {backendStatus !== 'online'
              ? backendMessage
              : healthWarningChecks.map(([, value]) => value?.message).filter(Boolean).join(' ')}
          </span>
        </div>
      )}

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
        {messages.map(msg => <MessageBubble key={msg.id} message={msg} onRetry={onRetryMessage} onCancel={onCancelMessage} />)}
      </div>

      <div className="flex-none p-4 border-t border-slate-200 bg-white placeholder-container">
        <div className="mb-3 pb-3 border-b border-slate-100">
          <SuggestionChips suggestions={suggestions} onSelect={onSendMessage} disabled={inputDisabled} />
        </div>
        <InputBar onSend={onSendMessage} disabled={inputDisabled} />
        <div className="mt-2 flex justify-between items-center px-1">
          <span className="text-[10px] text-slate-400 font-medium italic">
            {backendStatus === 'online' ? 'Shift+Enter để xuống dòng' : 'Chat sẽ mở lại ngay khi backend phản hồi'}
          </span>
          <span className="text-[10px] text-slate-400">v4.0.0</span>
        </div>
      </div>
    </div>
  );
}
