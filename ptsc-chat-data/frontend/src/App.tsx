import { lazy, Suspense, useEffect, useState } from 'react';
import { useAuth } from './hooks/useAuth';
import { clearWorkspaceIdentity, getStoredWorkspaceOrgId, postSignupSync } from './api';
import { CookieConsentBanner, useCookieConsent } from './components/CookieConsent';
import { isSupabaseConfigured } from './lib/supabase';
import { Loader2 } from 'lucide-react';

const AppShell = lazy(() => import('./AppShell'));
const LandingPage = lazy(() => import('./pages/LandingPage'));
const PublicInfoPage = lazy(() => import('./pages/PublicInfoPage'));
const LoginPage = lazy(async () => {
  const mod = await import('./components/LoginPage');
  return { default: mod.LoginPage };
});

const AUTH_ENABLED = String(import.meta.env.VITE_AUTH_ENABLED || 'false').trim().toLowerCase() === 'true';

function PageFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas text-ink">
      <Loader2 className="h-7 w-7 animate-spin text-rail" />
    </div>
  );
}

export default function App() {
  const { consent, accept: acceptCookies } = useCookieConsent();
  const { user, loading: authLoading } = useAuth();
  const [showLogin, setShowLogin] = useState(false);
  const [postSignupLoading, setPostSignupLoading] = useState(false);
  const [postSignupError, setPostSignupError] = useState('');
  const pathname = window.location.pathname.replace(/\/+$/, '') || '/';
  const isEnglishRoute = pathname === '/en' || pathname.startsWith('/en/');
  const isAuthCallback = pathname === '/auth/callback';
  const isSignupRoute = pathname === '/signup' || pathname === '/en/signup';
  const isMarketingRoute = pathname === '/' || pathname === '/pricing' || pathname === '/en' || pathname === '/en/pricing';
  const landingSection = pathname === '/pricing' || pathname === '/en/pricing' ? 'pricing' : undefined;
  const publicInfoPage = (
    pathname === '/legal' || pathname === '/en/legal' ||
    pathname === '/security' || pathname === '/en/security' ||
    pathname === '/privacy' || pathname === '/en/privacy' ||
    pathname === '/terms' || pathname === '/en/terms' ||
    pathname === '/legal/privacy' || pathname === '/legal/terms' || pathname === '/legal/dpa'
  );
  const publicInfoSection = (
    pathname === '/security' || pathname === '/en/security' ? 'security'
    : pathname === '/privacy' || pathname === '/en/privacy' || pathname === '/legal/privacy' ? 'privacy'
    : pathname === '/terms' || pathname === '/en/terms' || pathname === '/legal/terms' ? 'terms'
    : pathname === '/legal/dpa' ? 'dpa'
    : undefined
  ) as 'security' | 'privacy' | 'terms' | 'dpa' | undefined;
  const cookieBanner = consent === null ? <CookieConsentBanner onAccept={acceptCookies} /> : null;

  useEffect(() => {
    if (!(AUTH_ENABLED && isSupabaseConfigured)) return;
    if (authLoading) return;

    if (!user) {
      clearWorkspaceIdentity();
      setPostSignupLoading(false);
      setPostSignupError('');
      return;
    }

    const shouldSync = isAuthCallback || !getStoredWorkspaceOrgId();
    if (!shouldSync) {
      setPostSignupLoading(false);
      setPostSignupError('');
      return;
    }

    let cancelled = false;
    setPostSignupLoading(true);
    setPostSignupError('');

    postSignupSync()
      .catch((error) => {
        if (!cancelled) {
          setPostSignupError(error instanceof Error ? error.message : 'Không thể hoàn tất khởi tạo workspace.');
        }
      })
      .finally(() => {
        if (!cancelled) {
          setPostSignupLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [authLoading, isAuthCallback, user]);

  // Auth callback: magic link and OAuth both land here after Supabase redirect.
  // detectSessionInUrl processes the token automatically; we forward authenticated
  // users into the app shell.  If postSignupSync failed (network/timeout), we still
  // forward to /workspace — AppShell will retry loadWorkspaceState and surface any
  // error there rather than stranding an authenticated user at /signup.
  if (isAuthCallback) {
    if (authLoading || postSignupLoading) return <PageFallback />;
    if (user) {
      window.location.replace('/workspace');
      return <PageFallback />;
    }
    window.location.replace('/signup');
    return <PageFallback />;
  }

  if (isSignupRoute) {
    // Already authenticated — send straight to the app
    if (AUTH_ENABLED && isSupabaseConfigured && !authLoading && !postSignupLoading && user && !postSignupError) {
      window.location.replace('/workspace');
      return <PageFallback />;
    }
    return (
      <>
        <Suspense fallback={<PageFallback />}>
          <LoginPage />
        </Suspense>
        {cookieBanner}
      </>
    );
  }

  if (isMarketingRoute) {
    // Authenticated user on home page (e.g. magic link lands here) → go to app
    if (AUTH_ENABLED && isSupabaseConfigured && !authLoading && !postSignupLoading && user && !postSignupError && pathname === '/') {
      window.location.replace('/workspace');
      return <PageFallback />;
    }
    return (
      <>
        <Suspense fallback={<PageFallback />}>
          {showLogin ? (
            <LoginPage />
          ) : (
            <LandingPage
              initialLang={isEnglishRoute ? 'en' : 'vi'}
              initialSection={landingSection}
              onCta={() => { window.location.href = isEnglishRoute ? '/en/signup' : '/signup'; }}
              onSignIn={() => setShowLogin(true)}
            />
          )}
        </Suspense>
        {cookieBanner}
      </>
    );
  }

  if (publicInfoPage) {
    return (
      <>
        <Suspense fallback={<PageFallback />}>
          {showLogin ? (
            <LoginPage />
          ) : (
            <PublicInfoPage
              lang={isEnglishRoute ? 'en' : 'vi'}
              initialSection={publicInfoSection}
              onCta={() => { window.location.href = isEnglishRoute ? '/en/signup' : '/signup'; }}
              onSignIn={() => setShowLogin(true)}
            />
          )}
        </Suspense>
        {cookieBanner}
      </>
    );
  }

  if (AUTH_ENABLED && isSupabaseConfigured) {
    if (authLoading || postSignupLoading) {
      return <PageFallback />;
    }
    if (!user) {
      return (
        <Suspense fallback={<PageFallback />}>
          {showLogin ? (
            <LoginPage />
          ) : (
            <LandingPage onCta={() => setShowLogin(true)} onSignIn={() => setShowLogin(true)} />
          )}
        </Suspense>
      );
    }
  }

  return (
    <>
      <Suspense fallback={<PageFallback />}>
        <AppShell
          showSignOut={AUTH_ENABLED && isSupabaseConfigured && Boolean(user)}
          userEmail={user?.email ?? null}
        />
      </Suspense>
      {cookieBanner}
    </>
  );
}
