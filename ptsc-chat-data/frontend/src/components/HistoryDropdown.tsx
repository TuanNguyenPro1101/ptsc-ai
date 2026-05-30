import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Pencil, Trash2, X } from 'lucide-react';
import { ChatSessionSummary } from '../types';

interface Props {
  sessions: ChatSessionSummary[];
  currentSessionId: string;
  onSelect: (id: string) => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onClose: () => void;
}

function formatRelative(iso: string): string {
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return '';
  const diffMs = Date.now() - ts;
  const minutes = Math.floor(diffMs / 60000);
  if (minutes < 1) return 'vừa xong';
  if (minutes < 60) return `${minutes} phút trước`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} giờ trước`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} ngày trước`;
  return new Date(iso).toLocaleDateString('vi-VN');
}

type Bucket = 'today' | 'yesterday' | 'week' | 'older';

function bucketOf(iso: string): Bucket {
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return 'older';
  const diffMs = Date.now() - ts;
  const days = diffMs / (1000 * 60 * 60 * 24);
  if (days < 1) return 'today';
  if (days < 2) return 'yesterday';
  if (days < 7) return 'week';
  return 'older';
}

const BUCKET_LABELS: Record<Bucket, string> = {
  today: 'Hôm nay',
  yesterday: 'Hôm qua',
  week: '7 ngày qua',
  older: 'Cũ hơn',
};

interface ConfirmDeleteProps {
  title: string;
  onConfirm: () => void;
  onCancel: () => void;
}

