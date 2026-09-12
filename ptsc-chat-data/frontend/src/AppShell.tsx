import { lazy, Suspense, useEffect, useState, type JSX } from 'react';
import { useChat } from './hooks/useChat';
import { ChatPanel } from './components/ChatPanel';
import { SetupWizard } from './components/SetupWizard';
import { WorkspaceReadinessBanner } from './components/WorkspaceReadinessBanner';
import { WorkspaceStatusCard } from './components/WorkspaceStatusCard';
import { WorkspaceHub } from './components/WorkspaceHub';
import { StatusBar } from './components/StatusBar';
import { ActivateKeyModal } from './components/ActivateKeyModal';
import { InviteAcceptModal } from './components/InviteAcceptModal';
import { DrillResultModal } from './components/DrillResultModal';
import { DashboardView } from './components/DashboardView';
import { InvestigationCard } from './components/InvestigationCard';
import { PmoMeetingBriefButton } from './components/PmoMeetingBriefButton';
import { Sheet, SheetContent } from './components/ui/sheet';
import {
  getCurrentOrg, getCurrentOrgFeatures, getCurrentOrgReadiness, getCurrentOrgUsage,
  getPendingInvites, getStoredWorkspaceOrgId, listTemplates, updateCurrentOrgAiExcelImportFeature,
  updateCurrentOrgWebSearchFeature, drillChart, getCurrentOrgDashboard, runDataQualityAgent,
} from './api';
import { supabase } from './lib/supabase';
import type {
  ChartDrillResponse,
  DashboardDrillContext,
  OrgDashboardResponse,
  OrgFeatureSettingsResponse,
  OrgReadinessResponse,
  OrgSummaryResponse,
  OrgUsageResponse,
  PendingInviteDetail,
  WebSearchMode,
} from './types';
import {
  Activity, Database, LayoutDashboard, Loader2, MessageSquare, X,
  PanelLeftClose, PanelLeftOpen, Settings, Sparkles,
} from 'lucide-react';
import { useBackendStatus } from './hooks/useBackendStatus';
import { useOfflineCache } from './hooks/useOfflineCache';
import { buildPersonaStorageKey } from './personaStorage';
import { templateLabel as getTemplateLabel } from './lib/templateLabels';

// Lowercase substrings that signal the user wants fresh/external web info. When the
// web-search toggle is off and one of these appears, web search auto-activates.
// Strip diacritics so the match survives NFC/NFD differences (macOS can feed
// NFD-composed text, which makes a naive `includes()` against NFC literals miss).
// The backend repeats this check authoritatively; this is just the immediate hint.
const stripDiacritics = (s: string): string =>
  s.normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();

const WEB_SEARCH_KEYWORDS = [
  'tin tuc', 'moi nhat', 'cap nhat', 'hom nay', 'gan day', 'xu huong',
  'doi thu', 'thi truong', 'ty gia', 'lai suat', 'thong tu', 'nghi dinh',
  'tren web', 'tren mang', 'google', 'internet', 'news', 'latest', 'trend',
];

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

const TEMPLATE_INPUT_PLACEHOLDERS: Record<string, string> = {
  heavy_industry: 'Hỏi về dự án, hợp đồng, doanh thu hoặc tiến độ...',
  commerce_logistics: 'Hỏi về doanh thu, tồn kho, đơn hàng hoặc SKU...',
  real_estate_services: 'Hỏi về doanh thu, lấp đầy, dịch vụ hoặc dự án...',
  mechanical_manufacturing: 'Hỏi về sản lượng, OEE, đơn hàng hoặc tồn kho...',
  pmo_task_tracking: 'Hỏi về nhiệm vụ, ban chủ trì, nhóm công việc hoặc tiến độ...',
};

const DEFAULT_STARTER_CARDS: StarterCard[] = [
  { icon: <Database className="h-4 w-4" />, label: 'Hiệu quả dự án', text: 'Top 5 dự án có lợi nhuận cao nhất quý 1 năm nay, kèm biên lợi nhuận và so sánh với kế hoạch' },
  { icon: <Activity className="h-4 w-4" />, label: 'Biến động chi phí', text: 'Dự án nào có chi phí tăng đột biến trong 12 tháng gần nhất?' },
  { icon: <Sparkles className="h-4 w-4" />, label: 'Rủi ro tiến độ', text: 'Dự án nào đang trễ tiến độ và có billing thấp nhất so với kế hoạch?' },
];

