import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { supabase } from '../lib/supabase';
import { syncAuthSeo } from '../lib/seo';

type Mode = 'magic_link' | 'sent';

export function LoginPage() {
  const [email, setEmail] = useState('');
  const [mode, setMode] = useState<Mode>('magic_link');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    syncAuthSeo('/signup');
  }, []);

  async function handleMagicLink(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setLoading(true);
    setError('');
    try {
      const { error: err } = await supabase.auth.signInWithOtp({
        email: email.trim(),
        options: {
          emailRedirectTo: `${window.location.origin}/auth/callback`,
        },
      });
      if (err) throw err;
      setMode('sent');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể gửi magic link.');
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogle() {
    setError('');
    const { error: err } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${window.location.origin}/auth/callback`,
      },
    });
    if (err) setError(err.message);
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas,#f8fbfd)] p-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 shadow-xl">
        <div className="mb-6 text-center">
          <img src="/assets/logo-orca-512.png" alt="ORCA" className="mx-auto mb-4 h-14 w-14 rounded-full object-cover" />
          <h1 className="text-xl font-bold text-slate-900">ORCA Intelligence</h1>
          <p className="mt-1 text-sm text-slate-500">Analytics & Insights</p>
        </div>

        {mode === 'sent' ? (
          <div className="text-center">
            <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100">
              <span className="text-2xl">✉️</span>
            </div>
            <p className="font-semibold text-slate-900">Kiểm tra email của bạn</p>
            <p className="mt-2 text-sm text-slate-600">
              Chúng tôi đã gửi magic link tới <strong>{email}</strong>. Nhấn vào link để đăng nhập.
            </p>
            <button
              type="button"
              onClick={() => setMode('magic_link')}
              className="mt-4 text-sm text-cyan-600 hover:underline"
            >
              Dùng email khác
            </button>
          </div>
        ) : (
          <>
            <form onSubmit={handleMagicLink} className="space-y-3">
              <div>
                <label htmlFor="email" className="block text-sm font-medium text-slate-700 mb-1">
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="ban@congty.vn"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-cyan-400 focus:outline-none focus:ring-1 focus:ring-cyan-400"
                  aria-describedby={error ? 'login-error' : undefined}
                />
              </div>
              <button
                type="submit"
                disabled={loading || !email.trim()}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                Gửi magic link
              </button>
            </form>

            <div className="my-4 flex items-center gap-3">
              <div className="h-px flex-1 bg-slate-200" />
              <span className="text-xs text-slate-400">hoặc</span>
              <div className="h-px flex-1 bg-slate-200" />
            </div>

            <button
              type="button"
              onClick={handleGoogle}
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
            >
              <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
              </svg>
              Đăng nhập với Google
            </button>

            {error && (
              <p id="login-error" role="alert" className="mt-3 text-xs text-rose-600">
                {error}
              </p>
            )}
          </>
        )}

        <div className="mt-6 text-center space-y-1.5">
          <p className="text-[11px] text-slate-400">ORCA Intelligence © 2026 · The Geng Co., Ltd.</p>
          <div className="flex items-center justify-center gap-3 text-[11px]">
            <a href="/privacy" className="text-slate-400 hover:text-cyan-600 transition-colors">Privacy Policy</a>
            <span className="text-slate-300">·</span>
            <a href="/terms" className="text-slate-400 hover:text-cyan-600 transition-colors">Terms of Service</a>
            <span className="text-slate-300">·</span>
            <a href="/legal/dpa" className="text-slate-400 hover:text-cyan-600 transition-colors">DPA</a>
          </div>
        </div>
      </div>
    </div>
  );
}