function ConfirmDeleteModal({ title, onConfirm, onCancel }: ConfirmDeleteProps) {
  return (
    <div className="absolute inset-0 z-[60] flex items-center justify-center bg-black/40" role="dialog" aria-modal="true">
      <div className="bg-white rounded-xl shadow-xl border border-slate-200 p-5 mx-4 w-full max-w-xs">
        <div className="flex items-start justify-between mb-3">
          <h3 className="text-sm font-bold text-slate-900">Xóa đoạn chat?</h3>
          <button type="button" onClick={onCancel} className="text-slate-400 hover:text-slate-600 -mt-0.5 -mr-1" aria-label="Đóng">
            <X className="h-4 w-4" />
          </button>
        </div>
        <p className="text-xs text-slate-500 leading-relaxed mb-4">
          Đoạn chat "<span className="font-semibold text-slate-700">{title}</span>" sẽ bị xóa vĩnh viễn. Hành động này không thể hoàn tác.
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

export function HistoryDropdown({
  sessions,
  currentSessionId,
  onSelect,
  onRename,
  onDelete,
  onClose,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [pendingDelete, setPendingDelete] = useState<ChatSessionSummary | null>(null);
  const editInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (!containerRef.current) return;
      if (!containerRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKey);
    };
  }, [onClose]);

  useEffect(() => {
    if (editingId && editInputRef.current) {
      editInputRef.current.focus();
      editInputRef.current.select();
    }
  }, [editingId]);

  const grouped = useMemo(() => {
    const groups: Record<Bucket, ChatSessionSummary[]> = { today: [], yesterday: [], week: [], older: [] };
    for (const s of sessions) {
      groups[bucketOf(s.updated_at)].push(s);
    }
    return groups;
  }, [sessions]);

  const startEdit = (session: ChatSessionSummary) => {
    setEditingId(session.id);
    setDraft(session.title);
  };

  const commitEdit = () => {
    if (!editingId) return;
    const trimmed = draft.trim();
    const original = sessions.find((s) => s.id === editingId);
    if (trimmed && original && trimmed !== original.title) {
      onRename(editingId, trimmed);
    }
    setEditingId(null);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setDraft('');
  };

  const renderItem = (session: ChatSessionSummary) => {
    const isCurrent = session.id === currentSessionId;
    const isEditing = editingId === session.id;

    return (
      <div
        key={session.id}
        className={`group relative flex items-center gap-2 px-3 py-2.5 transition-all ${
          isCurrent ? 'bg-cyan-50 border-l-2 border-cyan-500' : 'hover:bg-slate-50 border-l-2 border-transparent'
        }`}
      >
        <button
          type="button"
          onClick={() => {
            if (isEditing) return;
            onSelect(session.id);
          }}
          disabled={isEditing}
          className="flex-1 min-w-0 text-left"
        >
          {isEditing ? (
            <input
              ref={editInputRef}
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onClick={(e) => e.stopPropagation()}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === 'Enter') {
                  e.preventDefault();
                  commitEdit();
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  cancelEdit();
                }
              }}
              maxLength={200}
              aria-label="Tên đoạn chat"
              className="w-full text-sm font-semibold text-slate-800 px-1.5 py-0.5 rounded border border-cyan-300 bg-white focus:outline-none focus:ring-2 focus:ring-cyan-200"
            />
          ) : (
            <>
              <p className="text-sm font-semibold text-slate-800 truncate" title={session.title}>
                {session.title}
              </p>
              <p className="text-[10px] text-slate-400 mt-0.5">
                {formatRelative(session.updated_at)} · {session.message_count} tin nhắn
              </p>
            </>
          )}
        </button>

        <div className={`flex items-center gap-0.5 flex-none ${isEditing ? '' : 'opacity-0 group-hover:opacity-100 transition-opacity'}`}>
          {isEditing ? (
            <>
              <button
                type="button"
                onClick={commitEdit}
                aria-label="Xác nhận đổi tên"
                className="inline-flex h-6 w-6 items-center justify-center rounded text-emerald-600 hover:bg-emerald-50"
              >
                <Check className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={cancelEdit}
                aria-label="Hủy đổi tên"
                className="inline-flex h-6 w-6 items-center justify-center rounded text-slate-500 hover:bg-slate-100"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  startEdit(session);
                }}
                aria-label={`Đổi tên đoạn chat: ${session.title}`}
                title="Đổi tên"
                className="inline-flex h-6 w-6 items-center justify-center rounded text-slate-500 hover:bg-cyan-50 hover:text-cyan-700"
              >
                <Pencil className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setPendingDelete(session);
                }}
                aria-label={`Xóa đoạn chat: ${session.title}`}
                title="Xóa đoạn chat"
                className="inline-flex h-6 w-6 items-center justify-center rounded text-slate-500 hover:bg-red-50 hover:text-red-600"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </>
          )}
        </div>
      </div>
    );
  };

  return (
    <div
      ref={containerRef}
      className="absolute top-full right-2 mt-1.5 w-[340px] max-h-[420px] overflow-y-auto bg-white border border-slate-200 rounded-xl shadow-panel z-40"
      role="menu"
      aria-label="Lịch sử trò chuyện"
    >
      <div className="sticky top-0 bg-white/95 backdrop-blur border-b border-slate-100 px-3 py-2.5 flex items-center justify-between rounded-t-xl">
        <h3 className="text-[11px] font-bold text-slate-700 uppercase tracking-widest">Lịch sử</h3>
        <span className="text-[10px] text-slate-400 font-medium">{sessions.length} đoạn</span>
      </div>

      {sessions.length === 0 ? (
        <div className="p-6 text-center text-xs text-slate-400">Chưa có đoạn chat nào được lưu.</div>
      ) : (
        <div>
          {(Object.keys(grouped) as Bucket[]).map((bucket) => {
            const items = grouped[bucket];
            if (!items.length) return null;
            return (
              <div key={bucket}>
                <p className="px-3 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                  {BUCKET_LABELS[bucket]}
                </p>
                {items.map(renderItem)}
              </div>
            );
          })}
        </div>
      )}

      {pendingDelete && (
        <ConfirmDeleteModal
          title={pendingDelete.title}
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => {
            onDelete(pendingDelete.id);
            setPendingDelete(null);
          }}
        />
      )}
    </div>
  );
}