function starterLabel(question: string, index: number): string {
  const n = String(question || '').toLowerCase();
  if (n.includes('doanh thu')) return 'Doanh thu';
  if (n.includes('lợi nhuận')) return 'Lợi nhuận';
  if (n.includes('chi phí')) return 'Chi phí';
  if (n.includes('rủi ro') || n.includes('chậm') || n.includes('công nợ')) return 'Rủi ro';
  if (n.includes('tồn kho') || n.includes('sku')) return 'Tồn kho';
  if (n.includes('khách hàng')) return 'Khách hàng';
  if (n.includes('quá hạn') || n.includes('trễ hạn')) return 'Quá hạn';
  if (n.includes('trọng tâm') || n.includes('thường xuyên') || n.includes('loại')) return 'Phân loại';
  if (n.includes('nhóm')) return 'Nhóm việc';
  if (n.includes('ban chủ trì') || n.includes('mỗi ban') || n.includes('đơn vị')) return 'Theo ban';
  if (n.includes('nhiệm vụ') || n.includes('công việc')) return 'Nhiệm vụ';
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

function investigationBlockedMessage(drillContext: DashboardDrillContext | null): string | null {
  if (!drillContext) return null;
  const period = drillContext.period || {};
  if (period.kind === 'snapshot') return 'Cần ≥2 kỳ dữ liệu để phân tích biến động';
  if (!period.current || !period.previous) return 'Cần ≥2 kỳ dữ liệu để phân tích biến động';
  return null;
}

export default function AppShell({ showSignOut = false, userEmail }: AppShellProps) {
  const [currentPath, setCurrentPath] = useState(() => normalizePathname(window.location.pathname));
  const isSetupRoute = currentPath === '/dashboard/setup';
  const isOverviewRoute = currentPath === '/overview';
  const { isOffline, isChecking, lastOnlineAt, recheck } = useBackendStatus();
  const snapshotScope = getStoredWorkspaceOrgId();
  const { save: saveSnapshot, load: loadSnapshot } = useOfflineCache(snapshotScope);
  const [snapshot] = useState(() => loadSnapshot());

  // ── Collapsible sidebar state (desktop) ──
  const [sidebarOpen, setSidebarOpen] = useState(true);
  // Mobile chat drawer
  const [isMobileChatOpen, setIsMobileChatOpen] = useState(false);

  const [workspaceOrg, setWorkspaceOrg] = useState<OrgSummaryResponse | null>(null);
  const [workspaceUsage, setWorkspaceUsage] = useState<OrgUsageResponse | null>(null);
  const [workspaceReadiness, setWorkspaceReadiness] = useState<OrgReadinessResponse | null>(null);
  const [workspaceFeatures, setWorkspaceFeatures] = useState<OrgFeatureSettingsResponse | null>(null);
  const [showHub, setShowHub] = useState(false);
  const [dashboardData, setDashboardData] = useState<OrgDashboardResponse | null>(null);
  const [dashboardLoading, setDashboardLoading] = useState(false);
  const [dashboardError, setDashboardError] = useState('');
  const [investigationContext, setInvestigationContext] = useState<DashboardDrillContext | null>(null);
  const [drillResponse, setDrillResponse] = useState<ChartDrillResponse | null>(null);
  const [drillLoading, setDrillLoading] = useState(false);
  const [workspaceLoading, setWorkspaceLoading] = useState(false);
  const [workspaceError, setWorkspaceError] = useState('');
  const [showActivateModal, setShowActivateModal] = useState(false);
  const [activatedTier, setActivatedTier] = useState<string | null>(null);
  const [pendingInvite, setPendingInvite] = useState<PendingInviteDetail | null>(null);
  const [selectedSampleIdx, setSelectedSampleIdx] = useState<number | null>(null);
  // Start empty, not with the heavy_industry defaults: the workspace template
  // resolves a beat later, and a PMO user would otherwise see "Top 5 dự án có
  // lợi nhuận cao nhất" flash on the first screen of a demo.
  const [starterCards, setStarterCards] = useState<StarterCard[]>([]);
  const [chatWebSearchMode, setChatWebSearchMode] = useState<WebSearchMode>('off');

  const personaStorageKey = buildPersonaStorageKey(workspaceOrg?.org_id, workspaceOrg?.industry);
  const {
    messages, suggestions, sendMessage, retryMessage, clarifyMessage,
    sessionTitle, sessions, currentSessionId, newChat, loadSession,
    renameCurrentSession, renameSession, deleteSession, isAwaitingFirstResponse, sessionHistoryNotice,
  } = useChat({
    personaStorageKey,
    seedSuggestions: starterCards.map((c) => c.text),
    templateSlug: workspaceOrg?.industry,
  });

  const latestData = [...messages].reverse().find((m) => m.role === 'assistant' && m.data)?.data;
  const workspaceRole = String(workspaceOrg?.role || '').trim().toLowerCase();
  const isAdminRole = workspaceRole === 'admin';
  const canRunDataQuality = workspaceRole === 'admin' || workspaceRole === 'analyst';
  const isTrialRole = workspaceRole === 'trial';
  const hasPilotBypass = String(workspaceOrg?.discount_code || '').trim().toUpperCase() === 'PILOT6MO';
  const isTrialEnded = workspaceOrg?.billing_status === 'trial_ended' || workspaceOrg?.plan === 'trial_ended';
  const isPilotEnded = workspaceOrg?.plan === 'pilot_ended';
  const isTrialCardBlocked =
    workspaceOrg?.plan === 'trial' && !hasPilotBypass &&
    !workspaceOrg?.payment_method_added_at && daysSinceCreated(workspaceOrg?.created_at) >= 11;
  const isTrialQueryBlocked =
    workspaceOrg?.plan === 'trial' && !hasPilotBypass &&
    Number(workspaceOrg?.trial_query_count || 0) >= 50;
  const isTrialExpiredNoKey =
    isTrialRole && !workspaceOrg?.activation_key && daysSinceCreated(workspaceOrg?.created_at) >= 14;

  const lockedReason = isTrialExpiredNoKey
    ? 'Thời gian dùng thử đã hết — Vui lòng nhập key kích hoạt để tiếp tục.'
    : isPilotEnded ? 'Pilot đã kết thúc — Nâng cấp để tiếp tục truy vấn.'
    : isTrialEnded ? 'Thời gian dùng thử đã hết — Nhập key kích hoạt để tiếp tục.'
    : isTrialCardBlocked ? 'Thời gian dùng thử đã hết — Nhập key kích hoạt để tiếp tục.'
    : isTrialQueryBlocked ? 'Bạn đã dùng hết 50 câu dùng thử — Nhập key kích hoạt để tiếp tục.'
    : undefined;

  const hasWorkspaceContext = Boolean(
    String(import.meta.env.VITE_APP_ORG_ID || '').trim() ||
    getStoredWorkspaceOrgId() || userEmail,
  );

  // Persist snapshot
  useEffect(() => {
    if (!isOffline) saveSnapshot(latestData ?? null, sessions);
  }, [latestData, sessions, isOffline, saveSnapshot]);

  // Every assistant turn already carries its own full result (and it is persisted
  // with the session), but the panel only ever rendered the newest one, so
  // scrolling back showed nothing. Selecting a turn re-renders it here.
  const [selectedQueryId, setSelectedQueryId] = useState<string | null>(null);
  const selectedData = selectedQueryId
    ? messages.find((m) => m.role === 'assistant' && m.data?.query_id === selectedQueryId)?.data
    : undefined;
  const effectiveLatestData = selectedData ?? latestData ?? (isOffline ? snapshot.result : null);

  // A new answer always takes the panel back; otherwise the reply to the question
  // just asked would land behind a turn the user had pinned earlier.
  useEffect(() => { setSelectedQueryId(null); }, [latestData?.query_id]);

  // C2 (Phase 2): a chart click runs a guarded finer-grain query via the pipeline.
  const handleDrill = async (dimension: string, value: string, yKey?: string, yLabel?: string) => {
    if (!effectiveLatestData) return;
    setDrillLoading(true);
    setDrillResponse(null);
    try {
      const resp = await drillChart({
        parent_query_id: effectiveLatestData.query_id || 'parent',
        parent_question: effectiveLatestData.question,
        session_id: currentSessionId,
        parent_dataset_version: effectiveLatestData.dataset_version || '',
        dimension,
        value,
        parent_metric: yKey,
        parent_metric_label: yLabel,
      });
      if (resp.error) {
        setDrillResponse({
          ...resp,
          abstained: true,
          abstain_message: resp.error,
        });
        return;
      }
      setDrillResponse(resp);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Không thể tải drill lúc này. Vui lòng thử lại.';
      setDrillResponse({
        query_id: '',
        drill_question: 'Chi tiết biểu đồ',
        sql: '',
        columns: [],
        column_labels: {},
        rows: [],
        charts: [],
        insight: null,
        latency_ms: 0,
        lineage: { parent_query_id: effectiveLatestData.query_id || 'parent', drill_dimension: dimension, drill_value: value || null },
        abstained: true,
        abstain_message: message,
        self_verify_passed: null,
        ast_enforced: false,
        cached: false,
        parent_metric: yKey || null,
        parent_metric_label: yLabel || null,
      });
    } finally {
      setDrillLoading(false);
    }
  };

  // C2 brush: a confirmed time-range selection re-queries that window via the pipeline.
  const handleBrushDrill = async (dimension: string, dateFrom: string, dateTo: string, yKey?: string, yLabel?: string) => {
    if (!effectiveLatestData) return;
    setDrillLoading(true);
    setDrillResponse(null);
    try {
      const resp = await drillChart({
        parent_query_id: effectiveLatestData.query_id || 'parent',
        parent_question: effectiveLatestData.question,
        session_id: currentSessionId,
        parent_dataset_version: effectiveLatestData.dataset_version || '',
        dimension,
        date_from: dateFrom,
        date_to: dateTo,
        target_grain: dimension,
        parent_metric: yKey,
        parent_metric_label: yLabel,
      });
      if (resp.error) {
        setDrillResponse({
          ...resp,
          abstained: true,
          abstain_message: resp.error,
        });
        return;
      }
      setDrillResponse(resp);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Không thể tải drill lúc này. Vui lòng thử lại.';
      setDrillResponse({
        query_id: '',
        drill_question: 'Chi tiết biểu đồ',
        sql: '',
        columns: [],
        column_labels: {},
        rows: [],
        charts: [],
        insight: null,
        latency_ms: 0,
        lineage: {
          parent_query_id: effectiveLatestData.query_id || 'parent',
          drill_dimension: dimension,
          drill_value: null,
          date_from: dateFrom,
          date_to: dateTo,
          target_grain: dimension,
        },
        abstained: true,
        abstain_message: message,
        self_verify_passed: null,
        ast_enforced: false,
        cached: false,
        parent_metric: yKey || null,
        parent_metric_label: yLabel || null,
      });
    } finally {
      setDrillLoading(false);
    }
  };

  useEffect(() => {
    if (!effectiveLatestData && !isAwaitingFirstResponse) setSelectedSampleIdx(null);
  }, [effectiveLatestData, isAwaitingFirstResponse]);

  const effectiveSessions = sessions.length > 0 ? sessions : (isOffline ? snapshot.sessions : []);
  const effectiveLockReason = isOffline
    ? 'Backend tạm thời không khả dụng — Đang thử kết nối lại...'
    : lockedReason;
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get('tab') === 'briefings') {
      setShowHub(true);
    }
  }, []);
  // Web search is opt-in: the toggle starts OFF and activates on a manual click or a
  // web-intent keyword (see handleSendMessage). When ON, every query searches the web.
  const defaultWebSearchMode: WebSearchMode = 'off';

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
      const [org, usage, readiness, features] = await Promise.all([
        getCurrentOrg(), getCurrentOrgUsage(), getCurrentOrgReadiness(), getCurrentOrgFeatures(),
      ]);
      setWorkspaceOrg(org);
      setWorkspaceUsage(usage);
      setWorkspaceReadiness(readiness);
      setWorkspaceFeatures(features);
    } catch (error) {
      setWorkspaceError(error instanceof Error ? error.message : 'Không thể tải trạng thái workspace.');
    } finally {
      setWorkspaceLoading(false);
    }
  }

  async function handleDashboardRecheck(): Promise<void> {
    await runDataQualityAgent();
    const nextDashboard = await getCurrentOrgDashboard();
    setDashboardData(nextDashboard);
  }

  useEffect(() => {
    setChatWebSearchMode(defaultWebSearchMode);
  }, [currentSessionId, defaultWebSearchMode]);

  async function handleUpdateWorkspaceWebSearch(enabled: boolean) {
    const next = await updateCurrentOrgWebSearchFeature(enabled);
    setWorkspaceFeatures(next);
    setChatWebSearchMode(next.web_search.enabled ? 'auto' : 'off');
  }

  async function handleUpdateWorkspaceAiExcelImport(enabled: boolean) {
    const next = await updateCurrentOrgAiExcelImportFeature(enabled);
    setWorkspaceFeatures(next);
  }

  function handleSendMessage(text: string, opts?: { webSearchMode?: WebSearchMode }) {
    let mode = opts?.webSearchMode ?? chatWebSearchMode;
    // Auto-activate web search when the toggle is off but the question clearly wants
    // fresh external info — and flip the toggle ON so the user sees it's active.
    if (mode === 'off' && workspaceFeatures?.web_search.allowed && workspaceFeatures?.web_search.enabled) {
      const t = stripDiacritics(text);
      const wantsWeb = WEB_SEARCH_KEYWORDS.some((k) => t.includes(k));
      if (wantsWeb) {
        mode = 'auto';
        setChatWebSearchMode('auto');
      }
    }
    sendMessage(text, { webSearchMode: mode }).catch(console.error);
  }

  // Load the curated mechanical dashboard when the user is on the /overview route.
  useEffect(() => {
    if (!isOverviewRoute || !workspaceOrg) return;
    let cancelled = false;
    setDashboardLoading(true);
    setDashboardError('');
    getCurrentOrgDashboard()
      .then((data) => { if (!cancelled) setDashboardData(data); })
      .catch((err) => { if (!cancelled) setDashboardError(err instanceof Error ? err.message : 'Không tải được dashboard.'); })
      .finally(() => { if (!cancelled) setDashboardLoading(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOverviewRoute, workspaceOrg?.org_id]);

  useEffect(() => {
    const handlePopState = () => setCurrentPath(normalizePathname(window.location.pathname));
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  useEffect(() => {
    if (!isMobileChatOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') setIsMobileChatOpen(false); };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isMobileChatOpen]);

  useEffect(() => { if (hasWorkspaceContext) loadWorkspaceState().catch(() => undefined); }, [hasWorkspaceContext]);

  useEffect(() => {
    if (!hasWorkspaceContext) return;
    let active = true;
    getPendingInvites().then((invites) => { if (active) setPendingInvite(invites[0] || null); }).catch(() => undefined);
    return () => { active = false; };
  }, [hasWorkspaceContext]);

  useEffect(() => {
    if (!hasWorkspaceContext) return;
    const timer = window.setInterval(() => loadWorkspaceState().catch(() => undefined), 60_000);
    return () => window.clearInterval(timer);
  }, [hasWorkspaceContext]);

  useEffect(() => {
    if (hasWorkspaceContext && latestData?.query_id) loadWorkspaceState().catch(() => undefined);
  }, [hasWorkspaceContext, latestData?.query_id]);

  useEffect(() => {
    // Fall back to the heavy_industry samples only for a heavy workspace — showing
    // them to any other tenant puts another industry's vocabulary on screen one.
    const fallback = () => setStarterCards(
      workspaceOrg?.industry === 'heavy_industry' ? DEFAULT_STARTER_CARDS : [],
    );
    if (!workspaceOrg?.industry) { setStarterCards([]); return; }
    let active = true;
    listTemplates().then((templates) => {
      if (!active) return;
      const matched = templates.find((t) => t.slug === workspaceOrg.industry);
      const qs = (matched?.starter_questions || []).slice(0, 3);
      if (qs.length !== 3) { fallback(); return; }
      const icons = [<Database className="h-4 w-4" />, <Activity className="h-4 w-4" />, <Sparkles className="h-4 w-4" />];
      setStarterCards(qs.map((q, i) => ({ icon: icons[i] || icons[0], label: starterLabel(q, i), text: q })));
    }).catch(() => { if (active) fallback(); });
    return () => { active = false; };
  }, [workspaceOrg?.industry]);

  useEffect(() => {
    if (workspaceOrg && isSetupRoute && !isAdminRole) navigateWithinApp('/dashboard');
  }, [workspaceOrg, isSetupRoute, isAdminRole]);

  // ── Sidebar width tokens ──
  // (desktop sidebar uses CSS transition directly on the aside element)

  return (
    <div className="app-shell flex w-full h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)] font-sans overflow-hidden print:h-auto print:overflow-visible print:bg-white flex-col">
      {pendingInvite && (
        <InviteAcceptModal
          invite={pendingInvite}
          onAccepted={() => { setPendingInvite(null); window.location.replace('/workspace'); }}
          onDeclined={() => setPendingInvite(null)}
          onClose={() => setPendingInvite(null)}
        />
      )}
      {showActivateModal && (
        <ActivateKeyModal
          required={false}
          onDismiss={() => setShowActivateModal(false)}
          onSuccess={async (result) => {
            setShowActivateModal(false);
            const org = await getCurrentOrg().catch(() => null);
            if (org) setWorkspaceOrg(org);
            setActivatedTier(String(result?.tier || org?.tier || 'paid'));
          }}
        />
      )}

      <div className="relative flex-1 flex overflow-hidden lg:flex-row flex-col">
        {/* Mobile overlay — shadcn Sheet */}
        <Sheet open={isMobileChatOpen} onOpenChange={setIsMobileChatOpen}>
          <SheetContent side="left" className="p-0 w-full max-w-[420px] print:hidden">
            <ChatPanel
              messages={messages}
              selectedQueryId={selectedQueryId ?? latestData?.query_id ?? null}
              onSelectMessage={setSelectedQueryId}
              suggestions={suggestions}
              onSendMessage={handleSendMessage}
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
              sessionHistoryNotice={sessionHistoryNotice}
              lockedReason={effectiveLockReason}
              placeholder={TEMPLATE_INPUT_PLACEHOLDERS[String(workspaceOrg?.industry || '')]}
              isOffline={isOffline}
              onActivate={() => setShowActivateModal(true)}
              webSearchState={workspaceFeatures?.web_search}
              webSearchMode={chatWebSearchMode}
              onWebSearchModeChange={setChatWebSearchMode}
            />
          </SheetContent>
        </Sheet>

        {/* ── Desktop chat sidebar ── */}
        <aside
          data-sidebar-open={sidebarOpen}
          className={`
            hidden lg:flex flex-col h-full bg-white border-r border-slate-200 shadow-sm
            overflow-hidden transition-[width,min-width,max-width] duration-300 ease-in-out
            ${sidebarOpen ? 'lg:w-[400px] lg:min-w-[380px] lg:max-w-[420px]' : 'lg:w-0 lg:min-w-0 lg:max-w-0'}
            print:hidden
          `}
        >
          {sidebarOpen && (
            <ChatPanel
              messages={messages}
              selectedQueryId={selectedQueryId ?? latestData?.query_id ?? null}
              onSelectMessage={setSelectedQueryId}
              suggestions={suggestions}
              onSendMessage={handleSendMessage}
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
              sessionHistoryNotice={sessionHistoryNotice}
              lockedReason={effectiveLockReason}
              placeholder={TEMPLATE_INPUT_PLACEHOLDERS[String(workspaceOrg?.industry || '')]}
              isOffline={isOffline}
              onActivate={() => setShowActivateModal(true)}
              webSearchState={workspaceFeatures?.web_search}
              webSearchMode={chatWebSearchMode}
              onWebSearchModeChange={setChatWebSearchMode}
            />
          )}
        </aside>

        {/* ── Main result area ── */}
        <main className="result-main flex-1 flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden relative print:h-auto print:overflow-visible print:bg-white">

          {/* ── Mobile top bar ── */}
          <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
            <div className="min-w-0">
              <span className="inline-flex items-center rounded bg-orca-amber px-2.5 py-[2px] text-[14px] font-extrabold uppercase tracking-[0.12em] leading-tight text-slate-900 shadow-sm">
                ORCA
              </span>
              <p className="text-sm font-semibold text-slate-800 truncate">Analytics & Insights</p>
            </div>
            <button
              type="button"
              onClick={() => setIsMobileChatOpen(true)}
              aria-label="Mở khung chat"
              aria-expanded={isMobileChatOpen}
              className={`relative inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-semibold shadow-sm transition-all active:scale-95 ${
                isAwaitingFirstResponse
                  ? 'border-cyan-300 bg-cyan-50 text-cyan-800'
                  : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
              }`}
            >
              {isAwaitingFirstResponse ? <Loader2 className="h-4 w-4 animate-spin" /> : <MessageSquare className="h-4 w-4" />}
              Chat
              {isAwaitingFirstResponse && (
                <span className="relative ml-0.5 flex h-2.5 w-2.5">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-cyan-400 opacity-75" />
                  <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-cyan-600" />
                </span>
              )}
            </button>
          </div>

          {/* ── Desktop top bar ── */}
          <div className="hidden lg:flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2 flex-none print:hidden">
            {/* Sidebar toggle + workspace identity */}
            <div className="flex items-center gap-3 min-w-0">
              <button
                type="button"
                onClick={() => setSidebarOpen((v) => !v)}
                aria-label={sidebarOpen ? 'Thu gọn chat' : 'Mở rộng chat'}
                title={sidebarOpen ? 'Thu gọn chat' : 'Mở rộng chat'}
                className="flex-none inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 hover:bg-slate-50 hover:text-slate-700 active:scale-95 transition-all shadow-sm"
              >
                {sidebarOpen
                  ? <PanelLeftClose className="h-4 w-4" />
                  : <PanelLeftOpen className="h-4 w-4" />
                }
              </button>
              {workspaceOrg && (
                <div className="flex items-center gap-2.5 min-w-0">
                  {/* Org avatar */}
                  <div className="flex-none h-7 w-7 rounded-lg bg-[var(--accent-navy)] flex items-center justify-center shadow-sm">
                    <span className="text-[11px] font-bold text-orca-amber leading-none">
                      {(workspaceOrg.org_name || 'W').charAt(0).toUpperCase()}
                    </span>
                  </div>
                  <div className="min-w-0">
                    <span className="block truncate text-sm font-bold text-slate-900 tracking-tight leading-tight">
                      {workspaceOrg.org_name || 'Workspace'}
                    </span>
                    {workspaceOrg.industry && workspaceOrg.industry !== 'loading' && (
                      <span className="block text-[10px] font-medium text-slate-400 uppercase tracking-wider leading-tight">
                        {getTemplateLabel(workspaceOrg.industry)}
                      </span>
                    )}
                  </div>
                </div>
              )}
              {workspaceOrg?.industry === 'mechanical_manufacturing' && !isSetupRoute && (
                <div className="flex-none inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs font-semibold">
                  <button
                    type="button"
                    onClick={() => { if (isOverviewRoute) navigateWithinApp('/dashboard'); }}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 transition-all ${!isOverviewRoute ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                  >
                    <MessageSquare className="h-3.5 w-3.5" /> Chat
                  </button>
                  <button
                    type="button"
                    onClick={() => { if (!isOverviewRoute) navigateWithinApp('/overview'); }}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 transition-all ${isOverviewRoute ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                  >
                    <LayoutDashboard className="h-3.5 w-3.5" /> Tổng quan
                  </button>
                </div>
              )}
              {workspaceOrg?.industry === 'pmo_task_tracking' && !isSetupRoute && <PmoMeetingBriefButton />}
            </div>
            <button
              type="button"
              onClick={() => setShowHub(true)}
              className="inline-flex flex-none items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition-all hover:bg-slate-800 active:scale-95 shadow-sm"
            >
              <Settings className="h-3.5 w-3.5" /> Workspace
            </button>
          </div>

          {/* ── Scrollable content ── */}
          <div data-testid="workspace-scroll-region" className={shellScrollClass}>

            {/* Consolidated status bar — replaces OfflineBanner + TrialBanner + UpgradeBanner */}
            <StatusBar
              org={workspaceOrg}
              usage={workspaceUsage}
              isOffline={isOffline}
              snapshotAt={lastOnlineAt ? lastOnlineAt.toISOString() : (typeof snapshot.snapshotAt === 'string' ? snapshot.snapshotAt : null)}
              isChecking={isChecking}
              onRetry={recheck}
              onActivate={() => setShowActivateModal(true)}
            />

            {/* Activation success toast */}
            {activatedTier && (
              <div className="mx-3 my-1.5 flex items-center gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-emerald-800 print:hidden">
                <Sparkles className="h-4 w-4 flex-none opacity-80" />
                <div className="min-w-0 flex-1 text-sm font-medium">
                  Kích hoạt gói {activatedTier.charAt(0).toUpperCase() + activatedTier.slice(1)} thành công!
                </div>
                <button type="button" onClick={() => setActivatedTier(null)} aria-label="Đóng" className="flex-none opacity-60 hover:opacity-90 transition-opacity p-0.5 rounded hover:bg-emerald-100">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}

            {/* Workspace status card */}
            {(workspaceLoading || workspaceError || (workspaceOrg && workspaceUsage)) && (
              <div className="border-b border-slate-200 bg-white/80 px-3 py-2.5 backdrop-blur print:hidden">
                {workspaceOrg && workspaceUsage ? (
                  <WorkspaceStatusCard
                    org={workspaceOrg}
                    usage={workspaceUsage}
                    personaStorageKey={personaStorageKey}
                    onManage={() => setShowHub(true)}
                  />
                ) : (
                  <WorkspaceStatusCard
                    org={{ org_id: '', org_name: 'Workspace', industry: 'loading', plan: 'loading' }}
                    usage={{
                      org_id: '', plan: 'loading',
                      limits: { monthly_query_limit: 0, seat_limit: 0, rag_doc_limit: 0 },
                      usage: { queries_this_month: 0, seats_used: 0, rag_docs_uploaded: 0, cache_hits_this_month: 0, estimated_cost_saved_usd: 0 },
                      utilization: { queries_ratio: 0, seats_ratio: 0, rag_docs_ratio: 0 },
                      near_limit_dimensions: [], upgrade_recommended: false, notes: [],
                    }}
                    loading={workspaceLoading}
                    error={workspaceError}
                  />
                )}
              </div>
            )}

            {/* Readiness banner — non-setup route */}
            {workspaceOrg && workspaceUsage && workspaceReadiness && !isSetupRoute && !workspaceReadiness.is_ready && isAdminRole && (
              <div className="border-b border-slate-200 bg-[radial-gradient(circle_at_top_left,_rgba(251,191,36,0.10),_transparent_38%),linear-gradient(180deg,#fffdf7_0%,#fff8e6_100%)] px-4 py-4 print:hidden">
                <WorkspaceReadinessBanner
                  readiness={workspaceReadiness}
                  isAdmin={isAdminRole}
                  actionHref={isAdminRole ? '/dashboard/setup' : undefined}
                  actionLabel={isAdminRole ? 'Hoàn tất setup' : undefined}
                />
              </div>
            )}

            {/* Setup route */}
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
                    aiExcelImportState={workspaceFeatures?.ai_excel_import}
                    onWorkspaceRefresh={loadWorkspaceState}
                    onAskQuestion={(question) => { if (question) handleSendMessage(question); }}
                    onExit={() => navigateWithinApp('/dashboard')}
                  />
                </div>
              </div>
            )}

            {/* ── Curated mechanical dashboard (/overview) ── */}
            {!isSetupRoute && isOverviewRoute ? (
              <div className="flex flex-col overflow-auto lg:flex-1 lg:min-h-0">
                {dashboardLoading && !dashboardData ? (
                  <div className="p-6 text-sm text-slate-500">Đang tải dashboard…</div>
                ) : dashboardError ? (
                  <div className="m-6 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{dashboardError}</div>
                ) : dashboardData && dashboardData.supported ? (
                  <DashboardView
                    data={dashboardData}
                    onAskOrca={(q) => { if (q) handleSendMessage(q); navigateWithinApp('/dashboard'); }}
                    onInvestigate={(drillContext) => setInvestigationContext(drillContext)}
                    onRunRecheck={handleDashboardRecheck}
                    canRunRecheck={canRunDataQuality}
                    investigatingMetric={investigationContext?.metric || null}
                  />
                ) : dashboardData && !dashboardData.supported ? (
                  <div className="m-6 rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-500">
                    {dashboardData.note || 'Bảng điều hành hiện chỉ hỗ trợ workspace cơ khí.'}
                  </div>
                ) : null}
              </div>
            ) : !isSetupRoute && effectiveLatestData ? (
              <div className="flex flex-col print:h-auto print:overflow-visible lg:flex-1 lg:min-h-0">
                <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải bảng kết quả...</div>}>
                  <ResultPanel data={effectiveLatestData} isAdmin={isAdminRole} onDrillClick={handleDrill} onBrushDrill={handleBrushDrill} />
                </Suspense>
              </div>
            ) : !isSetupRoute && !effectiveLatestData ? (
              <EmptyState
                workspaceReadiness={workspaceReadiness}
                isAdminRole={isAdminRole}
                isOffline={isOffline}
                starterCards={starterCards}
                selectedSampleIdx={selectedSampleIdx}
                onSelectCard={(idx, text) => {
                  if (isOffline || selectedSampleIdx !== null) return;
                  setSelectedSampleIdx(idx);
                  handleSendMessage(text);
                }}
              />
            ) : null}
          </div>
        </main>
      </div>

      {/* Workspace Hub Modal */}
      {workspaceOrg && (
              <WorkspaceHub
                open={showHub}
                onClose={() => setShowHub(false)}
                isAdmin={isAdminRole}
                org={workspaceOrg}
                usage={workspaceUsage}
                userEmail={userEmail}
                featureSettings={workspaceFeatures}
                onUpdateAiExcelImportEnabled={handleUpdateWorkspaceAiExcelImport}
                onUpdateWebSearchEnabled={handleUpdateWorkspaceWebSearch}
                onWorkspaceRefresh={loadWorkspaceState}
              />
      )}

      <DrillResultModal
        response={drillResponse}
        loading={drillLoading}
        onClose={() => { setDrillResponse(null); setDrillLoading(false); }}
      />

      {/* Investigation modal — launched from a dashboard card's "Điều tra" CTA */}
      {investigationContext && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-auto bg-slate-900/40 p-4 sm:p-8 print:hidden"
          onClick={() => setInvestigationContext(null)}
        >
          <div className="w-full max-w-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-2 flex justify-end">
              <button
                type="button"
                onClick={() => setInvestigationContext(null)}
                className="rounded-lg bg-white/90 px-3 py-1 text-xs font-semibold text-slate-600 shadow hover:bg-white"
              >
                Đóng
              </button>
            </div>
            <InvestigationCard
              defaultMetric={investigationContext.metric}
              defaultPeriod={String(investigationContext.period?.current || '').trim() || undefined}
              autoRunBlockedMessage={investigationBlockedMessage(investigationContext)}
            />
          </div>
        </div>
      )}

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

// ── EmptyState component (Phase 2 — visual depth) ──────────────────────────
interface EmptyStateProps {
  workspaceReadiness: OrgReadinessResponse | null;
  isAdminRole: boolean;
  isOffline: boolean;
  starterCards: StarterCard[];
  selectedSampleIdx: number | null;
  onSelectCard: (idx: number, text: string) => void;
}

function EmptyState({
  workspaceReadiness, isAdminRole, isOffline,
  starterCards, selectedSampleIdx, onSelectCard,
}: EmptyStateProps) {
  const notReady = workspaceReadiness && !workspaceReadiness.is_ready && !isAdminRole;

  return (
    <div className="flex flex-1 items-start justify-center p-6 sm:items-center sm:p-8">
      {notReady ? (
        <div className="text-center max-w-md w-full">
          <div className="mx-auto mb-5 h-16 w-16 rounded-2xl bg-slate-100 flex items-center justify-center">
            <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-12 w-12 rounded-xl object-cover" />
          </div>
          <h3 className="text-base font-bold text-slate-900">Workspace chưa có dữ liệu</h3>
          <p className="mt-2 text-sm text-slate-500 leading-relaxed">
            Liên hệ admin để hoàn tất setup. Bạn vẫn có thể dùng khung chat, nhưng kết quả sẽ ổn định sau khi template và dữ liệu sẵn sàng.
          </p>
        </div>
      ) : (
        <div className="w-full max-w-2xl">
          {/* Hero card — pastel gradient background */}
          <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-panel">

            <div className="relative px-8 pt-8 pb-6 text-center">
              <div className="mx-auto mb-4 h-16 w-16 flex items-center justify-center">
                <img src="/assets/logo-orca-512.png" alt="ORCA" className="h-16 w-16 object-contain" />
              </div>
              <h3 className="text-xl font-bold text-slate-900 tracking-tight">ORCA Intelligence</h3>
              <p className="mt-1.5 text-sm text-slate-500 leading-relaxed max-w-sm mx-auto">
                Chọn một truy vấn mẫu hoặc mô tả nhu cầu phân tích để ORCA xử lý cho bạn.
              </p>
            </div>

            {/* Starter cards */}
            <div className="relative px-6 pb-7 grid grid-cols-1 sm:grid-cols-3 gap-3">
              {starterCards.map((item, idx) => {
                const picked = selectedSampleIdx !== null;
                const isSelected = selectedSampleIdx === idx;
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => onSelectCard(idx, item.text)}
                    disabled={isOffline || picked}
                    aria-pressed={isSelected}
                    className={`group relative rounded-xl border p-4 text-left transition-all duration-200 disabled:cursor-not-allowed ${
                      isSelected
                        ? 'border-cyan-400 bg-cyan-50 ring-2 ring-cyan-200 shadow-md'
                        : picked
                        ? 'border-slate-200 bg-white opacity-40'
                        : 'border-slate-200 bg-white hover:border-cyan-300 hover:bg-cyan-50/60 hover:shadow-md active:scale-[0.98]'
                    }`}
                  >
                    <span className={`inline-flex items-center gap-1.5 text-xs font-bold mb-2 ${
                      isSelected ? 'text-cyan-700' : 'text-slate-700 group-hover:text-cyan-700'
                    } transition-colors`}>
                      {item.icon}
                      {item.label}
                    </span>
                    <span className="block text-xs leading-relaxed text-slate-500 group-hover:text-slate-700 transition-colors">
                      {item.text}
                    </span>
                    {/* Hover arrow */}
                    {!picked && !isSelected && (
                      <span className="absolute bottom-3 right-3 opacity-0 group-hover:opacity-100 transition-opacity text-cyan-400 text-xs">→</span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
