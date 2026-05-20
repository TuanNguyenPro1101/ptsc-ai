export const DEFAULT_PERSONA_STORAGE_KEY = 'ptsc_persona_id';

function clean(value?: string | null): string {
  return String(value || '').trim();
}

export function buildPersonaStorageKey(orgId?: string | null, templateSlug?: string | null): string {
  const org = clean(orgId);
  const template = clean(templateSlug).toLowerCase();
  if (!org || !template) return DEFAULT_PERSONA_STORAGE_KEY;
  return `orca_persona_id:${org}:${template}`;
}

export function readPersonaId(storageKey: string = DEFAULT_PERSONA_STORAGE_KEY): string {
  const scoped = clean(localStorage.getItem(storageKey));
  if (scoped || storageKey === DEFAULT_PERSONA_STORAGE_KEY) return scoped;
  return clean(localStorage.getItem(DEFAULT_PERSONA_STORAGE_KEY));
}

export function writePersonaId(storageKey: string, personaId: string): void {
  const value = clean(personaId);
  if (value) {
    localStorage.setItem(storageKey, value);
    if (storageKey !== DEFAULT_PERSONA_STORAGE_KEY) {
      localStorage.removeItem(DEFAULT_PERSONA_STORAGE_KEY);
    }
    return;
  }
  localStorage.removeItem(storageKey);
  if (storageKey !== DEFAULT_PERSONA_STORAGE_KEY) {
    localStorage.removeItem(DEFAULT_PERSONA_STORAGE_KEY);
  }
}
