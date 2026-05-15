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

export const isSupabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey);
