import { useState, useEffect, useCallback, useRef } from 'react';
import { X, LayoutDashboard, Database, Users, BookOpen, FileBarChart, Trash2, AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { SetupWizard } from './SetupWizard';
import { ArtifactsPanel } from './ArtifactsPanel';
import { OrgGlossaryPanel } from './OrgGlossaryPanel';
import { BriefingsPanel } from './BriefingsPanel';
import { DataHealthCard } from './DataHealthCard';
import { FileDropzone } from './FileDropzone';
import { uploadOrgDocument, getOrgDocuments, deleteOrgDocument, listCurrentOrgMembers, inviteCurrentOrgMember } from '../api';
import type { OrgSummaryResponse, OrgUsageResponse, OrgDocumentRecord, OrgMemberRecord } from '../types';

type HubTab = 'overview' | 'data' | 'members' | 'glossary' | 'reports';

// RAG document formats (matched by extension regardless of MIME).
const DOC_ACCEPT = {
  'application/pdf': ['.pdf'],
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
  'application/msword': ['.doc'],
  'text/plain': ['.txt'],
  'text/markdown': ['.md'],
  'text/csv': ['.csv'],
};

interface WorkspaceHubProps {
  open: boolean;
  onClose: () => void;
  isAdmin: boolean;
  org: OrgSummaryResponse;
  usage: OrgUsageResponse | null;
  userEmail?: string | null;
  onWorkspaceRefresh: () => Promise<void> | void;
}

const TEMPLATE_LABELS: Record<string, string> = {
  heavy_industry: 'Công nghiệp nặng',
  commerce_logistics: 'Thương mại & Logistics',
  real_estate_services: 'Bất động sản & Dịch vụ',
  mechanical_manufacturing: 'Cơ khí & Sản xuất',
};

const ADMIN_TABS: Array<{ id: HubTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Tổng quan', icon: LayoutDashboard },
  { id: 'data', label: 'Dữ liệu & RAG', icon: Database },
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'glossary', label: 'Từ điển', icon: BookOpen },
  { id: 'reports', label: 'Báo cáo & Briefings', icon: FileBarChart },
];

const MEMBER_TABS: Array<{ id: HubTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Tổng quan', icon: LayoutDashboard },
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'reports', label: 'Báo cáo & Briefings', icon: FileBarChart },
];

