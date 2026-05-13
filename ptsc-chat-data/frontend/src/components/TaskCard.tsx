import { ActionItem } from '../types';
import { createTask } from '../taskApi';
import { useState } from 'react';
import { Plus, CheckCircle2, Loader2 } from 'lucide-react';

export function TaskCard({ action }: { action: ActionItem }) {
  const [status, setStatus] = useState<'idle' | 'loading' | 'done'>('idle');

  const priorityColors = {
    high: 'text-red-600 bg-red-50 border-red-200',
    medium: 'text-amber-600 bg-amber-50 border-amber-200',
    low: 'text-slate-500 bg-slate-50 border-slate-200',
  };

  const priorityLabels = {
    high: 'Cao',
    medium: 'Trung bình',
    low: 'Thấp',
  };

  const categoryLabels = {
    task: 'Theo dõi',
    alert: 'Cảnh báo',
    report: 'Báo cáo',
  };

  const handleCreate = async () => {
    if (status !== 'idle') return;
    setStatus('loading');
    try {
      await createTask(action);
      setStatus('done');
    } catch {
      setStatus('idle');
    }
  };

  return (
    <div className="p-3 border border-slate-100 rounded-md bg-white hover:bg-slate-50 transition-colors">
      <div className="flex justify-between items-start mb-1.5">
        <span
          className={`text-[10px] font-bold px-1.5 py-0.5 rounded border uppercase tracking-wide ${priorityColors[action.priority] || priorityColors.medium}`}
        >
          {priorityLabels[action.priority]}
        </span>
        <span
          className="max-w-[96px] truncate text-[10px] font-semibold uppercase tracking-wide text-slate-400"
          title={action.target_id || categoryLabels[action.type]}
        >
          {categoryLabels[action.type]}
        </span>
      </div>

      <p className="text-xs font-semibold text-slate-800 leading-snug mb-2">
        {status === 'done' ? (
          <span className="flex items-center gap-1 text-emerald-700">
            <CheckCircle2 className="h-3.5 w-3.5 flex-none" />
            {action.title}
          </span>
        ) : (
          action.title
        )}
      </p>

      {status !== 'done' && (
        <button
          type="button"
          onClick={handleCreate}
          disabled={status === 'loading'}
          aria-label={`Tạo kế hoạch hành động: ${action.title}`}
          className="inline-flex items-center gap-1 text-[10px] font-semibold text-cyan-700 border border-cyan-200 bg-cyan-50 hover:bg-cyan-100 px-2 py-1 rounded transition-colors disabled:opacity-60"
        >
          {status === 'loading' ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <Plus className="h-3 w-3" />
          )}
          Tạo kế hoạch
        </button>
      )}
    </div>
  );
}
