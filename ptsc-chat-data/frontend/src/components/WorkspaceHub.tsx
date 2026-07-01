import { useState, useEffect, useCallback, useRef } from 'react';
import { X, LayoutDashboard, Database, Users, BookOpen, FileBarChart, Trash2, AlertCircle, CheckCircle2, Loader2, KeyRound, BarChart3, Globe, Brain } from 'lucide-react';
import { SetupWizard } from './SetupWizard';
import { ArtifactsPanel } from './ArtifactsPanel';
import { OrgGlossaryPanel } from './OrgGlossaryPanel';
import { BriefingsPanel } from './BriefingsPanel';
import { MemoryPanel } from './MemoryPanel';
import { DataHealthCard } from './DataHealthCard';
import { FileDropzone } from './FileDropzone';
import { uploadOrgDocument, addOrgDocumentFromUrl, getOrgDocuments, deleteOrgDocument, listCurrentOrgMembers, inviteCurrentOrgMember, getOpsCohort, getOpsKeys, issueOpsKey, getCurrentOrgDataCoverage, type OrgCohortRow, type OpsKeyRow } from '../api';
import type { OrgFeatureSettingsResponse, OrgSummaryResponse, OrgUsageResponse, OrgDocumentRecord, OrgDocumentUploadHint, OrgMemberRecord, DataCoverageResponse } from '../types';
import { TEMPLATE_LABELS } from '../lib/templateLabels';

type HubTab = 'overview' | 'data' | 'members' | 'glossary' | 'memory' | 'reports' | 'cohort' | 'keys';

// RAG document formats (matched by extension regardless of MIME).
const DOC_ACCEPT = {
  'application/pdf': ['.pdf'],
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
  'application/msword': ['.doc'],
  'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx'],
  'text/plain': ['.txt'],
  'text/markdown': ['.md'],
  'text/csv': ['.csv'],
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
};

const SUPERADMIN_EMAILS = new Set(
  String(import.meta.env.VITE_SUPERADMIN_EMAILS || '').split(',').map((e: string) => e.trim().toLowerCase()).filter(Boolean)
);

interface WorkspaceHubProps {
  open: boolean;
  onClose: () => void;
  isAdmin: boolean;
  org: OrgSummaryResponse;
  usage: OrgUsageResponse | null;
  userEmail?: string | null;
  featureSettings?: OrgFeatureSettingsResponse | null;
  onUpdateAiExcelImportEnabled?: (enabled: boolean) => Promise<void> | void;
  onUpdateWebSearchEnabled?: (enabled: boolean) => Promise<void> | void;
  onWorkspaceRefresh: () => Promise<void> | void;
}

const SUPERADMIN_EXTRA_TABS: Array<{ id: HubTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'cohort', label: 'Cohort Pilot', icon: BarChart3 },
  { id: 'keys', label: 'Key Management', icon: KeyRound },
];

const ADMIN_TABS: Array<{ id: HubTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Tổng quan', icon: LayoutDashboard },
  { id: 'data', label: 'Dữ liệu & RAG', icon: Database },
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'glossary', label: 'Từ điển', icon: BookOpen },
  { id: 'memory', label: 'Bộ nhớ của tôi', icon: Brain },
  { id: 'reports', label: 'Báo cáo & Briefings', icon: FileBarChart },
];

const MEMBER_TABS: Array<{ id: HubTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Tổng quan', icon: LayoutDashboard },
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'memory', label: 'Bộ nhớ của tôi', icon: Brain },
  { id: 'reports', label: 'Báo cáo & Briefings', icon: FileBarChart },
];

