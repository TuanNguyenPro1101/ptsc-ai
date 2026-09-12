import { useEffect, useRef, useState } from 'react';
import { Message, ChatSessionSummary, ClarifyOption, OrgFeatureSettingState, WebSearchMode } from '../types';
import { MessageBubble } from './MessageBubble';
import { InputBar } from './InputBar';
import { SuggestionChips } from './SuggestionChips';
import { SessionBar } from './SessionBar';
import { HistoryDropdown } from './HistoryDropdown';
import { KeyRound, WifiOff } from 'lucide-react';

interface Props {
  messages: Message[];
  suggestions: string[];
  onSendMessage: (text: string, opts?: { webSearchMode?: WebSearchMode }) => void;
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
  sessionHistoryNotice?: string | null;
  lockedReason?: string;
  placeholder?: string;
  isOffline?: boolean;
  onActivate?: () => void;
  webSearchState?: OrgFeatureSettingState | null;
  webSearchMode?: WebSearchMode;
  onWebSearchModeChange?: (mode: WebSearchMode) => void;
  selectedQueryId?: string | null;
  onSelectMessage?: (queryId: string | null) => void;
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
  sessionHistoryNotice,
  lockedReason,
  placeholder,
  isOffline = false,
  onActivate,
  webSearchState,
  webSearchMode = 'off',
  onWebSearchModeChange,
  selectedQueryId = null,
  onSelectMessage,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showHistory, setShowHistory] = useState(false);
  const requestInFlight = Boolean(messages[messages.length - 1]?.isLoading);
  const historyEnabled =
    String(import.meta.env.VITE_PUBLIC_DEMO_MODE || '').trim().toLowerCase() !== 'true';

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  return (
    <div className="flex flex-col h-full bg-white relative">
      {/* ── Compact header ── */}
      <div className="flex-none flex items-center gap-3 px-4 py-2.5 border-b border-slate-100 bg-[var(--accent-navy)]">
        <img
          src="/assets/logo-orca-512.png"
          alt="ORCA logo"
          className="h-8 w-8 rounded-full bg-white object-cover p-0.5 shadow-sm flex-none"
        />
        <div className="flex-1 min-w-0">
          <span className="inline-flex items-center rounded bg-orca-amber px-2 py-[1px] text-[13px] font-extrabold uppercase tracking-[0.12em] leading-tight text-slate-900">
            ORCA
          </span>
          <p className="text-[11px] font-medium tracking-[0.05em] text-slate-300 truncate leading-tight mt-0.5">
            Analytics & Insights
          </p>
        </div>
        {/* Status pill */}
        <div
          className={`flex-none flex items-center gap-1.5 rounded-full px-2 py-1 text-[10px] font-semibold transition-colors ${
            isOffline
              ? 'bg-amber-400/20 text-amber-200'
              : 'bg-emerald-400/20 text-emerald-300'
          }`}
        >
          {isOffline ? (
            <WifiOff className="h-3 w-3" />
          ) : (
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
          )}
          <span className="hidden sm:inline">{isOffline ? 'Offline' : 'Online'}</span>
        </div>
      </div>

      {/* ── Session bar ── */}
      <div className="flex-none relative">
        <SessionBar
          title={sessionTitle}
          hasMessages={messages.length > 0}
          onRename={onRenameCurrentSession}
          onShowHistory={() => {
            if (historyEnabled) setShowHistory((v) => !v);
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
        {sessionHistoryNotice && (
          <div className="border-t border-amber-100 bg-amber-50 px-4 py-2 text-xs text-amber-800">
            {sessionHistoryNotice}
          </div>
        )}
      </div>

      {/* ── Messages ── */}
      <div
        className="flex-1 overflow-y-auto p-4 space-y-5 bg-[var(--bg-soft)]"
        ref={scrollRef}
      >
        {messages.map((msg) => (
          <MessageBubble
            key={msg.id}
            message={msg}
            onRetry={onRetryMessage}
            onClarify={onClarifyMessage}
            isSelected={Boolean(msg.data?.query_id) && msg.data?.query_id === selectedQueryId}
            onSelect={onSelectMessage}
          />
        ))}
      </div>

      {/* ── Input area ── */}
      <div className="flex-none border-t border-slate-200 bg-white">
        {lockedReason ? (
          <div
            className={`mx-3 my-3 rounded-lg border px-4 py-3 text-center ${
              isOffline ? 'border-amber-200 bg-amber-50' : 'border-red-200 bg-red-50'
            }`}
          >
            <p className={`text-sm font-medium ${isOffline ? 'text-amber-800' : 'text-red-800'}`}>
              {lockedReason}
            </p>
            {!isOffline && onActivate && (
              <button
                type="button"
                onClick={onActivate}
                className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 active:scale-95 transition-all"
              >
                <KeyRound className="h-3.5 w-3.5" />
                Nhập key kích hoạt
              </button>
            )}
          </div>
        ) : (
          <div className="px-3 pt-2.5 pb-3 space-y-2">
            {/* Suggestion chips */}
            <SuggestionChips suggestions={suggestions} onSelect={onSendMessage} disabled={requestInFlight} />
            {/* Input box */}
            <InputBar
              onSend={onSendMessage}
              disabled={requestInFlight}
              placeholder={placeholder}
              webSearchState={webSearchState}
              webSearchMode={webSearchMode}
              onWebSearchModeChange={onWebSearchModeChange}
            />
          </div>
        )}
      </div>
    </div>
  );
}
