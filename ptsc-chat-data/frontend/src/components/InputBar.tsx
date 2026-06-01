import { useEffect, useRef, useState } from 'react';
import { ArrowUp, Globe, Loader2, Lock } from 'lucide-react';

import type { OrgFeatureSettingState, WebSearchMode } from '../types';

interface InputBarProps {
  onSend: (val: string, opts?: { webSearchMode?: WebSearchMode }) => void;
  disabled?: boolean;
  placeholder?: string;
  webSearchState?: OrgFeatureSettingState | null;
  webSearchMode?: WebSearchMode;
  onWebSearchModeChange?: (mode: WebSearchMode) => void;
}

function webSearchHelperText(
  featureState?: OrgFeatureSettingState | null,
  webSearchMode: WebSearchMode = 'off',
): string {
  if (!featureState) {
    return 'Bạn có thể gửi câu hỏi bằng dữ liệu nội bộ của workspace.';
  }
  if (!featureState.allowed) {
    return featureState.locked_reason || `Web Search chỉ mở cho ${featureState.required_tiers.map((item) => item.charAt(0).toUpperCase() + item.slice(1)).join(' / ')}.`;
  }
  if (!featureState.enabled) {
    return 'Workspace admin đang tắt Web Search.';
  }
  if (webSearchMode === 'off') {
    return 'Câu hỏi này sẽ chỉ dùng dữ liệu nội bộ trong workspace.';
  }
  return 'ORCA sẽ kết hợp thêm nguồn web bên ngoài cho câu hỏi này.';
}

export function InputBar({
  onSend,
  disabled,
  placeholder,
  webSearchState,
  webSearchMode = 'off',
  onWebSearchModeChange,
}: InputBarProps) {
  const [val, setVal] = useState('');
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (textRef.current) {
      textRef.current.style.height = 'auto';
      textRef.current.style.height =
        Math.min(textRef.current.scrollHeight, 140) + 'px';
    }
  }, [val]);

  const canInteractWithWebSearch = Boolean(webSearchState?.allowed && webSearchState?.enabled && onWebSearchModeChange);
  const webSearchOn = canInteractWithWebSearch && webSearchMode !== 'off';

  const handleSend = () => {
    if (!val.trim() || disabled) return;
    onSend(val, { webSearchMode });
    setVal('');
    if (textRef.current) textRef.current.style.height = 'auto';
  };

  const canSend = Boolean(val.trim()) && !disabled;

  return (
    <div className="w-full space-y-2">
      <div className="relative w-full">
        <label htmlFor="ptsc-chat-input" className="sr-only">
          Nhập câu hỏi phân tích dữ liệu
        </label>
        <textarea
          id="ptsc-chat-input"
          ref={textRef}
          rows={1}
          value={val}
          onChange={(e) => setVal(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              handleSend();
            }
          }}
          placeholder={
            placeholder || 'Hỏi về doanh thu, chi phí, vận hành hoặc KPI...'
          }
          disabled={disabled}
          aria-label="Ô nhập câu hỏi phân tích dữ liệu"
          className="w-full min-h-[52px] bg-slate-50 border border-slate-200 rounded-xl py-3 pl-4 pr-12 text-sm focus:outline-none focus:border-cyan-400 resize-none disabled:opacity-60 transition-all placeholder:text-slate-400 leading-relaxed"
        />
        <button
          type="button"
          onClick={handleSend}
          disabled={!canSend}
          aria-label="Gửi câu hỏi"
          className={`absolute right-2.5 bottom-2.5 inline-flex items-center justify-center h-7 w-7 rounded-lg transition-all ${
            canSend
              ? 'bg-[var(--accent-navy)] text-white hover:bg-[#0e2d47] active:scale-90 shadow-sm'
              : 'bg-slate-200 text-slate-400 cursor-not-allowed'
          }`}
        >
          {disabled ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <ArrowUp className="w-3.5 h-3.5" />
          )}
        </button>
      </div>

      <div className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
        <div className="flex min-w-0 items-start gap-2">
          <button
            type="button"
            disabled={!canInteractWithWebSearch}
            onClick={() => onWebSearchModeChange?.(webSearchOn ? 'off' : 'auto')}
            aria-pressed={webSearchOn}
            className={`inline-flex min-h-[32px] shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11px] font-semibold transition-all ${
              webSearchOn
                ? 'border-sky-200 bg-sky-100 text-sky-800'
                : canInteractWithWebSearch
                  ? 'border-slate-200 bg-white text-slate-600 hover:border-sky-200 hover:text-sky-700'
                  : 'border-slate-200 bg-white text-slate-400 cursor-not-allowed'
            }`}
            data-testid="web-search-toggle"
          >
            {webSearchState?.allowed ? (
              <Globe className="h-3.5 w-3.5" />
            ) : (
              <Lock className="h-3.5 w-3.5" />
            )}
            {webSearchOn ? 'Web bật' : 'Web tắt'}
          </button>
          <p className="min-w-0 text-[11px] leading-relaxed text-slate-500">
            {webSearchHelperText(webSearchState, webSearchMode)}
          </p>
        </div>
      </div>
    </div>
  );
}