export function WorkspaceHub({
  open,
  onClose,
  isAdmin,
  org,
  usage,
  userEmail,
  featureSettings,
  onUpdateAiExcelImportEnabled,
  onUpdateWebSearchEnabled,
  onWorkspaceRefresh,
}: WorkspaceHubProps) {
  const isSuperAdmin = SUPERADMIN_EMAILS.has(String(userEmail || '').trim().toLowerCase());
  const tabs = [
    ...(isAdmin ? ADMIN_TABS : MEMBER_TABS),
    ...(isSuperAdmin ? SUPERADMIN_EXTRA_TABS : []),
  ];
  const [activeTab, setActiveTab] = useState<HubTab>('overview');
  const modalRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!tabs.some(t => t.id === activeTab)) setActiveTab(tabs[0].id);
  }, [isAdmin, tabs, activeTab]);

  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = ''; };
  }, [open]);

  // Focus management: trap Tab within the modal, focus it on open, and
  // restore focus to the trigger on close.
  useEffect(() => {
    if (!open) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const node = modalRef.current;
    const getFocusable = () =>
      node
        ? Array.from(
            node.querySelectorAll<HTMLElement>(
              'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
            ),
          ).filter((el) => el.offsetParent !== null)
        : [];
    (getFocusable()[0] || node)?.focus();
    const handleTab = (e: KeyboardEvent) => {
      if (e.key !== 'Tab') return;
      const items = getFocusable();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handleTab);
    return () => {
      document.removeEventListener('keydown', handleTab);
      previouslyFocused?.focus?.();
    };
  }, [open]);

  if (!open) return null;

  const templateLabel = TEMPLATE_LABELS[org.industry] || org.industry;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center" role="dialog" aria-modal="true" aria-label="Workspace Settings" data-testid="workspace-hub">
      <div className="absolute inset-0 bg-slate-900/50 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />

      <div ref={modalRef} tabIndex={-1} className="relative z-10 flex flex-col w-full h-full sm:h-[92vh] sm:max-h-[860px] sm:w-[92vw] sm:max-w-[1080px] sm:rounded-2xl bg-slate-50 shadow-2xl overflow-hidden outline-none">
        {/* Fixed Header */}
        <header className="flex items-center justify-between bg-[var(--accent-navy)] text-white px-5 py-3 flex-none">
          <div className="flex items-center gap-3 min-w-0">
            {/* Org avatar */}
            <div className="flex-none h-8 w-8 rounded-lg bg-orca-amber/20 border border-orca-amber/30 flex items-center justify-center">
              <span className="text-sm font-bold text-orca-amber leading-none">
                {(org.org_name || 'W').charAt(0).toUpperCase()}
              </span>
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-bold tracking-tight truncate leading-tight">{org.org_name || 'Workspace'}</h2>
              <div className="flex items-center gap-2 mt-0.5">
                <span className="text-[10px] text-slate-300 font-medium">{templateLabel}</span>
                {usage && (
                  <span className="hidden md:inline text-[10px] text-slate-400">
                    · {usage.usage.queries_this_month}/{usage.limits.monthly_query_limit} queries
                  </span>
                )}
              </div>
            </div>
          </div>
          <button type="button" onClick={onClose} aria-label="Đóng"
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 active:scale-95 transition-all min-h-[40px] min-w-[40px] flex items-center justify-center">
            <X className="h-4 w-4" />
          </button>
        </header>

        {/* Body: sidebar nav + content */}
        <div className="flex flex-1 min-h-0">
          {/* Desktop vertical nav */}
          <nav className="hidden sm:flex flex-col w-[196px] bg-white border-r border-slate-100 py-3 gap-0.5 px-2 flex-none" aria-label="Workspace tabs">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button key={tab.id} type="button" onClick={() => setActiveTab(tab.id)} role="tab" aria-selected={isActive}
                  className={`flex items-center gap-2.5 px-3 py-2 text-[13px] font-medium rounded-lg transition-all text-left w-full ${
                    isActive
                      ? 'bg-slate-900 text-white shadow-sm'
                      : 'text-slate-500 hover:text-slate-800 hover:bg-slate-50'
                  }`}>
                  <Icon className={`h-4 w-4 flex-none ${isActive ? 'text-orca-amber' : ''}`} />
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {/* Mobile horizontal tabs */}
          <div className="sm:hidden flex-none border-b border-slate-200 bg-white px-3 py-2 overflow-x-auto flex gap-1">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button key={tab.id} type="button" onClick={() => setActiveTab(tab.id)} role="tab" aria-selected={isActive}
                  className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium rounded-lg whitespace-nowrap min-h-[40px] transition-all ${
                    isActive ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'
                  }`}>
                  <Icon className="h-3.5 w-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Tab content */}
          <main className="flex-1 overflow-y-auto" role="tabpanel">
            {activeTab === 'overview' && <OverviewTab org={org} usage={usage} isAdmin={isAdmin} onNavigate={setActiveTab} />}
            {activeTab === 'data' && isAdmin && (
              <DataRagTab
                org={org}
                usage={usage}
                featureSettings={featureSettings}
                onUpdateAiExcelImportEnabled={onUpdateAiExcelImportEnabled}
                onUpdateWebSearchEnabled={onUpdateWebSearchEnabled}
                onWorkspaceRefresh={onWorkspaceRefresh}
              />
            )}
            {activeTab === 'members' && <MembersTab isAdmin={isAdmin} usage={usage} org={org} />}
            {activeTab === 'glossary' && isAdmin && <GlossaryTab />}
            {activeTab === 'memory' && <MemoryPanel />}
            {activeTab === 'reports' && <ReportsBriefingsTab org={org} userEmail={userEmail} />}
            {activeTab === 'cohort' && isSuperAdmin && <CohortTab />}
            {activeTab === 'keys' && isSuperAdmin && <KeysTab />}
          </main>
        </div>
      </div>
    </div>
  );
}

/* ─── Overview Tab ─── */
function OverviewTab({ org, usage, isAdmin, onNavigate }: { org: OrgSummaryResponse; usage: OrgUsageResponse | null; isAdmin: boolean; onNavigate: (tab: HubTab) => void }) {
  const templateLabel = TEMPLATE_LABELS[org.industry] || org.industry;
  const plan = org.tier || org.plan || 'trial';
  const hasData = Boolean(org.active_imported_at);
  const [coverage, setCoverage] = useState<DataCoverageResponse | null>(null);

  useEffect(() => {
    if (!hasData) return;
    getCurrentOrgDataCoverage().then(setCoverage).catch(() => {});
  }, [hasData]);

  const answerable = coverage?.questions.filter((q) => q.status === 'answerable') ?? [];
  const locked = coverage?.questions.filter((q) => q.status === 'locked') ?? [];

  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-5">
      <div>
        <h3 className="text-lg font-bold text-slate-900">{org.org_name || 'Workspace'}</h3>
        <p className="text-sm text-slate-500 mt-0.5">{templateLabel} · Gói {plan.charAt(0).toUpperCase() + plan.slice(1)}</p>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <StatCard label="Queries" value={`${usage?.usage.queries_this_month ?? 0}`} sub={`/ ${usage?.limits.monthly_query_limit ?? '∞'}`} />
        <StatCard label="Thành viên" value={`${usage?.usage.seats_used ?? 0}`} sub={`/ ${usage?.limits.seat_limit ?? '∞'}`} />
        <StatCard label="RAG docs" value={`${usage?.usage.rag_docs_uploaded ?? 0}`} sub={`/ ${usage?.limits.rag_doc_limit ?? 0}`} />
        <StatCard label="Trạng thái" value={org.onboarding_completed_at ? 'Sẵn sàng' : 'Đang setup'} sub={org.active_imported_at ? `Import: ${org.active_imported_at.slice(0,10)}` : ''} />
      </div>

      {/* Capability Card — shown when workspace has imported data */}
      {hasData && coverage && coverage.questions.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-sm font-semibold text-slate-800 mb-3">
            Thẻ năng lực — {answerable.length}/{coverage.questions.length} câu hỏi sẵn sàng
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-emerald-700">✅ Hỏi được ngay</p>
              <ul className="space-y-1">
                {answerable.slice(0, 5).map((q) => (
                  <li key={q.id} className="rounded-lg bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-800">{q.text}</li>
                ))}
                {answerable.length === 0 && <li className="text-xs text-slate-400">Chưa có dữ liệu để trả lời.</li>}
              </ul>
            </div>
            <div>
              <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500">🔒 Mở khóa thêm</p>
              <ul className="space-y-1">
                {locked.slice(0, 5).map((q) => (
                  <li key={q.id} className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs text-slate-500">
                    {q.text}
                    {(q.needs_tables_labels || q.needs_tables).length > 0 && (
                      <span className="block text-[10px] text-slate-400">
                        Cần: {(q.needs_tables_labels || q.needs_tables).join(', ')}
                      </span>
                    )}
                  </li>
                ))}
                {locked.length === 0 && <li className="text-xs text-emerald-600">Tất cả câu hỏi đã mở khóa!</li>}
              </ul>
            </div>
          </div>
          {isAdmin && locked.length > 0 && (
            <button
              onClick={() => onNavigate('data')}
              className="mt-3 text-xs font-medium text-cyan-700 hover:underline"
            >
              Import thêm dữ liệu để mở khóa →
            </button>
          )}
        </div>
      )}

      {isAdmin && (
        <div className="flex flex-wrap gap-2 pt-2">
          <button onClick={() => onNavigate('data')} className="px-3 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 transition-colors">
            Quản lý dữ liệu
          </button>
          <button onClick={() => onNavigate('members')} className="px-3 py-2 text-xs font-medium rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 transition-colors">
            Mời thành viên
          </button>
          <button onClick={() => onNavigate('glossary')} className="px-3 py-2 text-xs font-medium rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 transition-colors">
            Từ điển doanh nghiệp
          </button>
        </div>
      )}
    </div>
  );
}

function StatCard({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      <p className="text-[11px] font-medium text-slate-400 uppercase tracking-wide">{label}</p>
      <p className="mt-1 text-lg font-bold text-slate-900">{value}</p>
      {sub && <p className="text-[11px] text-slate-400">{sub}</p>}
    </div>
  );
}

/* ─── Data & RAG Tab ─── */
function DataRagTab({
  org,
  usage,
  featureSettings,
  onUpdateAiExcelImportEnabled,
  onUpdateWebSearchEnabled,
  onWorkspaceRefresh,
}: {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse | null;
  featureSettings?: OrgFeatureSettingsResponse | null;
  onUpdateAiExcelImportEnabled?: (enabled: boolean) => Promise<void> | void;
  onUpdateWebSearchEnabled?: (enabled: boolean) => Promise<void> | void;
  onWorkspaceRefresh: () => Promise<void> | void;
}) {
  const isReady = Boolean(org.onboarding_completed_at);
  const [showImport, setShowImport] = useState(false);
  const [importSuccess, setImportSuccess] = useState(false);
  const [aiExcelImportSaving, setAiExcelImportSaving] = useState(false);
  const [webSearchSaving, setWebSearchSaving] = useState(false);
  const aiExcelImport = featureSettings?.ai_excel_import || null;
  const webSearch = featureSettings?.web_search || null;

  const toggleAiExcelImport = async () => {
    if (!aiExcelImport || !aiExcelImport.allowed || !onUpdateAiExcelImportEnabled || aiExcelImportSaving) return;
    setAiExcelImportSaving(true);
    try {
      await onUpdateAiExcelImportEnabled(!aiExcelImport.enabled);
    } finally {
      setAiExcelImportSaving(false);
    }
  };

  const toggleWebSearch = async () => {
    if (!webSearch || !webSearch.allowed || !onUpdateWebSearchEnabled || webSearchSaving) return;
    setWebSearchSaving(true);
    try {
      await onUpdateWebSearchEnabled(!webSearch.enabled);
    } finally {
      setWebSearchSaving(false);
    }
  };

  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-6">
      <div>
        <h3 className="text-base font-bold text-slate-900">Dữ liệu & Tài liệu RAG</h3>
        <p className="text-sm text-slate-500 mt-0.5">Quản lý dữ liệu Excel và tài liệu tham chiếu cho ORCA.</p>
      </div>

      {webSearch && (
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-slate-900">Premium Web Search</p>
              <p className="text-xs leading-relaxed text-slate-500">
                {webSearch.allowed
                  ? 'Cho phép ORCA kết hợp dữ liệu nội bộ với bối cảnh web bên ngoài ngay trong khung chat.'
                  : webSearch.locked_reason || 'Feature này hiện chỉ mở cho workspace phù hợp.'}
              </p>
              <p className="text-[11px] font-medium text-slate-400">
                Tier yêu cầu: {webSearch.required_tiers.map((item) => item.charAt(0).toUpperCase() + item.slice(1)).join(' / ')}
              </p>
            </div>
            <button
              type="button"
              onClick={() => toggleWebSearch().catch(() => undefined)}
              disabled={!webSearch.allowed || webSearchSaving}
              className={`inline-flex min-h-[40px] items-center justify-center rounded-xl px-4 py-2 text-xs font-semibold transition-all ${
                webSearch.allowed
                  ? webSearch.enabled
                    ? 'bg-sky-100 text-sky-800 hover:bg-sky-200'
                    : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  : 'cursor-not-allowed border border-slate-200 bg-slate-100 text-slate-400'
              }`}
            >
              {webSearchSaving ? 'Đang lưu...' : webSearch.enabled ? 'Đang bật' : webSearch.allowed ? 'Đang tắt' : 'Bị khóa'}
            </button>
          </div>
        </div>
      )}

      {aiExcelImport && (
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-slate-900">Premium AI Excel Import</p>
              <p className="text-xs leading-relaxed text-slate-500">
                {aiExcelImport.allowed
                  ? 'Cho phép ORCA đọc file Excel không theo mẫu chuẩn và đề xuất mapping schema trước khi import.'
                  : aiExcelImport.locked_reason || 'Feature này hiện chỉ mở cho workspace phù hợp.'}
              </p>
              <p className="text-[11px] font-medium text-slate-400">
                Tier yêu cầu: {aiExcelImport.required_tiers.map((item) => item.charAt(0).toUpperCase() + item.slice(1)).join(' / ')}
              </p>
            </div>
            <button
              type="button"
              onClick={() => toggleAiExcelImport().catch(() => undefined)}
              disabled={!aiExcelImport.allowed || aiExcelImportSaving}
              className={`inline-flex min-h-[40px] items-center justify-center rounded-xl px-4 py-2 text-xs font-semibold transition-all ${
                aiExcelImport.allowed
                  ? aiExcelImport.enabled
                    ? 'bg-cyan-100 text-cyan-800 hover:bg-cyan-200'
                    : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                  : 'cursor-not-allowed border border-slate-200 bg-slate-100 text-slate-400'
              }`}
            >
              {aiExcelImportSaving ? 'Đang lưu...' : aiExcelImport.enabled ? 'Đang bật' : aiExcelImport.allowed ? 'Đang tắt' : 'Bị khóa'}
            </button>
          </div>
        </div>
      )}

      {(!isReady || showImport) && !importSuccess ? (
        <div className="space-y-3">
          {showImport && (
            <button onClick={() => setShowImport(false)} className="text-xs text-slate-500 hover:text-slate-700 transition-colors">← Quay lại tổng quan dữ liệu</button>
          )}
          <SetupWizard
            org={org}
            usage={usage}
            aiExcelImportState={aiExcelImport}
            onWorkspaceRefresh={async () => {
              await onWorkspaceRefresh();
              setImportSuccess(true);
            }}
            onExit={() => {
              setShowImport(false);
              setImportSuccess(true);
              onWorkspaceRefresh();
            }}
            initialStep={showImport ? 1 : undefined}
            forceInitialStep={showImport}
          />
        </div>
      ) : importSuccess ? (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 space-y-3">
          <p className="text-sm font-semibold text-emerald-800">Import thành công</p>
          <p className="text-xs text-emerald-700">Dữ liệu mới đã được nạp vào workspace. Bạn có thể hỏi ORCA ngay bây giờ.</p>
          <button onClick={() => { setImportSuccess(false); setShowImport(false); }}
            className="px-3 py-1.5 text-xs font-medium rounded-lg bg-emerald-700 text-white hover:bg-emerald-800 transition-colors">
            OK
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-semibold text-slate-800">Dữ liệu Excel</p>
                <p className="text-xs text-slate-500 mt-0.5">
                  {org.active_imported_at ? `Import gần nhất: ${org.active_imported_at.slice(0,10)}` : 'Chưa import dữ liệu'}
                  {org.active_import_source_path && <span className="ml-1 text-slate-400">· {org.active_import_source_path.split('/').pop()}</span>}
                </p>
              </div>
              <button onClick={() => setShowImport(true)} className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors">
                Import lại
              </button>
            </div>
          </div>

          {usage && <RagDocManager ragDocLimit={usage.limits.rag_doc_limit} />}
        </div>
      )}
    </div>
  );
}

/* ─── Members Tab ─── */
function MembersTab({ isAdmin, usage, org }: { isAdmin: boolean; usage: OrgUsageResponse | null; org: OrgSummaryResponse }) {
  const [members, setMembers] = useState<OrgMemberRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviting, setInviting] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try { setMembers(await listCurrentOrgMembers()); }
    catch (e) { setError(e instanceof Error ? e.message : 'Không tải được danh sách.'); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  const seatLimit = Number(usage?.limits.seat_limit || org.seat_limit || 0);
  const seatsUsed = usage?.usage.seats_used ?? members.length;
  const atLimit = seatLimit > 0 && seatsUsed >= seatLimit;

  const handleInvite = async () => {
    const email = inviteEmail.trim();
    if (!email) return;
    setInviting(true); setError(''); setMessage('');
    try {
      await inviteCurrentOrgMember({ email });
      setMessage(`Đã gửi lời mời tới ${email}.`);
      setInviteEmail(''); await load();
    } catch (e) { setError(e instanceof Error ? e.message : 'Không thể gửi lời mời.'); }
    finally { setInviting(false); }
  };

  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-bold text-slate-900">Thành viên</h3>
          {seatLimit > 0 && <p className="text-xs text-slate-500 mt-0.5">{seatsUsed}/{seatLimit} ghế đã dùng</p>}
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}
      {message && <p className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">{message}</p>}

      {/* Members table */}
      <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
        {loading ? (
          <div className="p-4 space-y-2">{[1,2,3].map(i => <div key={i} className="h-10 bg-slate-50 rounded animate-pulse" />)}</div>
        ) : members.length > 0 ? (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                <th className="text-left px-4 py-2.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Email</th>
                <th className="text-left px-4 py-2.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Vai trò</th>
                <th className="text-left px-4 py-2.5 text-[11px] font-semibold text-slate-500 uppercase tracking-wide">Trạng thái</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {members.map(m => (
                <tr key={m.user_id} className="hover:bg-slate-50/50">
                  <td className="px-4 py-2.5 text-slate-700 truncate max-w-[200px]">{m.user_email || m.user_id}</td>
                  <td className="px-4 py-2.5 capitalize text-slate-600">{m.role}</td>
                  <td className="px-4 py-2.5">{m.invite_pending ? <span className="text-xs text-amber-600 bg-amber-50 px-2 py-0.5 rounded-full">Chờ xác nhận</span> : <span className="text-xs text-emerald-600">Đang hoạt động</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="p-6 text-center text-sm text-slate-500">Chưa có thành viên nào ngoài bạn.</div>
        )}
      </div>

      {/* Invite form */}
      {isAdmin && !atLimit && (
        <div className="flex gap-2">
          <input type="email" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleInvite(); }}
            placeholder="email@example.com"
            className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm placeholder:text-slate-400 focus:border-slate-400 focus:outline-none focus:ring-1 focus:ring-slate-200" />
          <button type="button" onClick={handleInvite} disabled={inviting || !inviteEmail.trim()}
            className="shrink-0 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-slate-800 disabled:opacity-50">
            {inviting ? 'Đang gửi...' : 'Mời'}
          </button>
        </div>
      )}
      {isAdmin && atLimit && <p className="text-xs text-amber-700">Đã đạt giới hạn {seatLimit} ghế. Nâng gói để thêm.</p>}
    </div>
  );
}

/* ─── Glossary Tab (wraps OrgGlossaryPanel with better chrome) ─── */
function GlossaryTab() {
  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-4">
      <div>
        <h3 className="text-base font-bold text-slate-900">Từ điển doanh nghiệp</h3>
        <p className="text-sm text-slate-500 mt-0.5">Dạy ORCA hiểu thuật ngữ riêng của bạn. Khi bạn thêm từ, ORCA sẽ dùng đúng nghĩa này khi trả lời.</p>
      </div>
      <OrgGlossaryPanel isAdmin={true} />
    </div>
  );
}

/* ─── Reports & Briefings Tab ─── */
function ReportsBriefingsTab({ org, userEmail }: { org: OrgSummaryResponse; userEmail?: string | null }) {
  const [section, setSection] = useState<'reports' | 'series' | 'briefings'>('reports');

  return (
    <div className="p-5 sm:p-6 max-w-4xl space-y-4">
      <div className="flex items-center gap-2">
        <button onClick={() => setSection('reports')}
          className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${section === 'reports' ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'}`}>
          Báo cáo
        </button>
        <button onClick={() => setSection('briefings')}
          className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${section === 'briefings' ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'}`}>
          Briefings
        </button>
        <button onClick={() => setSection('series')}
          className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${section === 'series' ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'}`}>
          Định kỳ
        </button>
      </div>

      {section === 'reports' && (
        <div className="space-y-4">
          <DataHealthCard />
          <ArtifactsPanel org={org} />
        </div>
      )}

      {section === 'briefings' && (
        <BriefingsPanel org={org} userEmail={userEmail} />
      )}

      {section === 'series' && (
        <ArtifactsPanel org={org} mode="series" />
      )}
    </div>
  );
}

