import { lazy, Suspense, useEffect, useState, type JSX } from 'react';
import { useChat } from './hooks/useChat';
import { ChatPanel } from './components/ChatPanel';
import { SetupWizard } from './components/SetupWizard';
import { WorkspaceReadinessBanner } from './components/WorkspaceReadinessBanner';
import { WorkspaceStatusCard } from './components/WorkspaceStatusCard';
import { BriefingsPanel } from './components/BriefingsPanel';
import { ArtifactsPanel } from './components/ArtifactsPanel';
import { OrgGlossaryPanel } from './components/OrgGlossaryPanel';
import { DataHealthCard } from './components/DataHealthCard';
import { TrialBanner } from './components/TrialBanner';
import { UpgradeBanner } from './components/UpgradeBanner';
import { ActivateKeyModal } from './components/ActivateKeyModal';
import { InviteAcceptModal } from './components/InviteAcceptModal';
import { getCurrentOrg, getCurrentOrgReadiness, getCurrentOrgUsage, getPendingInvites, getStoredWorkspaceOrgId, listTemplates } from './api';
import { supabase } from './lib/supabase';
import type { OrgReadinessResponse, OrgSummaryResponse, OrgUsageResponse, PendingInviteDetail } from './types';
import { Activity, Database, Loader2, MessageSquare, Sparkles, X } from 'lucide-react';
import { useBackendStatus } from './hooks/useBackendStatus';
import { useOfflineCache } from './hooks/useOfflineCache';
import { OfflineBanner } from './components/OfflineBanner';
import { buildPersonaStorageKey } from './personaStorage';

const ResultPanel = lazy(async () => {
  const mod = await import('./components/ResultPanel');
  return { default: mod.ResultPanel };
});

interface AppShellProps {
  showSignOut?: boolean;
  userEmail?: string | null;
}

interface StarterCard {
  icon: JSX.Element;
  label: string;
  text: string;
}

const DEFAULT_STARTER_CARDS: StarterCard[] = [
  { icon: <Database className="h-4 w-4" />, label: 'Hiệu quả dự án', text: 'Top 5 dự án có lợi nhuận cao nhất trong năm nay?' },
  { icon: <Activity className="h-4 w-4" />, label: 'Biến động chi phí', text: 'Dự án nào có chi phí tăng đột biến trong 12 tháng gần nhất?' },
  { icon: <Sparkles className="h-4 w-4" />, label: 'Rủi ro tiến độ', text: 'Dự án nào đang trễ tiến độ và có billing thấp nhất so với kế hoạch?' },
];

function starterLabel(question: string, index: number): string {
  const normalized = String(question || '').toLowerCase();
  if (normalized.includes('doanh thu')) return 'Doanh thu';
  if (normalized.includes('lợi nhuận')) return 'Lợi nhuận';
  if (normalized.includes('chi phí')) return 'Chi phí';
  if (normalized.includes('rủi ro') || normalized.includes('chậm') || normalized.includes('công nợ')) return 'Rủi ro';
  if (normalized.includes('tồn kho') || normalized.includes('sku')) return 'Tồn kho';
  if (normalized.includes('khách hàng')) return 'Khách hàng';
  return `Câu hỏi ${index + 1}`;
}

function daysSinceCreated(createdAt?: string | null): number {
  if (!createdAt) return 0;
  const created = new Date(createdAt).getTime();
  if (Number.isNaN(created)) return 0;
  return Math.max(0, Math.floor((Date.now() - created) / 86_400_000));
}

function normalizePathname(value: string): string {
  return value.replace(/\/+$/, '') || '/';
}

