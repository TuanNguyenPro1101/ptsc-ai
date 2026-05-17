import { lazy, Suspense, useEffect, useState } from 'react';
import { useChat } from './hooks/useChat';
import { useAuth } from './hooks/useAuth';
import { ChatPanel } from './components/ChatPanel';
import { WorkspaceStatusCard } from './components/WorkspaceStatusCard';
import { WorkspaceSetupPanel } from './components/WorkspaceSetupPanel';
import { TrialBanner } from './components/TrialBanner';
import { UpgradeBanner } from './components/UpgradeBanner';
import { UsageDashboard } from './components/UsageDashboard';
import { CookieConsentBanner, useCookieConsent } from './components/CookieConsent';
import { LoginPage } from './components/LoginPage';
import LandingPage from './pages/LandingPage';
import PublicInfoPage from './pages/PublicInfoPage';
import LegalDocPage from './pages/LegalDocPage';
import { getCurrentOrg, getCurrentOrgUsage } from './api';
import { supabase, isSupabaseConfigured } from './lib/supabase';
import type { OrgSummaryResponse, OrgUsageResponse } from './types';
import { Activity, BarChart2, Database, Loader2, MessageSquare, Sparkles, X } from 'lucide-react';

const ResultPanel = lazy(async () => {
  const mod = await import('./components/ResultPanel');
  return { default: mod.ResultPanel };
});

const AUTH_ENABLED = String(import.meta.env.VITE_AUTH_ENABLED || 'false').trim().toLowerCase() === 'true';

