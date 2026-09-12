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
    const el = textRef.current;
    if (!el) return;
    el.style.height = 'auto';
    // An empty box must sit at its one-line minimum. A long placeholder wraps in
    // a narrow chat column, so sizing to scrollHeight would inflate the composer
    // before the user has typed anything.
    if (!val) return;
    el.style.height = Math.min(el.scrollHeight, 140) + 'px';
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
    <div className="w-full">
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
            placeholder || 'Nhập câu hỏi về dữ liệu trong workspace...'
          }
          disabled={disabled}
          aria-label="Ô nhập câu hỏi phân tích dữ liệu"
          className="w-full min-h-[52px] bg-slate-50 border border-slate-200 rounded-xl py-3 pl-4 pr-20 text-sm focus:outline-none focus:border-cyan-400 resize-none disabled:opacity-60 transition-all placeholder:text-slate-400 leading-relaxed"
        />
        {/* Web Search toggle — slim icon beside send; animates its on/off state */}
        {onWebSearchModeChange && (
          <button
            type="button"
            disabled={!canInteractWithWebSearch}
            onClick={() => onWebSearchModeChange?.(webSearchOn ? 'off' : 'auto')}
            aria-pressed={webSearchOn}
            aria-label={webSearchOn ? 'Tắt tìm kiếm web' : 'Bật tìm kiếm web'}
            title={webSearchHelperText(webSearchState, webSearchMode)}
            data-testid="web-search-toggle"
            className={`absolute right-11 bottom-2.5 inline-flex items-center justify-center h-7 w-7 rounded-lg transition-all duration-300 ${
              webSearchOn
                ? 'bg-sky-100 text-sky-600 ring-2 ring-sky-300/70 scale-105'
                : canInteractWithWebSearch
                  ? 'text-slate-400 hover:text-sky-600 hover:bg-slate-100'
                  : 'text-slate-300 cursor-not-allowed'
            }`}
          >
            {/* live halo while active */}
            {webSearchOn && (
              <span className="absolute inset-0 rounded-lg bg-sky-300/30 animate-ping" aria-hidden />
            )}
            {webSearchState && !webSearchState.allowed ? (
              <Lock className="relative z-10 h-3.5 w-3.5" />
            ) : (
              <Globe
                className={`relative z-10 h-3.5 w-3.5 transition-transform duration-500 ${webSearchOn ? 'rotate-[360deg]' : ''}`}
              />
            )}
          </button>
        )}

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
    </div>
  );
}
