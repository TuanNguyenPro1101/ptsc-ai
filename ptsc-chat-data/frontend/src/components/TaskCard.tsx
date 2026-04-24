import { ActionItem } from '../types';
import { createTask } from '../api';
import { useState } from 'react';

export function TaskCard({ action }: { action: ActionItem }) {
  const [status, setStatus] = useState<'idle'|'loading'|'done'>('idle');

  const colors = {
    high: 'text-red-600 bg-red-50',
    medium: 'text-amber-600 bg-amber-50',
    low: 'text-slate-500 bg-slate-50',
  };

  const labels = {
    high: 'Cao',
    medium: 'Trung bình',
    low: 'Thấp'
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
    <button
      type="button"
      onClick={handleCreate} 
      className="group w-full text-left p-3 border border-slate-100 rounded-md hover:bg-slate-50 transition-all cursor-pointer"
      aria-label={`Tạo hành động: ${action.title}`}
    >
      <div className="flex justify-between items-start mb-1">
        <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded uppercase tracking-wide ${colors[action.priority] || colors.medium}`}>
          {labels[action.priority]}
        </span>
        <span className="text-[10px] text-slate-400 uppercase">
          {action.type === 'report' ? 'Report' : action.target_id || action.type}
        </span>
      </div>
      <p className="text-xs font-semibold text-slate-800 leading-snug">
        {status === 'done' ? `✅ Kế hoạch: ${action.title}` : action.title}
      </p>
    </button>
  );
}
