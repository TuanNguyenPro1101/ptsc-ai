import { useEffect, useState } from 'react';
import { User } from 'lucide-react';
import { listPersonas, type PersonaItem } from '../api';

interface Props {
  templateSlug: string;
  storageKey?: string;
}

const DEFAULT_STORAGE_KEY = 'ptsc_persona_id';

export function PersonaSelector({ templateSlug, storageKey = DEFAULT_STORAGE_KEY }: Props) {
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [selected, setSelected] = useState<string>(() => localStorage.getItem(storageKey) || '');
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
    listPersonas(templateSlug)
      .then((items) => {
        if (cancelled) return;
        setPersonas(items);
        const stored = localStorage.getItem(storageKey) || '';
        if (stored && !items.find((p) => p.id === stored)) {
          localStorage.removeItem(storageKey);
          setSelected('');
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
    if (value) {
      localStorage.setItem(storageKey, value);
    } else {
      localStorage.removeItem(storageKey);
    }
  };

  if (!templateSlug || (!personas.length && !loading && !error)) return null;

  const labelTitle = personas.find((p) => p.id === selected)?.narrative_style || 'Chọn persona để cá nhân hoá tone/insight';

  return (
    <div className="inline-flex items-center gap-1.5" title={labelTitle}>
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
        <option value="">— Persona —</option>
        {personas.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>
      {error && <span className="text-[11px] text-rose-600">{error}</span>}
    </div>
  );
}
