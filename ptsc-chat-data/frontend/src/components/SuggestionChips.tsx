export function SuggestionChips({ suggestions, onSelect }: { suggestions: string[], onSelect: (val: string) => void }) {
  const groups: Record<string, string[]> = {
    'Tài chính': suggestions.filter((s) => /(doanh thu|lợi nhuận|chi phí|margin|cost|profit|revenue)/i.test(s)),
    'Dự án': suggestions.filter((s) => /(dự án|project|tiến độ|work package|wbs)/i.test(s)),
    'Nhân sự': suggestions.filter((s) => /(nhân sự|nhân viên|employee|man days|ngày công)/i.test(s)),
    'Mua sắm': suggestions.filter((s) => /(nhà thầu|vendor|po|purchase|mua sắm|procurement)/i.test(s)),
  };

  const used = new Set(Object.values(groups).flat());
  const uncategorized = suggestions.filter((s) => !used.has(s));

  if (uncategorized.length) {
    groups['Khác'] = uncategorized;
  }

  return (
    <div>
      <p className="text-[11px] text-slate-400 uppercase font-semibold mb-2">Gợi ý truy vấn</p>
      <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
        {Object.entries(groups).map(([group, items]) => {
          if (!items.length) return null;
          return (
            <div key={group}>
              <p className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold mb-1">{group}</p>
              <div className="flex flex-wrap gap-2">
                {items.map((text, i) => (
                  <button
                    type="button"
                    key={`${group}-${i}`}
                    onClick={() => onSelect(text)}
                    aria-label={`Gửi gợi ý: ${text}`}
                    className="text-xs px-3 py-1.5 bg-white border border-slate-200 rounded-full hover:border-cyan-400 hover:bg-cyan-50 text-slate-600 transition-colors"
                  >
                    {text}
                  </button>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