export function WorkspaceHub({ open, onClose, isAdmin, org, usage, userEmail, onWorkspaceRefresh }: WorkspaceHubProps) {
  const tabs = isAdmin ? ADMIN_TABS : MEMBER_TABS;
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
        <header className="flex items-center justify-between bg-slate-900 text-white px-5 py-3.5 flex-none">
          <div className="flex items-center gap-3 min-w-0">
            <h2 className="text-sm font-bold tracking-wide truncate">Quản lý workspace</h2>
            <span className="hidden sm:inline-flex items-center gap-1.5 text-[11px] text-slate-300 bg-slate-800 px-2 py-0.5 rounded-full">
              {templateLabel}
            </span>
            {usage && (
              <span className="hidden md:inline-flex items-center gap-1.5 text-[11px] text-slate-400">
                {usage.usage.queries_this_month}/{usage.limits.monthly_query_limit} queries · {usage.usage.seats_used}/{usage.limits.seat_limit} seats
              </span>
            )}
          </div>
          <button type="button" onClick={onClose} aria-label="Đóng" className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors min-h-[44px] min-w-[44px] flex items-center justify-center">
            <X className="h-5 w-5" />
          </button>
        </header>

        {/* Body: sidebar nav + content */}
        <div className="flex flex-1 min-h-0">
          {/* Desktop vertical nav */}
          <nav className="hidden sm:flex flex-col w-[200px] bg-white border-r border-slate-200 py-2 flex-none" aria-label="Workspace tabs">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              return (
                <button key={tab.id} type="button" onClick={() => setActiveTab(tab.id)} role="tab" aria-selected={activeTab === tab.id}
                  className={`flex items-center gap-2.5 px-4 py-2.5 text-[13px] font-medium transition-colors text-left w-full ${
                    activeTab === tab.id ? 'bg-slate-100 text-slate-900 border-r-2 border-slate-900' : 'text-slate-500 hover:text-slate-700 hover:bg-slate-50'
                  }`}>
                  <Icon className="h-4 w-4 flex-none" />
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {/* Mobile horizontal tabs */}
          <div className="sm:hidden flex-none border-b border-slate-200 bg-white px-3 py-2 overflow-x-auto flex gap-1">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              return (
                <button key={tab.id} type="button" onClick={() => setActiveTab(tab.id)} role="tab" aria-selected={activeTab === tab.id}
                  className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium rounded-lg whitespace-nowrap min-h-[44px] transition-colors ${
                    activeTab === tab.id ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-100'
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
            {activeTab === 'data' && isAdmin && <DataRagTab org={org} usage={usage} onWorkspaceRefresh={onWorkspaceRefresh} />}
            {activeTab === 'members' && <MembersTab isAdmin={isAdmin} usage={usage} org={org} />}
            {activeTab === 'glossary' && isAdmin && <GlossaryTab />}
            {activeTab === 'reports' && <ReportsBriefingsTab org={org} userEmail={userEmail} />}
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
function DataRagTab({ org, usage, onWorkspaceRefresh }: { org: OrgSummaryResponse; usage: OrgUsageResponse | null; onWorkspaceRefresh: () => Promise<void> | void }) {
  const isReady = Boolean(org.onboarding_completed_at);
  const [showImport, setShowImport] = useState(false);
  const [importSuccess, setImportSuccess] = useState(false);

  return (
    <div className="p-5 sm:p-6 max-w-3xl space-y-6">
      <div>
        <h3 className="text-base font-bold text-slate-900">Dữ liệu & Tài liệu RAG</h3>
        <p className="text-sm text-slate-500 mt-0.5">Quản lý dữ liệu Excel và tài liệu tham chiếu cho ORCA.</p>
      </div>

      {(!isReady || showImport) && !importSuccess ? (
        <div className="space-y-3">
          {showImport && (
            <button onClick={() => setShowImport(false)} className="text-xs text-slate-500 hover:text-slate-700 transition-colors">← Quay lại tổng quan dữ liệu</button>
          )}
          <SetupWizard
            org={org}
            usage={usage}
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
  const [section, setSection] = useState<'reports' | 'briefings'>('reports');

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
      </div>

      {section === 'reports' && (
        <div className="space-y-4">
          <DataHealthCard />
          <ArtifactsPanel />
        </div>
      )}

      {section === 'briefings' && (
        <BriefingsPanel org={org} userEmail={userEmail} />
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
        await uploadOrgDocument(toUpload[i]);
        setUploading(prev => prev.map(u => u.id === batch[i].id ? { ...u, status: 'done' as const } : u));
      } catch (e) {
        setUploading(prev => prev.map(u => u.id === batch[i].id ? { ...u, status: 'error' as const, error: e instanceof Error ? e.message : 'Lỗi' } : u));
      }
    }
    await loadDocs();
    setTimeout(() => setUploading(prev => prev.filter(u => u.status === 'error')), 3000);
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
        <div className="border-b border-slate-100 px-4 py-3">
          <FileDropzone
            multiple
            accept={DOC_ACCEPT}
            onFiles={handleFiles}
            label="Kéo thả hoặc bấm để tải tài liệu"
            hint="PDF, DOCX, TXT, MD, CSV"
          />
        </div>
      )}

      {/* Upload progress */}
      {uploading.length > 0 && (
        <div className="px-4 py-2 border-b border-slate-100 space-y-1">
          {uploading.map(u => (
            <div key={u.id} className="flex items-center gap-2 text-xs">
              {u.status === 'uploading' && <Loader2 className="h-3 w-3 animate-spin text-slate-500" />}
              {u.status === 'done' && <CheckCircle2 className="h-3 w-3 text-emerald-500" />}
              {u.status === 'error' && <AlertCircle className="h-3 w-3 text-red-500" />}
              <span className="truncate flex-1 text-slate-600">{u.name}</span>
              {u.error && <span className="text-red-400 text-[10px]">{u.error}</span>}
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

/* ─── Shared UI Components ─── */
interface UploadingFile { id: string; name: string; status: 'uploading' | 'done' | 'error'; error?: string; }

function ErrorBanner({ message, onRetry, onDismiss }: { message: string; onRetry?: () => void; onDismiss?: () => void }) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 flex items-center justify-between gap-2">
      <span className="truncate">{message}</span>
      {onRetry && <button onClick={onRetry} className="text-xs underline shrink-0">Thử lại</button>}
      {onDismiss && <button onClick={onDismiss} className="text-xs underline shrink-0">Đóng</button>}
    </div>
  );
}
