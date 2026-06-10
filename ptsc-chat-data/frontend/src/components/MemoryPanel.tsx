import { useState, useEffect, useCallback } from 'react';
import { getUserMemory, deleteUserMemoryEntry, deleteAllUserMemory, type UserMemoryEntry } from '../api';

const KIND_LABEL: Record<string, string> = {
  kpi_affinity: 'KPI quan tâm',
  dimension_affinity: 'Chiều phân tích',
  question_pattern: 'Loại câu hỏi',
  persona_lens: 'Góc nhìn',
  followup_style: 'Cách hỏi tiếp',
};

export function MemoryPanel() {
  const [entries, setEntries] = useState<UserMemoryEntry[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setEntries(await getUserMemory());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <div className="p-6 text-ink-soft">Đang tải...</div>;

  if (!entries.length)
    return (
      <div className="p-6 text-ink-soft text-sm">
        Chưa có dữ liệu bộ nhớ. ORCA sẽ học cách bạn làm việc theo thời gian.
      </div>
    );

  return (
    <div className="p-4 flex flex-col gap-3">
      <div className="flex justify-end">
        <button
          onClick={async () => {
            await deleteAllUserMemory();
            load();
          }}
          className="text-xs text-red-500 hover:text-red-700 px-3 py-1 border border-red-200 rounded-lg"
        >
          Xóa tất cả
        </button>
      </div>
      {entries.map((e) => (
        <div
          key={e.id}
          className="flex items-center justify-between bg-white rounded-xl border border-slate-100 px-4 py-3"
        >
          <div>
            <span className="text-xs text-ink-soft">{KIND_LABEL[e.kind] || e.kind}</span>
            <p className="text-sm font-medium text-ink">{e.key}</p>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-xs text-ink-faint">{e.hits}×</span>
            <button
              onClick={async () => {
                await deleteUserMemoryEntry(e.id);
                load();
              }}
              className="text-xs text-red-400 hover:text-red-600"
            >
              Xóa
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
