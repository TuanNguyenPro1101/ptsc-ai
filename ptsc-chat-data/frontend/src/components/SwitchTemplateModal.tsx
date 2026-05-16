import { useEffect, useRef, useState } from 'react';
import type { TemplateCatalogEntry } from '../types';

interface Props {
  currentTemplate: TemplateCatalogEntry | null;
  nextTemplate: TemplateCatalogEntry;
  orgSlug: string;
  applying: boolean;
  onConfirm: (mode: 'fresh' | 'keep') => void;
  onClose: () => void;
}

export default function SwitchTemplateModal({
  currentTemplate,
  nextTemplate,
  orgSlug,
  applying,
  onConfirm,
  onClose,
}: Props) {
  const [mode, setMode] = useState<'fresh' | 'keep'>('fresh');
  const [slugInput, setSlugInput] = useState('');
  const backdropRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const confirmed = slugInput.trim() === orgSlug;

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    inputRef.current?.focus();
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  function handleBackdropClick(e: React.MouseEvent) {
    if (e.target === backdropRef.current) onClose();
  }

  return (
    <div
      ref={backdropRef}
      onClick={handleBackdropClick}
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-lg rounded-2xl bg-paper shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-5">
          <div>
            <h2 className="text-base font-bold text-ink">Switch industry template</h2>
            <p className="mt-0.5 text-sm text-slate-500">
              {currentTemplate ? (
                <><span className="font-medium">{currentTemplate.name}</span> → <span className="font-medium">{nextTemplate.name}</span></>
              ) : (
                <span className="font-medium">{nextTemplate.name}</span>
              )}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close"
          >
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
              <path d="M14 4L4 14M4 4l10 10" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
            </svg>
          </button>
        </div>

        {/* Warning */}
        <div className="mx-6 mt-5 flex gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
          <span className="mt-0.5 flex-shrink-0 text-amber-500">⚠</span>
          <p className="text-sm text-amber-800">
            Schema mới có thể không tương thích với data đã upload. Chọn cách xử lý dữ liệu cũ bên dưới.
          </p>
        </div>

        {/* Mode options */}
        <div className="mt-4 space-y-2.5 px-6">
          <label className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 transition ${mode === 'fresh' ? 'border-rail bg-rail/5' : 'border-slate-200 hover:border-slate-300'}`}>
            <input
              type="radio"
              name="mode"
              value="fresh"
              checked={mode === 'fresh'}
              onChange={() => setMode('fresh')}
              className="mt-0.5 accent-rail"
            />
            <div>
              <p className="text-sm font-semibold text-ink">Start fresh <span className="ml-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold uppercase text-emerald-700">Recommended</span></p>
              <p className="mt-0.5 text-xs text-slate-500">Xóa schema cũ, khởi tạo lại schema mới. Dữ liệu uploaded sẽ bị mất nhưng org, members, billing và feedback được giữ lại.</p>
            </div>
          </label>

          <label className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 transition ${mode === 'keep' ? 'border-rail bg-rail/5' : 'border-slate-200 hover:border-slate-300'}`}>
            <input
              type="radio"
              name="mode"
              value="keep"
              checked={mode === 'keep'}
              onChange={() => setMode('keep')}
              className="mt-0.5 accent-rail"
            />
            <div>
              <p className="text-sm font-semibold text-ink">Keep my data <span className="ml-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold uppercase text-slate-600">Advanced</span></p>
              <p className="mt-0.5 text-xs text-slate-500">Chỉ swap metrics và sample corpus. Data đã upload được giữ nhưng queries có thể fail nếu schema khác với template mới.</p>
            </div>
          </label>
        </div>

        {/* Confirmation */}
        <div className="mt-5 px-6">
          <label className="block text-xs font-semibold text-slate-700">
            Nhập tên workspace để xác nhận:&nbsp;
            <span className="font-mono text-slate-400">{orgSlug}</span>
          </label>
          <input
            ref={inputRef}
            type="text"
            value={slugInput}
            onChange={(e) => setSlugInput(e.target.value)}
            placeholder={orgSlug}
            className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-mono outline-none transition focus:border-rail focus:ring-1 focus:ring-rail/30"
          />
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-3 border-t border-slate-100 px-6 py-4 mt-5">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!confirmed || applying}
            onClick={() => onConfirm(mode)}
            className="rounded-xl bg-rail px-4 py-2 text-sm font-semibold text-orca-amber transition hover:bg-rail/90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {applying ? 'Switching…' : `Switch to ${nextTemplate.name}`}
          </button>
        </div>
      </div>
    </div>
  );
}
