export function SuggestionChips({ suggestions, onSelect }: { suggestions: string[], onSelect: (val: string) => void }) {
  return (
    <div>
      <p className="text-[11px] text-slate-400 uppercase font-semibold mb-2">Gợi ý truy vấn</p>
      <div className="flex flex-wrap gap-2">
        {suggestions.map((text, i) => (
          <button
            type="button"
            key={i}
            onClick={() => onSelect(text)}
            aria-label={`Gửi gợi ý: ${text}`}
            className="text-xs px-3 py-1.5 bg-white border border-slate-200 rounded-full hover:border-indigo-400 text-slate-600 transition-colors"
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}