/* ─── RAG Document Manager (improved from old RagMultiUpload) ─── */
function RagDocManager({ ragDocLimit }: { ragDocLimit: number }) {
  const [docs, setDocs] = useState<OrgDocumentRecord[]>([]);
  const [uploading, setUploading] = useState<UploadingFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [urlInput, setUrlInput] = useState('');
  const [addingUrl, setAddingUrl] = useState(false);

  const ragUnavailable = ragDocLimit <= 0;
  const currentCount = docs.length;
  const atLimit = !ragUnavailable && currentCount >= ragDocLimit;

  const loadDocs = useCallback(async () => {
    setLoading(true); setError('');
    try { setDocs(await getOrgDocuments()); }
    catch (e) { setError(e instanceof Error ? e.message : 'Không tải được.'); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { if (!ragUnavailable) loadDocs(); else setLoading(false); }, [ragUnavailable, loadDocs]);

  const handleFiles = async (files: File[]) => {
    if (!files.length) return;
    const remaining = ragDocLimit - currentCount;
    const toUpload = files.slice(0, remaining);
    if (toUpload.length < files.length) setError(`Chỉ upload được ${remaining} tệp nữa (giới hạn ${ragDocLimit}).`);

    const batch: UploadingFile[] = toUpload.map((f, i) => ({ id: `${Date.now()}-${i}`, name: f.name, status: 'uploading' as const }));
    setUploading(prev => [...prev, ...batch]);

    for (let i = 0; i < toUpload.length; i++) {
      try {
        const res = await uploadOrgDocument(toUpload[i]);
        setUploading(prev => prev.map(u => u.id === batch[i].id ? {
          ...u,
          status: 'done' as const,
          conversionStatus: res.conversion_status,
          conversionWarning: res.conversion_warning,
          uploadHints: res.upload_hints || [],
        } : u));
      } catch (e) {
        setUploading(prev => prev.map(u => u.id === batch[i].id ? { ...u, status: 'error' as const, error: e instanceof Error ? e.message : 'Lỗi' } : u));
      }
    }
    await loadDocs();
    setTimeout(() => setUploading(prev => prev.filter(u => u.status === 'error')), 3000);
  };

  const handleAddUrl = async () => {
    const url = urlInput.trim();
    if (!url || addingUrl) return;
    if (atLimit) { setError(`Đã đạt giới hạn ${ragDocLimit} tài liệu.`); return; }
    setAddingUrl(true); setError('');
    const id = `url-${Date.now()}`;
    setUploading(prev => [...prev, { id, name: url, status: 'uploading' as const }]);
    try {
      await addOrgDocumentFromUrl(url);
      setUploading(prev => prev.map(u => u.id === id ? { ...u, status: 'done' as const } : u));
      setUrlInput('');
      await loadDocs();
    } catch (e) {
      setUploading(prev => prev.map(u => u.id === id ? { ...u, status: 'error' as const, error: e instanceof Error ? e.message : 'Không thêm được URL.' } : u));
    } finally {
      setAddingUrl(false);
      setTimeout(() => setUploading(prev => prev.filter(u => u.status === 'error')), 4000);
    }
  };

  const handleDelete = async (docId: string) => {
    try { await deleteOrgDocument(docId); setDocs(prev => prev.filter(d => d.doc_id !== docId)); }
    catch (e) { setError(e instanceof Error ? e.message : 'Không xóa được.'); }
  };

  if (ragUnavailable) return null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
      <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
        <div>
          <p className="text-sm font-semibold text-slate-800">Tài liệu RAG</p>
          <p className="text-[11px] text-slate-400">{currentCount}/{ragDocLimit} tệp · ORCA dùng để trả lời câu hỏi về tài liệu</p>
        </div>
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError('')} />}
      {atLimit && <div className="px-4 py-2 text-xs text-amber-700 bg-amber-50 border-b border-amber-100">Đã đạt giới hạn. Xóa bớt để upload thêm.</div>}

      {!atLimit && (
        <div className="border-b border-slate-100 px-4 py-3 space-y-3">
          <FileDropzone
            multiple
            accept={DOC_ACCEPT}
            onFiles={handleFiles}
            label="Kéo thả hoặc bấm để tải tài liệu"
            hint="PDF, DOCX, PPTX, TXT, MD, CSV, XLSX"
          />
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 shrink-0 text-slate-400" />
            <input
              type="url"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') handleAddUrl(); }}
              placeholder="Dán URL (website, quy định, báo giá…) để thêm như một tài liệu RAG"
              disabled={addingUrl}
              className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs focus:border-sky-400 focus:outline-none disabled:opacity-60"
            />
            <button
              type="button"
              onClick={handleAddUrl}
              disabled={!urlInput.trim() || addingUrl}
              className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-sky-700 disabled:opacity-50"
            >
              {addingUrl && <Loader2 className="h-3 w-3 animate-spin" />}
              {addingUrl ? 'Đang thêm…' : 'Thêm từ URL'}
            </button>
          </div>
        </div>
      )}

      {/* Upload progress */}
      {uploading.length > 0 && (
        <div className="px-4 py-2 border-b border-slate-100 space-y-1">
          {uploading.map(u => (
            <div key={u.id} className="space-y-1">
              <div className="flex items-center gap-2 text-xs">
                {u.status === 'uploading' && <Loader2 className="h-3 w-3 animate-spin text-slate-500" />}
                {u.status === 'done' && <CheckCircle2 className="h-3 w-3 text-emerald-500" />}
                {u.status === 'error' && <AlertCircle className="h-3 w-3 text-red-500" />}
                <span className="truncate flex-1 text-slate-600">{u.name}</span>
                {u.status === 'done' && u.conversionStatus === 'converted' && (
                  <span className="text-emerald-600 text-[10px] shrink-0">Đã chuẩn hóa tài liệu để ORCA đọc tốt hơn</span>
                )}
                {u.status === 'done' && u.conversionStatus === 'failed' && u.conversionWarning && (
                  <span className="text-amber-500 text-[10px] shrink-0" title={u.conversionWarning}>Chuẩn hóa bị bỏ qua</span>
                )}
                {u.error && <span className="text-red-400 text-[10px]">{u.error}</span>}
              </div>
              {u.status === 'done' && u.uploadHints?.map((hint, idx) => (
                <div key={`${u.id}-hint-${idx}`} className="ml-5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  {hint.message}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}

      {/* Documents list */}
      {loading ? (
        <div className="p-4 space-y-2">{[1,2].map(i => <div key={i} className="h-8 bg-slate-50 rounded animate-pulse" />)}</div>
      ) : docs.length > 0 ? (
        <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto">
          {docs.map(doc => (
            <div key={doc.doc_id} className="flex items-center gap-3 px-4 py-2.5 hover:bg-slate-50/50 transition-colors">
              <span className="flex-1 text-sm text-slate-700 truncate">{doc.title}</span>
              <span className="text-[10px] text-slate-400 shrink-0">{doc.doc_type}</span>
              <button onClick={() => handleDelete(doc.doc_id)} aria-label={`Xóa ${doc.title}`}
                className="p-1 text-slate-300 hover:text-red-500 transition-colors">
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      ) : (
        <div className="p-6 text-center text-sm text-slate-400">Chưa có tài liệu. Tải lên PDF, DOCX hoặc TXT để ORCA tham chiếu khi trả lời.</div>
      )}
    </div>
  );
}

/* ─── Cohort Monitor Tab (superadmin) ─── */
const INDUSTRY_SHORT: Record<string, string> = {
  heavy_industry: 'Heavy', commerce_logistics: 'Commerce',
  real_estate_services: 'RealEst.', mechanical_manufacturing: 'Mechanic.',
};

function CohortTab() {
  const [data, setData] = useState<{ summary: { total_orgs: number; activated: number; with_data: number; total_queries: number }; orgs: OrgCohortRow[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    getOpsCohort()
      .then(setData)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Không tải được cohort.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <div className="p-6 text-sm text-slate-500">Đang tải cohort...</div>;
  if (error) return <div className="p-6 text-sm text-red-600">{error}</div>;
  if (!data) return null;

  const { summary, orgs } = data;

  return (
    <div className="p-5 sm:p-6 max-w-5xl space-y-5">
      <div>
        <h3 className="text-base font-bold text-slate-900">Pilot Cohort Monitor</h3>
        <p className="text-xs text-slate-500 mt-0.5">Theo dõi trạng thái toàn bộ org trong pilot.</p>
      </div>

      {/* Summary row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[
          { label: 'Tổng org', value: summary.total_orgs },
          { label: 'Đã kích hoạt', value: `${summary.activated} / ${summary.total_orgs}` },
          { label: 'Có data', value: `${summary.with_data} / ${summary.total_orgs}` },
          { label: 'Tổng query', value: summary.total_queries.toLocaleString('vi-VN') },
        ].map(s => (
          <div key={s.label} className="rounded-xl border border-slate-200 bg-white p-3">
            <p className="text-[11px] font-medium text-slate-400 uppercase tracking-wide">{s.label}</p>
            <p className="mt-1 text-lg font-bold text-slate-900">{s.value}</p>
          </div>
        ))}
      </div>

      {/* Org table */}
      <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm min-w-[640px]">
            <thead className="bg-slate-50 border-b border-slate-100">
              <tr>
                {['Org', 'Template', 'Admin', 'Joined', 'Kích hoạt', 'Data', 'Queries', 'Plan'].map(h => (
                  <th key={h} className="text-left px-3 py-2 text-[11px] font-semibold text-slate-500 uppercase tracking-wide whitespace-nowrap">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {orgs.map(org => (
                <tr key={org.org_id} className="hover:bg-slate-50/50">
                  <td className="px-3 py-2 font-medium text-slate-800 max-w-[140px] truncate" title={org.org_id}>{org.org_name || org.org_id}</td>
                  <td className="px-3 py-2 text-slate-500 whitespace-nowrap">{INDUSTRY_SHORT[org.industry] || org.industry}</td>
                  <td className="px-3 py-2 text-slate-600 max-w-[160px] truncate text-xs">{org.admin_email || '—'}</td>
                  <td className="px-3 py-2 text-slate-400 whitespace-nowrap text-xs">{org.created_at ? org.created_at.slice(0, 10) : '—'}</td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {org.is_activated
                      ? <span className="text-xs text-emerald-600 font-semibold">✓ {org.activated_at?.slice(0, 10)}</span>
                      : <span className="text-xs text-slate-400">—</span>}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    {org.has_data
                      ? <span className="text-xs text-cyan-600 font-semibold">✓ {org.active_imported_at?.slice(0, 10)}</span>
                      : <span className="text-xs text-slate-400">—</span>}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-slate-700">{Number(org.query_count || 0).toLocaleString('vi-VN')}</td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                      {org.tier || org.plan}
                    </span>
                  </td>
                </tr>
              ))}
              {orgs.length === 0 && (
                <tr><td colSpan={8} className="px-3 py-6 text-center text-sm text-slate-400">Chưa có org nào.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* ─── Key Management Tab (superadmin) ─── */
function KeysTab() {
  const [keys, setKeys] = useState<OpsKeyRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tier, setTier] = useState<'starter' | 'growth' | 'business'>('growth');
  const [email, setEmail] = useState('');
  const [notes, setNotes] = useState('');
  const [issuing, setIssuing] = useState(false);
  const [newKey, setNewKey] = useState('');

  const loadKeys = useCallback(async () => {
    setLoading(true); setError('');
    try { setKeys((await getOpsKeys()).keys); }
    catch (e: unknown) { setError(e instanceof Error ? e.message : 'Không tải được keys.'); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { loadKeys(); }, [loadKeys]);

  const handleIssue = async () => {
    setIssuing(true); setError(''); setNewKey('');
    try {
      const result = await issueOpsKey({ tier, email: email.trim() || undefined, notes: notes.trim() || undefined });
      setNewKey(result.key);
      setEmail(''); setNotes('');
      await loadKeys();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Không tạo được key.');
    } finally { setIssuing(false); }
  };

  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-5">
      <div>
        <h3 className="text-base font-bold text-slate-900">Key Management</h3>
        <p className="text-xs text-slate-500 mt-0.5">Phát và theo dõi activation key cho khách hàng pilot.</p>
      </div>

      {/* Issue form */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
        <p className="text-sm font-semibold text-slate-800">Phát key mới</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <label className="text-xs font-medium text-slate-600 block mb-1">Tier</label>
            <select value={tier} onChange={e => setTier(e.target.value as typeof tier)}
              className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-cyan-200">
              <option value="starter">Starter</option>
              <option value="growth">Growth</option>
              <option value="business">Business</option>
            </select>
          </div>
          <div>
            <label className="text-xs font-medium text-slate-600 block mb-1">Email khách (tuỳ chọn)</label>
            <input type="email" value={email} onChange={e => setEmail(e.target.value)}
              placeholder="khach@congty.com"
              className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-cyan-200" />
          </div>
          <div>
            <label className="text-xs font-medium text-slate-600 block mb-1">Ghi chú</label>
            <input type="text" value={notes} onChange={e => setNotes(e.target.value)}
              placeholder="Tên cty · ngày ký"
              className="w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-cyan-200" />
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button type="button" onClick={handleIssue} disabled={issuing}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50">
            {issuing ? 'Đang tạo...' : 'Tạo key'}
          </button>
          {newKey && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2">
              <code className="text-sm font-mono font-bold text-emerald-800 tracking-wider select-all">{newKey}</code>
              <button type="button" onClick={() => navigator.clipboard.writeText(newKey)}
                className="text-[11px] text-emerald-700 hover:underline shrink-0">Copy</button>
            </div>
          )}
        </div>
        {error && <p className="text-xs text-red-600">{error}</p>}
      </div>

      {/* Keys list */}
      {loading ? (
        <div className="text-sm text-slate-400">Đang tải...</div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[540px]">
              <thead className="bg-slate-50 border-b border-slate-100">
                <tr>
                  {['Key', 'Tier', 'Email', 'Ghi chú', 'Ngày phát', 'Trạng thái'].map(h => (
                    <th key={h} className="text-left px-3 py-2 text-[11px] font-semibold text-slate-500 uppercase tracking-wide whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {keys.map(k => (
                  <tr key={k.key} className="hover:bg-slate-50/50">
                    <td className="px-3 py-2 font-mono text-xs text-slate-800 select-all">{k.key}</td>
                    <td className="px-3 py-2 capitalize text-slate-600">{k.tier}</td>
                    <td className="px-3 py-2 text-xs text-slate-500 max-w-[140px] truncate">{k.issued_to_email || '—'}</td>
                    <td className="px-3 py-2 text-xs text-slate-400 max-w-[120px] truncate">{k.notes || '—'}</td>
                    <td className="px-3 py-2 text-xs text-slate-400 whitespace-nowrap">{k.issued_at?.slice(0, 10)}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {k.redeemed_at
                        ? <span className="text-xs text-emerald-600 font-semibold">✓ Đã dùng {k.redeemed_at.slice(0, 10)}</span>
                        : <span className="text-xs text-amber-600 font-medium">○ Chưa dùng</span>}
                    </td>
                  </tr>
                ))}
                {keys.length === 0 && (
                  <tr><td colSpan={6} className="px-3 py-6 text-center text-sm text-slate-400">Chưa có key nào được phát.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

/* ─── Shared UI Components ─── */
interface UploadingFile { id: string; name: string; status: 'uploading' | 'done' | 'error'; error?: string; conversionStatus?: string; conversionWarning?: string; uploadHints?: OrgDocumentUploadHint[]; }

function ErrorBanner({ message, onRetry, onDismiss }: { message: string; onRetry?: () => void; onDismiss?: () => void }) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 flex items-center justify-between gap-2">
      <span className="truncate">{message}</span>
      {onRetry && <button onClick={onRetry} className="text-xs underline shrink-0">Thử lại</button>}
      {onDismiss && <button onClick={onDismiss} className="text-xs underline shrink-0">Đóng</button>}
    </div>
  );
}
