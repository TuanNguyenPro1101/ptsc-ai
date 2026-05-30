import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Info, UserCircle2 } from 'lucide-react';
import { listPersonas, type PersonaItem } from '../api';
import { DEFAULT_PERSONA_STORAGE_KEY, readPersonaId, writePersonaId } from '../personaStorage';
import { cn } from '../lib/utils';

interface Props {
  templateSlug: string;
  storageKey?: string;
}

export function PersonaSelector({ templateSlug, storageKey = DEFAULT_PERSONA_STORAGE_KEY }: Props) {
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [selected, setSelected] = useState<string>(() => readPersonaId(storageKey));
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>('');
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    if (!templateSlug) { setPersonas([]); return () => { cancelled = true; }; }
    setLoading(true);
    setError('');
    setSelected(readPersonaId(storageKey));
    listPersonas(templateSlug)
      .then((items) => {
        if (cancelled) return;
        setPersonas(items);
        const stored = readPersonaId(storageKey);
        if (stored && !items.find((p) => p.id === stored)) {
          writePersonaId(storageKey, '');
          setSelected('');
        } else if (stored) {
          setSelected(stored);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Không tải được persona.');
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [templateSlug, storageKey]);

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  const onChange = (value: string) => {
    setSelected(value);
    writePersonaId(storageKey, value);
    setOpen(false);
  };

  if (!templateSlug || (!personas.length && !loading && !error)) return null;

  const selectedPersona = personas.find((p) => p.id === selected);
  const displayLabel = selectedPersona?.label ?? 'Neutral';
  const meaning = selectedPersona
    ? `${selectedPersona.narrative_style}${selectedPersona.focus?.length ? ` · ${selectedPersona.focus.join(', ')}` : ''}`
    : 'Insight điều hành trung lập, không thay đổi số liệu.';

  const allOptions = [
    { id: '', label: 'Neutral', description: 'Insight điều hành trung lập' },
    ...personas.map((p) => ({
      id: p.id,
      label: p.label,
      description: p.narrative_style,
    })),
  ];

  return (
    <div ref={containerRef} className="relative inline-flex items-center gap-1.5">
      {/* Custom dropdown trigger */}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={loading || personas.length === 0}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Chọn góc nhìn phân tích"
        className={cn(
          'inline-flex items-center gap-1.5 h-7 rounded-lg border px-2 text-[11px] font-semibold transition-all',
          'bg-white text-slate-700 border-slate-200',
          'hover:border-slate-300 hover:bg-slate-50 active:scale-95',
          'focus:outline-none focus:ring-2 focus:ring-cyan-200',
          'disabled:opacity-50 disabled:cursor-not-allowed',
        )}
      >
        <UserCircle2 className="h-3.5 w-3.5 text-slate-400 flex-none" />
        <span className="max-w-[100px] truncate">{displayLabel}</span>
        <ChevronDown className={cn('h-3 w-3 text-slate-400 flex-none transition-transform', open && 'rotate-180')} />
      </button>

      {/* Dropdown panel */}
      {open && (
        <div
          role="listbox"
          aria-label="Chọn góc nhìn"
          className="absolute top-full left-0 mt-1.5 z-30 w-56 rounded-xl border border-slate-200 bg-white shadow-panel overflow-hidden"
        >
          <div className="px-3 py-2 border-b border-slate-100">
            <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Góc nhìn phân tích</p>
          </div>
          <div className="py-1 max-h-52 overflow-y-auto">
            {allOptions.map((opt) => {
              const isSelected = opt.id === selected;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => onChange(opt.id)}
                  className={cn(
                    'w-full text-left px-3 py-2 transition-colors',
                    isSelected
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-700 hover:bg-slate-50',
                  )}
                >
                  <p className={cn('text-xs font-semibold leading-tight', isSelected ? 'text-white' : 'text-slate-800')}>
                    {opt.label}
                    {isSelected && <span className="ml-1.5 text-orca-amber">✓</span>}
                  </p>
                  {opt.description && (
                    <p className={cn('text-[10px] leading-snug mt-0.5 truncate', isSelected ? 'text-slate-300' : 'text-slate-400')}>
                      {opt.description}
                    </p>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Info tooltip */}
      <span
        className="group relative inline-flex"
        tabIndex={0}
        role="button"
        aria-label="Giải thích góc nhìn đang chọn"
      >
        <Info className="h-3.5 w-3.5 cursor-help text-slate-400 hover:text-slate-600 transition-colors" aria-hidden="true" />
        <span
          role="tooltip"
          className="pointer-events-none absolute right-0 top-full z-20 mt-1.5 hidden w-60 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-[11px] leading-relaxed text-slate-600 shadow-panel group-hover:block group-focus:block"
        >
          {selectedPersona && <span className="block font-bold text-slate-800 mb-0.5">{selectedPersona.label}</span>}
          {meaning}
        </span>
      </span>

      {error && <span className="text-[11px] text-rose-600">{error}</span>}
    </div>
  );
}
