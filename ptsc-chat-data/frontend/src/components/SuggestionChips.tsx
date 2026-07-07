export function SuggestionChips({
  suggestions,
  onSelect,
  disabled = false,
}: {
  suggestions: string[];
  onSelect: (val: string) => void;
  disabled?: boolean;
}) {
  if (!suggestions.length) return null;

  return (
    <div className="flex flex-col" style={{ maxHeight: '108px' }}>
      <p className="text-[10px] text-slate-400 uppercase font-bold tracking-wider mb-1.5 flex-none">
        Gợi ý
      </p>
      <div className="flex flex-wrap gap-1.5 overflow-y-auto pr-1">
        {suggestions.map((text, i) => (
          <button
            type="button"
            key={i}
            onClick={() => onSelect(text)}
            disabled={disabled}
            aria-label={`Gửi gợi ý: ${text}`}
            className="text-xs px-2.5 py-1.5 bg-white border border-slate-200 rounded-lg hover:border-cyan-400 hover:bg-cyan-50 hover:text-cyan-800 text-slate-600 active:scale-95 transition-all text-left break-words min-w-0 shadow-sm hover:shadow disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-slate-200 disabled:hover:bg-white disabled:hover:text-slate-600"
          >
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="text-[10px]">✦</span>
              <span className="leading-snug">{text}</span>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