export default function AppShell({ showSignOut = false, userEmail }: AppShellProps) {
  const [currentPath, setCurrentPath] = useState(() => normalizePathname(window.location.pathname));
  const isSetupRoute = currentPath === '/dashboard/setup';
  const isGlossaryRoute = currentPath === '/dashboard/glossary';
  const { isOffline, isChecking, lastOnlineAt, recheck } = useBackendStatus();
  const snapshotScope = getStoredWorkspaceOrgId();
  const { save: saveSnapshot, load: loadSnapshot } = useOfflineCache(snapshotScope);
  const [snapshot] = useState(() => loadSnapshot());
  const [isMobileChatOpen, setIsMobileChatOpen] = useState(false);
  const [workspaceOrg, setWorkspaceOrg] = useState<OrgSummaryResponse | null>(null);
  const [workspaceUsage, setWorkspaceUsage] = useState<OrgUsageResponse | null>(null);
  const [workspaceReadiness, setWorkspaceReadiness] = useState<OrgReadinessResponse | null>(null);
  const [contentTab, setContentTab] = useState<'results' | 'artifacts'>('results');
  const [workspaceLoading, setWorkspaceLoading] = useState(false);
  const [workspaceError, setWorkspaceError] = useState('');
  const [showActivateModal, setShowActivateModal] = useState(false);
  const [activatedTier, setActivatedTier] = useState<string | null>(null);
  const [pendingInvite, setPendingInvite] = useState<PendingInviteDetail | null>(null);
  const [selectedSampleIdx, setSelectedSampleIdx] = useState<number | null>(null);
  const [starterCards, setStarterCards] = useState<StarterCard[]>(DEFAULT_STARTER_CARDS);
  const personaStorageKey = buildPersonaStorageKey(workspaceOrg?.org_id, workspaceOrg?.industry);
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
  } = useChat({ personaStorageKey, seedSuggestions: starterCards.map((item) => item.text) });

  const latestData = [...messages].reverse().find(m => m.role === 'assistant' && m.data)?.data;
  const workspaceRole = String(workspaceOrg?.role || '').trim().toLowerCase();
  const isAdminRole = workspaceRole === 'admin';
  const isTrialRole = workspaceRole === 'trial';
  const hasPilotBypass = String(workspaceOrg?.discount_code || '').trim().toUpperCase() === 'PILOT6MO';
  const isTrialEnded =
    workspaceOrg?.billing_status === 'trial_ended' || workspaceOrg?.plan === 'trial_ended';
  const isPilotEnded = workspaceOrg?.plan === 'pilot_ended';
  const isTrialCardBlocked =
    workspaceOrg?.plan === 'trial' &&
    !hasPilotBypass &&
    !workspaceOrg?.payment_method_added_at &&
    daysSinceCreated(workspaceOrg?.created_at) >= 11;
  const isTrialQueryBlocked =
    workspaceOrg?.plan === 'trial' &&
    !hasPilotBypass &&
    Number(workspaceOrg?.trial_query_count || 0) >= 49;
  // Activation key model: trial expired if 14+ days with no activation key
  const isTrialExpiredNoKey =
    isTrialRole &&
    !workspaceOrg?.activation_key &&
    daysSinceCreated(workspaceOrg?.created_at) >= 14;
  const lockedReason = isTrialExpiredNoKey
    ? 'Thời gian dùng thử đã hết — Vui lòng nhập key kích hoạt để tiếp tục.'
    : isPilotEnded
    ? 'Pilot đã kết thúc — Nâng cấp để tiếp tục truy vấn.'
    : isTrialEnded
    ? 'Subscription Required — Thời gian dùng thử đã hết. Vui lòng thêm phương thức thanh toán để tiếp tục chat.'
    : isTrialCardBlocked
    ? 'Trial đã hết hạn — Thêm card để tiếp tục.'
    : isTrialQueryBlocked
    ? 'Bạn đã dùng hết 50 câu trial. Thêm phương thức thanh toán để tiếp tục.'
    : undefined;
  const hasWorkspaceContext = Boolean(
    String(import.meta.env.VITE_APP_ORG_ID || '').trim() ||
    getStoredWorkspaceOrgId() ||
    userEmail
  );

  // Persist snapshot whenever we have fresh data and are online
  useEffect(() => {
    if (!isOffline) saveSnapshot(latestData ?? null, sessions);
  }, [latestData, sessions, isOffline, saveSnapshot]);

  // Offline fallbacks: use in-memory data first, then cached snapshot
  const effectiveLatestData = latestData ?? (isOffline ? snapshot.result : null);

  // Reset the picked sample query once we're back to a clean empty state (e.g. new chat).
  useEffect(() => {
    if (!effectiveLatestData && !isAwaitingFirstResponse) setSelectedSampleIdx(null);
  }, [effectiveLatestData, isAwaitingFirstResponse]);
  const effectiveSessions = sessions.length > 0 ? sessions : (isOffline ? snapshot.sessions : []);
  const effectiveLockReason = isOffline
    ? 'Backend tạm thời không khả dụng — Đang thử kết nối lại...'
    : lockedReason;
  const shellScrollClass = isSetupRoute
    ? 'flex flex-1 min-h-0 flex-col overflow-y-auto print:overflow-visible'
    : 'flex flex-1 min-h-0 flex-col overflow-y-auto lg:overflow-hidden print:overflow-visible';

  function navigateWithinApp(path: string) {
    window.history.replaceState({}, '', path);
    setCurrentPath(normalizePathname(path));
  }

  async function loadWorkspaceState() {
    setWorkspaceLoading(true);
    setWorkspaceError('');
    try {
      const [org, usage, readiness] = await Promise.all([
        getCurrentOrg(),
        getCurrentOrgUsage(),
        getCurrentOrgReadiness(),
      ]);
      setWorkspaceOrg(org);
      setWorkspaceUsage(usage);
      setWorkspaceReadiness(readiness);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Không thể tải trạng thái workspace.';
      setWorkspaceError(message);
    } finally {
      setWorkspaceLoading(false);
    }
  }

  useEffect(() => {
    const handlePopState = () => {
      setCurrentPath(normalizePathname(window.location.pathname));
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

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

  useEffect(() => {
    if (!hasWorkspaceContext) return;
    let active = true;
    getPendingInvites()
      .then((invites) => {
        if (active) setPendingInvite(invites[0] || null);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [hasWorkspaceContext]);

  useEffect(() => {
    if (!hasWorkspaceContext) return;
    const timer = window.setInterval(() => {
      loadWorkspaceState().catch(() => undefined);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [hasWorkspaceContext]);

  useEffect(() => {
    if (!hasWorkspaceContext || !latestData?.query_id) return;
    loadWorkspaceState().catch(() => undefined);
  }, [hasWorkspaceContext, latestData?.query_id]);

  useEffect(() => {
    if (!workspaceOrg?.industry) {
      setStarterCards(DEFAULT_STARTER_CARDS);
      return;
    }
    let active = true;
    listTemplates()
      .then((templates) => {
        if (!active) return;
        const matched = templates.find((template) => template.slug === workspaceOrg.industry);
        const starterQuestions = (matched?.starter_questions || []).slice(0, 3);
        if (starterQuestions.length !== 3) {
          setStarterCards(DEFAULT_STARTER_CARDS);
          return;
        }
        const icons = [<Database className="h-4 w-4" />, <Activity className="h-4 w-4" />, <Sparkles className="h-4 w-4" />];
        setStarterCards(
          starterQuestions.map((question, index) => ({
            icon: icons[index] || icons[0],
            label: starterLabel(question, index),
            text: question,
          })),
        );
      })
      .catch(() => {
        if (active) setStarterCards(DEFAULT_STARTER_CARDS);
      });
    return () => {
      active = false;
    };
  }, [workspaceOrg?.industry]);

  useEffect(() => {
    if (!workspaceOrg || !isSetupRoute || isAdminRole) return;
    navigateWithinApp('/dashboard');
  }, [workspaceOrg, isSetupRoute, isAdminRole]);

  // Redirect non-admin away from glossary route
  useEffect(() => {
    if (!workspaceOrg || !isGlossaryRoute || isAdminRole) return;
    navigateWithinApp('/dashboard');
  }, [workspaceOrg, isGlossaryRoute, isAdminRole]);

  return (
    <div className="app-shell flex w-full h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)] font-sans overflow-hidden print:h-auto print:overflow-visible print:bg-white flex-col">
      {pendingInvite && (
        <InviteAcceptModal
          invite={pendingInvite}
          onAccepted={() => {
            setPendingInvite(null);
            window.location.replace('/workspace');
          }}
          onDeclined={() => setPendingInvite(null)}
          onClose={() => setPendingInvite(null)}
        />
      )}
      {/* Activation key modal — shown when trial user clicks "Nhập key" or trial expired */}
      {showActivateModal && (
        <ActivateKeyModal
          required={false}
          onDismiss={() => setShowActivateModal(false)}
          onSuccess={async (result) => {
            setShowActivateModal(false);
            // Reload workspace state so role/tier update is reflected
            const org = await getCurrentOrg().catch(() => null);
            if (org) setWorkspaceOrg(org);
            setActivatedTier(String(result?.tier || org?.tier || 'paid'));
          }}
        />
      )}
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
            sessions={effectiveSessions}
            currentSessionId={currentSessionId}
            onRenameCurrentSession={renameCurrentSession}
            onLoadSession={loadSession}
            onRenameSession={renameSession}
            onDeleteSession={deleteSession}
            onNewChat={newChat}
            lockedReason={effectiveLockReason}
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

          {/* Scrollable content region: on mobile the banners + status card scroll
              away with the results (one scroll); on desktop they stay fixed and
              ResultPanel scrolls internally. */}
          <div data-testid="workspace-scroll-region" className={shellScrollClass}>
          {isOffline && (
            <OfflineBanner
              snapshotAt={lastOnlineAt ?? snapshot.snapshotAt}
              onRetry={recheck}
              isChecking={isChecking}
            />
          )}

          {activatedTier && (
            <div className="mx-4 my-2 flex items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-emerald-800 print:hidden">
              <Sparkles className="h-4 w-4 flex-none opacity-80" />
              <div className="min-w-0 flex-1 text-sm font-medium">
                Kích hoạt gói {activatedTier.charAt(0).toUpperCase() + activatedTier.slice(1)} thành công! Chi tiết gói đã được gửi tới email của bạn.
              </div>
              <button
                type="button"
                onClick={() => setActivatedTier(null)}
                aria-label="Đóng thông báo kích hoạt"
                className="flex-none opacity-60 transition-opacity hover:opacity-90"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
          {workspaceOrg && (isAdminRole || isTrialRole) && (
            <TrialBanner
              org={workspaceOrg}
              onActivateClick={() => setShowActivateModal(true)}
            />
          )}
          {workspaceUsage && isAdminRole && <UpgradeBanner usage={workspaceUsage} />}

          {(workspaceLoading || workspaceError || (workspaceOrg && workspaceUsage)) && (
            <div className="border-b border-slate-200 bg-white/80 px-4 py-3 backdrop-blur print:hidden">
              <div className="space-y-3">
                {workspaceOrg && workspaceUsage ? (
                  <>
                    <WorkspaceStatusCard org={workspaceOrg} usage={workspaceUsage} personaStorageKey={personaStorageKey} />
                    <BriefingsPanel org={workspaceOrg} userEmail={userEmail} />
                  </>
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
            </div>
          )}

          {workspaceOrg && workspaceUsage && workspaceReadiness && !isSetupRoute && !workspaceReadiness.is_ready && isAdminRole && (
            <div className="border-b border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(251,191,36,0.10),_transparent_38%),linear-gradient(180deg,#fffdf7_0%,#fff8e6_100%)] px-4 py-4 print:hidden">
              <WorkspaceReadinessBanner
                readiness={workspaceReadiness}
                isAdmin={isAdminRole}
                actionHref={isAdminRole ? '/dashboard/setup' : undefined}
                actionLabel={isAdminRole ? 'Hoàn tất setup →' : undefined}
              />
            </div>
          )}

          {workspaceOrg && workspaceUsage && workspaceReadiness && isSetupRoute && isAdminRole && (
            <div className="border-b border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(14,165,198,0.10),_transparent_38%),linear-gradient(180deg,#f8fbfd_0%,#eef4f8_100%)] px-4 py-4 print:hidden">
              <div className="mx-auto max-w-6xl space-y-4">
                <WorkspaceReadinessBanner
                  readiness={workspaceReadiness}
                  isAdmin={isAdminRole}
                  forceVisible={true}
                  actionHref={workspaceReadiness.is_ready ? '/dashboard' : undefined}
                  actionLabel={workspaceReadiness.is_ready ? 'Vào dashboard' : undefined}
                />

                <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white/90 px-5 py-4 shadow-sm lg:flex-row lg:items-center lg:justify-between">
                  <div>
                    <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-cyan-700">Dashboard Setup</p>
                    <h2 className="mt-1 text-xl font-bold text-slate-900">Hoàn tất cấu hình workspace</h2>
                    <p className="mt-1 text-sm leading-relaxed text-slate-600">
                      Flow riêng cho admin: template, data, members và plan. Bạn có thể quay lại chat bất kỳ lúc nào.
                    </p>
                  </div>
                </div>

                <SetupWizard
                  org={workspaceOrg}
                  usage={workspaceUsage}
                  onWorkspaceRefresh={loadWorkspaceState}
                  onExit={() => navigateWithinApp('/dashboard')}
                />
              </div>
            </div>
          )}

          {/* Content tab switcher */}
          {!isSetupRoute && !isGlossaryRoute && (
            <div className="flex items-center gap-1 border-b border-slate-200 bg-white px-4 py-1.5 print:hidden">
              {(['results', 'artifacts'] as const).map((tab) => (
                <button
                  key={tab}
                  onClick={() => setContentTab(tab)}
                  className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors ${
                    contentTab === tab
                      ? 'bg-slate-800 text-white'
                      : 'text-slate-500 hover:bg-slate-100 hover:text-slate-700'
                  }`}
                >
                  {tab === 'results' ? 'Trả lời' : 'Báo cáo'}
                </button>
              ))}
              {isAdminRole && (
                <button
                  onClick={() => navigateWithinApp('/dashboard/glossary')}
                  className="px-3 py-1.5 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-700 rounded-md transition-colors"
                >
                  Từ điển
                </button>
              )}
              {/* Data Health manual trigger */}
              <div className="ml-auto">
                <button
                  onClick={() => setContentTab('artifacts')}
                  className="px-3 py-1.5 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 rounded-md transition-colors"
                  title="Kiểm tra sức khỏe dữ liệu"
                >
                  🩺 Sức khỏe
                </button>
              </div>
            </div>
          )}

          {/* Glossary route (admin only) */}
          {isGlossaryRoute && (
            <div className="flex-1 overflow-y-auto">
              <div className="flex items-center gap-2 border-b border-slate-200 bg-white px-4 py-1.5 print:hidden">
                <button
                  onClick={() => navigateWithinApp('/dashboard')}
                  className="text-xs text-slate-500 hover:text-slate-700"
                >
                  ← Dashboard
                </button>
              </div>
              <OrgGlossaryPanel isAdmin={isAdminRole} />
            </div>
          )}

          {/* Main content area (non-setup, non-glossary) */}
          {!isGlossaryRoute && contentTab === 'artifacts' && !isSetupRoute && (
            <div className="flex-1 overflow-y-auto">
              <ArtifactsPanel />
              <div className="px-4 pb-4">
                <DataHealthCard />
              </div>
            </div>
          )}

          {!isGlossaryRoute && contentTab === 'results' && effectiveLatestData ? (
            <div className="flex flex-col print:h-auto print:overflow-visible lg:flex-1 lg:min-h-0">
              <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải bảng kết quả...</div>}>
                <ResultPanel data={effectiveLatestData} />
              </Suspense>
            </div>
          ) : !isGlossaryRoute && contentTab === 'results' && !effectiveLatestData ? (
            <div className="flex flex-1 items-start justify-center p-6 sm:items-center sm:p-8">
              {workspaceReadiness && !workspaceReadiness.is_ready && !isAdminRole ? (
                <div className="text-center max-w-2xl w-full orca-card p-8">
                  <div className="mx-auto mb-5 flex items-center justify-center">
                    <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-20 w-20 rounded-full object-cover" />
                  </div>
                  <h3 className="text-lg font-bold text-slate-900">Workspace chưa có dữ liệu</h3>
                  <p className="mt-2 text-sm text-slate-600 leading-relaxed">
                    Workspace chưa sẵn sàng — liên hệ admin để hoàn tất setup. Bạn vẫn có thể dùng khung chat bên trái, nhưng kết quả sẽ chỉ ổn định sau khi template và dữ liệu đã sẵn sàng.
                  </p>
                </div>
              ) : (
                <div className="text-center max-w-2xl w-full orca-card p-8">
                  <div className="mx-auto mb-5 flex items-center justify-center">
                    <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-20 w-20 rounded-full object-cover" />
                  </div>
                  <h3 className="text-lg font-bold text-slate-900">ORCA Intelligence | Analytics & Insights</h3>
                  <p className="mt-2 text-sm text-slate-600 leading-relaxed">
                      Chọn một truy vấn mẫu hoặc mô tả nhu cầu phân tích để ORCA xử lý cho bạn.
                  </p>
                  <div className="mt-6 grid grid-cols-1 md:grid-cols-3 gap-3 text-left">
                    {starterCards.map((item, idx) => {
                      const picked = selectedSampleIdx !== null;
                      const isSelected = selectedSampleIdx === idx;
                      return (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => {
                            if (isOffline || picked) return; // one-shot: ignore repeat clicks
                            setSelectedSampleIdx(idx);
                            sendMessage(item.text);
                          }}
                          disabled={isOffline || picked}
                          aria-pressed={isSelected}
                          className={`rounded-lg border px-4 py-3 text-sm transition-colors disabled:cursor-not-allowed ${
                            isSelected
                              ? 'border-cyan-400 bg-cyan-50 text-slate-800 ring-2 ring-cyan-200'
                              : picked
                              ? 'border-slate-200 bg-white text-slate-700 opacity-40'
                              : 'border-slate-200 bg-white text-slate-700 hover:border-cyan-300 hover:bg-cyan-50'
                          }`}
                        >
                          <span className="inline-flex items-center gap-2 font-semibold text-slate-800 mb-1">{item.icon} {item.label}</span>
                          <span className="block text-xs leading-relaxed text-slate-600">{item.text}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          ) : null}
          </div>
        </main>
      </div>
      <footer className="flex-none border-t border-slate-200 bg-white py-1 px-4 text-center text-[11px] font-medium text-slate-500 print:hidden flex items-center justify-between">
        <span>ORCA Intelligence | Analytics & Insights © 2026</span>
        {showSignOut && userEmail && (
          <button
            type="button"
            onClick={() => supabase.auth.signOut()}
            className="text-[11px] text-slate-400 hover:text-slate-700 transition-colors"
            title={userEmail}
          >
            {userEmail} · Đăng xuất
          </button>
        )}
      </footer>
    </div>
  );
}
