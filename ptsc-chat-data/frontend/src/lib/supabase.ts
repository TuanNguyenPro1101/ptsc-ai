import { createClient } from '@supabase/supabase-js';

const supabaseUrl = String(import.meta.env.VITE_SUPABASE_URL || '').trim();
const supabaseAnonKey = String(import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim();
const authEnabled = String(import.meta.env.VITE_AUTH_ENABLED || 'false').trim().toLowerCase() === 'true';

export const isSupabaseConfigured = authEnabled && Boolean(supabaseUrl && supabaseAnonKey);

// Supabase client — only functional when both URL and key are provided.
// In local dev without Supabase, we pass placeholder values so createClient
// doesn't throw; the client is never actually called (isSupabaseConfigured=false).
export const supabase = createClient(
  supabaseUrl || 'https://placeholder.supabase.co',
  supabaseAnonKey || 'placeholder-anon-key',
  {
    auth: {
      autoRefreshToken: true,
      persistSession: true,
      detectSessionInUrl: true,
    },
  },
);

let _accessToken: string | null = null;

// Keep token in sync so api.ts can read it synchronously
if (isSupabaseConfigured) {
  supabase.auth.onAuthStateChange((_event, session) => {
    _accessToken = session?.access_token ?? null;
  });
  supabase.auth.getSession().then(({ data }) => {
    _accessToken = data.session?.access_token ?? null;
  });
}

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