export default function App() {
  const { consent, accept: acceptCookies } = useCookieConsent();
  const { user, loading: authLoading } = useAuth();
  const [showLogin, setShowLogin] = useState(false);
  const pathname = window.location.pathname.replace(/\/+$/, '') || '/';
  const isEnglishRoute = pathname === '/en' || pathname.startsWith('/en/');
  const isSignupRoute = pathname === '/signup' || pathname === '/en/signup';
  const isMarketingRoute = pathname === '/' || pathname === '/pricing' || pathname === '/en' || pathname === '/en/pricing';
  const landingSection = pathname === '/pricing' || pathname === '/en/pricing' ? 'pricing' : undefined;
  const publicInfoPage = (
    pathname === '/security' || pathname === '/en/security' ? 'security'
    : pathname === '/privacy' || pathname === '/en/privacy' ? 'privacy'
    : pathname === '/terms' || pathname === '/en/terms' ? 'terms'
    : null
  );
  const legalDocPage = (
    pathname === '/legal/privacy' ? 'privacy'
    : pathname === '/legal/terms' ? 'terms'
    : pathname === '/legal/dpa' ? 'dpa'
    : null
  ) as 'privacy' | 'terms' | 'dpa' | null;
  const [isMobileChatOpen, setIsMobileChatOpen] = useState(false);
  const [workspaceOrg, setWorkspaceOrg] = useState<OrgSummaryResponse | null>(null);
  const [workspaceUsage, setWorkspaceUsage] = useState<OrgUsageResponse | null>(null);
  const [workspaceLoading, setWorkspaceLoading] = useState(false);
  const [workspaceError, setWorkspaceError] = useState('');
  const [showUsageDashboard, setShowUsageDashboard] = useState(false);
  const {
    messages,
    suggestions,
    sendMessage,
    retryMessage,
    clarifyMessage,
    sessionTitle,
    sessions,
    currentSessionId,
    newChat,
    loadSession,
    renameCurrentSession,
    renameSession,
    deleteSession,
    isAwaitingFirstResponse,
  } = useChat();

  const latestData = [...messages].reverse().find(m => m.role === 'assistant' && m.data)?.data;
  const isTrialEnded =
    workspaceOrg?.billing_status === 'trial_ended' || workspaceOrg?.plan === 'trial_ended';
  const lockedReason = isTrialEnded
    ? 'Subscription Required — Thời gian dùng thử đã hết. Vui lòng thêm phương thức thanh toán để tiếp tục chat.'
    : undefined;
  const hasWorkspaceContext = Boolean(
    String(import.meta.env.VITE_PTSC_ORG_ID || '').trim() ||
    String(import.meta.env.VITE_AUTH_TOKEN || '').trim()
  );

  async function loadWorkspaceState() {
    setWorkspaceLoading(true);
    setWorkspaceError('');
    try {
      const [org, usage] = await Promise.all([getCurrentOrg(), getCurrentOrgUsage()]);
      setWorkspaceOrg(org);
      setWorkspaceUsage(usage);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Không thể tải trạng thái workspace.';
      setWorkspaceError(message);
    } finally {
      setWorkspaceLoading(false);
    }
  }

  useEffect(() => {
    if (!isMobileChatOpen) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsMobileChatOpen(false);
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isMobileChatOpen]);

  useEffect(() => {
    if (!hasWorkspaceContext) return;
    loadWorkspaceState().catch(() => undefined);
  }, [hasWorkspaceContext]);

  if (legalDocPage) {
    return <LegalDocPage doc={legalDocPage} />;
  }

  if (isSignupRoute) {
    return (
      <>
        <LoginPage />
        {consent === null && <CookieConsentBanner onAccept={acceptCookies} />}
      </>
    );
  }

  if (isMarketingRoute) {
    return (
      <>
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
        {consent === null && <CookieConsentBanner onAccept={acceptCookies} />}
      </>
    );
  }

  if (publicInfoPage) {
    return (
      <>
        {showLogin ? (
          <LoginPage />
        ) : (
          <PublicInfoPage
            page={publicInfoPage}
            lang={isEnglishRoute ? 'en' : 'vi'}
            onCta={() => { window.location.href = isEnglishRoute ? '/en/signup' : '/signup'; }}
            onSignIn={() => setShowLogin(true)}
          />
        )}
        {consent === null && <CookieConsentBanner onAccept={acceptCookies} />}
      </>
    );
  }

  // Auth gate: only when VITE_AUTH_ENABLED=true and Supabase is configured
  if (AUTH_ENABLED && isSupabaseConfigured) {
    if (authLoading) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas,#f8fbfd)]">
          <Loader2 className="h-8 w-8 animate-spin text-cyan-600" />
        </div>
      );
    }
    if (!user) {
      if (showLogin) return <LoginPage />;
      return <LandingPage onCta={() => setShowLogin(true)} onSignIn={() => setShowLogin(true)} />;
    }
  }

  return (
    <div className="app-shell flex w-full h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)] font-sans overflow-hidden print:h-auto print:overflow-visible print:bg-white flex-col">
      <div className="relative flex-1 flex overflow-hidden lg:flex-row flex-col">
        <button
          type="button"
          aria-label="Đóng lớp phủ chat"
          aria-hidden={!isMobileChatOpen}
          onClick={() => setIsMobileChatOpen(false)}
          className={`fixed inset-0 z-30 bg-slate-950/35 transition-opacity lg:hidden ${
            isMobileChatOpen ? 'opacity-100' : 'pointer-events-none opacity-0'
          }`}
        />

        <aside
          data-mobile-state={isMobileChatOpen ? 'open' : 'closed'}
          className={`fixed inset-y-0 left-0 z-40 w-full max-w-[420px] bg-white border-r border-slate-200 shadow-xl transition-transform duration-200 ease-out lg:static lg:z-10 lg:w-[400px] lg:min-w-[380px] lg:max-w-[420px] lg:h-full lg:translate-x-0 lg:shadow-sm ${
            isMobileChatOpen ? 'translate-x-0' : '-translate-x-full'
          } print:hidden`}
        >
          <button
            type="button"
            onClick={() => setIsMobileChatOpen(false)}
            aria-label="Đóng khung chat"
            className="absolute top-3 right-3 z-20 inline-flex h-9 w-9 items-center justify-center rounded-full border border-slate-200 bg-white/95 text-slate-700 shadow-sm transition-colors hover:bg-slate-50 lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
          <ChatPanel
            messages={messages}
            suggestions={suggestions}
            onSendMessage={sendMessage}
            onRetryMessage={retryMessage}
            onClarifyMessage={clarifyMessage}
            sessionTitle={sessionTitle}
            sessions={sessions}
            currentSessionId={currentSessionId}
            onRenameCurrentSession={renameCurrentSession}
            onLoadSession={loadSession}
            onRenameSession={renameSession}
            onDeleteSession={deleteSession}
            onNewChat={newChat}
            lockedReason={lockedReason}
            templateSlug={String(workspaceOrg?.industry || '')}
          />
        </aside>

        <main className="result-main flex-1 flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden relative print:h-auto print:overflow-visible print:bg-white">
          <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
            <div className="min-w-0">
              <p>
                <span className="inline-flex items-center rounded bg-[#FBBF24] px-2.5 py-[2px] text-[14px] font-extrabold uppercase tracking-[0.12em] leading-tight text-slate-900 shadow-sm">
                  ORCA
                </span>
              </p>
              <p className="text-sm font-semibold text-slate-800 truncate">Analytics & Insights</p>
            </div>
            <button
              type="button"
              onClick={() => setIsMobileChatOpen(true)}
              aria-label="Mở khung chat"
              aria-expanded={isMobileChatOpen}
              className={`relative inline-flex items-center gap-2 rounded-md border px-3 py-2 text-sm font-semibold shadow-sm transition-colors ${
                isAwaitingFirstResponse
                  ? 'border-cyan-300 bg-cyan-50 text-cyan-800'
                  : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
              }`}
            >
              {isAwaitingFirstResponse ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <MessageSquare className="h-4 w-4" />
              )}
              Chat
              {isAwaitingFirstResponse && (
                <span className="relative ml-0.5 flex h-2.5 w-2.5">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-cyan-400 opacity-75" />
                  <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-cyan-600" />
                </span>
              )}
            </button>
          </div>

          {workspaceOrg && <TrialBanner org={workspaceOrg} />}
          {workspaceUsage && <UpgradeBanner usage={workspaceUsage} />}

          {(workspaceLoading || workspaceError || (workspaceOrg && workspaceUsage)) && (
            <div className="border-b border-slate-200 bg-white/80 px-4 py-3 backdrop-blur print:hidden">
              {workspaceOrg && workspaceUsage ? (
                <div className="flex items-center gap-3">
                  <div className="flex-1 min-w-0">
                    <WorkspaceStatusCard org={workspaceOrg} usage={workspaceUsage} />
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowUsageDashboard(v => !v)}
                    className="flex-none flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 transition-colors"
                    title="Xem chi tiết sử dụng"
                  >
                    <BarChart2 className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Chi tiết</span>
                  </button>
                </div>
              ) : (
                <WorkspaceStatusCard
                  org={{
                    org_id: '',
                    org_name: 'Workspace',
                    industry: 'loading',
                    plan: 'loading',
                  }}
                  usage={{
                    org_id: '',
                    plan: 'loading',
                    limits: { monthly_query_limit: 0, seat_limit: 0, rag_doc_limit: 0 },
                    usage: {
                      queries_this_month: 0,
                      seats_used: 0,
                      rag_docs_uploaded: 0,
                      cache_hits_this_month: 0,
                      estimated_cost_saved_usd: 0,
                    },
                    utilization: { queries_ratio: 0, seats_ratio: 0, rag_docs_ratio: 0 },
                    near_limit_dimensions: [],
                    upgrade_recommended: false,
                    notes: [],
                  }}
                  loading={workspaceLoading}
                  error={workspaceError}
                />
              )}
            </div>
          )}

          {showUsageDashboard && workspaceUsage && (
            <div className="border-b border-slate-200 px-4 py-3 print:hidden">
              <UsageDashboard usage={workspaceUsage} onClose={() => setShowUsageDashboard(false)} />
            </div>
          )}

          {workspaceOrg && workspaceUsage && (
            <div className="border-b border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(14,165,198,0.10),_transparent_38%),linear-gradient(180deg,#f8fbfd_0%,#eef4f8_100%)] px-4 py-4 print:hidden">
              <WorkspaceSetupPanel
                org={workspaceOrg}
                usage={workspaceUsage}
                onWorkspaceRefresh={loadWorkspaceState}
                onSendStarterQuestion={sendMessage}
              />
            </div>
          )}

          {latestData ? (
            <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải bảng kết quả...</div>}>
              <ResultPanel data={latestData} />
            </Suspense>
          ) : (
            <div className="flex-1 flex items-center justify-center p-8">
              <div className="text-center max-w-2xl w-full orca-card p-8">
                <div className="mx-auto mb-5 flex items-center justify-center">
                  <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-20 w-20 rounded-full object-cover" />
                </div>
                <h3 className="text-lg font-bold text-slate-900">ORCA Intelligence | Analytics & Insights</h3>
                <p className="mt-2 text-sm text-slate-600 leading-relaxed">
                    Chọn một truy vấn mẫu hoặc mô tả nhu cầu phân tích để ORCA xử lý cho bạn.
                </p>
                <div className="mt-6 grid grid-cols-1 md:grid-cols-3 gap-3 text-left">
                  {[
                    { icon: <Database className="h-4 w-4" />, label: 'Hiệu quả dự án', text: 'Top 5 dự án có lợi nhuận cao nhất trong năm nay?' },
                    { icon: <Activity className="h-4 w-4" />, label: 'Biến động chi phí', text: 'Dự án nào có chi phí tăng đột biến trong 12 tháng gần nhất?' },
                    { icon: <Sparkles className="h-4 w-4" />, label: 'Rủi ro tiến độ', text: 'Dự án nào đang trễ tiến độ và có billing thấp nhất so với kế hoạch?' },
                  ].map((item, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => sendMessage(item.text)}
                      className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 hover:border-cyan-300 hover:bg-cyan-50 transition-colors"
                    >
                      <span className="inline-flex items-center gap-2 font-semibold text-slate-800 mb-1">{item.icon} {item.label}</span>
                      <span className="block text-xs leading-relaxed text-slate-600">{item.text}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>
      <footer className="flex-none border-t border-slate-200 bg-white py-1 px-4 text-center text-[11px] font-medium text-slate-500 print:hidden flex items-center justify-between">
        <span>ORCA Intelligence | Analytics & Insights © 2026</span>
        {AUTH_ENABLED && isSupabaseConfigured && user && (
          <button
            type="button"
            onClick={() => supabase.auth.signOut()}
            className="text-[11px] text-slate-400 hover:text-slate-700 transition-colors"
            title={user.email}
          >
            {user.email} · Đăng xuất
          </button>
        )}
      </footer>
      {consent === null && <CookieConsentBanner onAccept={acceptCookies} />}
    </div>
  );
}
