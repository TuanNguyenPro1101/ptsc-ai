import { useEffect, useState } from 'react';
import { Info, User } from 'lucide-react';
import { listPersonas, type PersonaItem } from '../api';
import { DEFAULT_PERSONA_STORAGE_KEY, readPersonaId, writePersonaId } from '../personaStorage';

interface Props {
  templateSlug: string;
  storageKey?: string;
}

export function PersonaSelector({ templateSlug, storageKey = DEFAULT_PERSONA_STORAGE_KEY }: Props) {
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [selected, setSelected] = useState<string>(() => readPersonaId(storageKey));
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>('');

  useEffect(() => {
    let cancelled = false;
    if (!templateSlug) {
      setPersonas([]);
      return () => {
        cancelled = true;
      };
    }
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
          writePersonaId(storageKey, stored);
          setSelected(stored);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Không tải được persona.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [templateSlug, storageKey]);

  const onChange = (value: string) => {
    setSelected(value);
    writePersonaId(storageKey, value);
  };

  if (!templateSlug || (!personas.length && !loading && !error)) return null;

  const selectedPersona = personas.find((p) => p.id === selected);
  const meaning = selectedPersona
    ? `${selectedPersona.narrative_style}${
        selectedPersona.focus?.length ? ` · Tập trung: ${selectedPersona.focus.join(', ')}` : ''
      }`
    : 'Neutral / Executive: insight điều hành trung lập, không thay đổi số liệu.';

  return (
    <div className="inline-flex items-center gap-1.5">
      <User className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
      <label htmlFor="persona-selector" className="sr-only">
        Persona
      </label>
      <select
        id="persona-selector"
        value={selected}
        onChange={(e) => onChange(e.target.value)}
        disabled={loading || personas.length === 0}
        className="h-7 max-w-[180px] truncate rounded border border-slate-200 bg-white px-1.5 text-[12px] text-slate-700 focus:outline-none focus:ring-2 focus:ring-cyan-200 disabled:bg-slate-50 disabled:text-slate-400"
      >
        <option value="">Neutral / Executive</option>
        {personas.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>
      {/* Bubble explaining what the selected persona does — opens on hover or keyboard focus */}
      <span
        className="group relative inline-flex"
        tabIndex={0}
        role="button"
        aria-label="Giải thích góc nhìn đang chọn"
      >
        <Info className="h-3.5 w-3.5 cursor-help text-slate-400 hover:text-slate-600" aria-hidden="true" />
        <span
          role="tooltip"
          className="pointer-events-none absolute right-0 top-full z-20 mt-1.5 hidden w-64 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600 shadow-lg group-hover:block group-focus:block"
        >
          {selectedPersona && <span className="block font-semibold text-slate-800">{selectedPersona.label}</span>}
          {meaning}
        </span>
      </span>
      {error && <span className="text-[11px] text-rose-600">{error}</span>}
    </div>
  );
}
