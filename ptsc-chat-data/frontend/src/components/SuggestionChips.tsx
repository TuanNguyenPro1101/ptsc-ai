export function SuggestionChips({
  suggestions,
  onSelect,
  disabled,
}: {
  suggestions: string[];
  onSelect: (val: string) => void;
  disabled?: boolean;
}) {
  if (!suggestions.length) return null;

  return (
    <div className="flex flex-col" style={{ maxHeight: '112px' }}>
      <p className="text-[11px] text-slate-400 uppercase font-semibold mb-2 flex-none">Gợi ý truy vấn</p>
      <div className="flex flex-wrap gap-2 overflow-y-auto pr-1">
        {suggestions.map((text, i) => (
          <button
            type="button"
            key={i}
            disabled={disabled}
            onClick={() => onSelect(text)}
            aria-label={`Gửi gợi ý: ${text}`}
            className="text-xs px-3 py-1.5 bg-white border border-slate-200 rounded-full hover:border-cyan-400 hover:bg-cyan-50 text-slate-600 transition-colors text-left break-words min-w-0 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-slate-200 disabled:hover:bg-white"
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}
