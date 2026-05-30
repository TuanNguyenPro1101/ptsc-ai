import { useEffect, useRef, useState } from 'react';
import { History, MessageSquare, Pencil, Plus } from 'lucide-react';

interface Props {
  title: string;
  hasMessages: boolean;
  onRename: (newTitle: string) => void;
  onShowHistory: () => void;
  onNewChat: () => void;
  historyEnabled?: boolean;
}

export function SessionBar({ title, hasMessages, onRename, onShowHistory, onNewChat, historyEnabled = true }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(title);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!editing) setDraft(title);
  }, [title, editing]);

  useEffect(() => {
    if (editing && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [editing]);

  const displayTitle = title || (hasMessages ? 'Đoạn chat' : 'Đoạn chat mới');

  const startEdit = () => {
    if (!hasMessages) return;
    setDraft(title);
    setEditing(true);
  };

  const commit = () => {
    const trimmed = draft.trim();
    setEditing(false);
    if (trimmed && trimmed !== title) {
      onRename(trimmed);
    }
  };

  const cancel = () => {
    setEditing(false);
    setDraft(title);
  };

  return (
    <div className="flex-none flex items-center gap-2 px-3 py-2 bg-white border-b border-slate-100">
      <div className="flex items-center gap-1.5 flex-1 min-w-0 group">
        <MessageSquare className="h-3.5 w-3.5 text-slate-400 flex-none" aria-hidden="true" />
        {editing ? (
          <input
            ref={inputRef}
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === 'Enter') { e.preventDefault(); commit(); }
              else if (e.key === 'Escape') { e.preventDefault(); cancel(); }
            }}
            maxLength={200}
            aria-label="Tên đoạn chat"
            className="flex-1 min-w-0 text-xs font-semibold text-slate-800 px-1.5 py-0.5 rounded-md border border-cyan-300 bg-white focus:outline-none focus:ring-2 focus:ring-cyan-200"
          />
        ) : (
          <>
            <span
              className={`text-xs font-semibold truncate px-1 py-0.5 rounded transition-colors ${
                hasMessages ? 'text-slate-700 hover:bg-slate-100 cursor-default' : 'text-slate-400 italic'
              }`}
              title={displayTitle}
            >
              {displayTitle}
            </span>
            {hasMessages && (
              <button
                type="button"
                onClick={startEdit}
                aria-label="Đổi tên đoạn chat"
                className="opacity-0 group-hover:opacity-100 transition-opacity inline-flex h-6 w-6 items-center justify-center rounded-md text-slate-400 hover:bg-cyan-50 hover:text-cyan-700 focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:opacity-100"
              >
                <Pencil className="h-3 w-3" />
              </button>
            )}
          </>
        )}
      </div>

      <div className="flex items-center gap-0.5 flex-none">
        {historyEnabled && (
          <button
            type="button"
            onClick={onShowHistory}
            aria-label="Xem lịch sử chat"
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-500 hover:bg-cyan-50 hover:text-cyan-700 active:scale-95 transition-all focus:outline-none focus:ring-2 focus:ring-cyan-200"
          >
            <History className="h-3.5 w-3.5" />
          </button>
        )}
        <button
          type="button"
          onClick={onNewChat}
          aria-label="Tạo đoạn chat mới"
          className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-500 hover:bg-cyan-50 hover:text-cyan-700 active:scale-95 transition-all focus:outline-none focus:ring-2 focus:ring-cyan-200"
        >
          <Plus className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
