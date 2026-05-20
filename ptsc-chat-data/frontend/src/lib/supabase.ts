import { createClient } from '@supabase/supabase-js';

const supabaseUrl = String(import.meta.env.VITE_SUPABASE_URL || '');
const supabaseAnonKey = String(import.meta.env.VITE_SUPABASE_ANON_KEY || '');

export const supabase = createClient(supabaseUrl, supabaseAnonKey, {
  auth: {
    autoRefreshToken: true,
    persistSession: true,
    detectSessionInUrl: true,
  },
});

let _accessToken: string | null = null;

// Keep token in sync so api.ts can read it synchronously
supabase.auth.onAuthStateChange((_event, session) => {
  _accessToken = session?.access_token ?? null;
});
supabase.auth.getSession().then(({ data }) => {
  _accessToken = data.session?.access_token ?? null;
});

export function getAccessToken(): string | null {
  return _accessToken;
}

/**
 * Force a session refresh and return a fresh access token. Used to recover
 * from an expired cached token (e.g. tab idle past the 1h token lifetime)
 * before gotrue's background auto-refresh has run. Returns null if the
 * refresh token is also dead — gotrue then emits SIGNED_OUT and the app
 * falls back to the login screen.
 */
export async function refreshAccessToken(): Promise<string | null> {
  try {
    const { data, error } = await supabase.auth.refreshSession();
    if (error) return null;
    _accessToken = data.session?.access_token ?? null;
    return _accessToken;
  } catch {
    return null;
  }
}

export const isSupabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey);
