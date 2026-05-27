import { useState, useEffect, useCallback, useRef } from 'react';
import { X, Settings, FileText, BookOpen, Mail, Users, Upload, Trash2, AlertCircle, CheckCircle2, Loader2 } from 'lucide-react';
import { SetupWizard } from './SetupWizard';
import { ArtifactsPanel } from './ArtifactsPanel';
import { OrgGlossaryPanel } from './OrgGlossaryPanel';
import { BriefingsPanel } from './BriefingsPanel';
import { DataHealthCard } from './DataHealthCard';
import { uploadOrgDocument, getOrgDocuments, deleteOrgDocument, listCurrentOrgMembers, inviteCurrentOrgMember } from '../api';
import type { OrgSummaryResponse, OrgUsageResponse, OrgDocumentRecord, OrgMemberRecord } from '../types';

type HubTab = 'setup' | 'members' | 'reports' | 'glossary' | 'briefings';

interface WorkspaceHubProps {
  open: boolean;
  onClose: () => void;
  isAdmin: boolean;
  org: OrgSummaryResponse;
  usage: OrgUsageResponse | null;
  userEmail?: string | null;
  onWorkspaceRefresh: () => Promise<void> | void;
}

const ADMIN_TABS: Array<{ id: HubTab; label: string; icon: typeof Settings }> = [
  { id: 'setup', label: 'Thiết lập', icon: Settings },
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'reports', label: 'Báo cáo', icon: FileText },
  { id: 'glossary', label: 'Từ điển', icon: BookOpen },
  { id: 'briefings', label: 'Briefings', icon: Mail },
];

const MEMBER_TABS: Array<{ id: HubTab; label: string; icon: typeof Settings }> = [
  { id: 'members', label: 'Thành viên', icon: Users },
  { id: 'reports', label: 'Báo cáo', icon: FileText },
  { id: 'briefings', label: 'Briefings', icon: Mail },
];

export function WorkspaceHub({ open, onClose, isAdmin, org, usage, userEmail, onWorkspaceRefresh }: WorkspaceHubProps) {
  const tabs = isAdmin ? ADMIN_TABS : MEMBER_TABS;
  const [activeTab, setActiveTab] = useState<HubTab>(tabs[0].id);
  const modalRef = useRef<HTMLDivElement>(null);

  // Reset to first available tab when role changes
  useEffect(() => {
    if (!tabs.some(t => t.id === activeTab)) {
      setActiveTab(tabs[0].id);
    }
  }, [isAdmin, tabs, activeTab]);

  // Close on Escape
  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [open, onClose]);

  // Trap focus inside modal when open
  useEffect(() => {
    if (!open) return;
    document.body.style.overflow = 'hidden';
    return () => { document.body.style.overflow = ''; };
  }, [open]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      role="dialog"
      aria-modal="true"
      aria-label="Workspace Hub"
      data-testid="workspace-hub"
    >
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-slate-950/40 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />

      {/* Modal */}
      <div
        ref={modalRef}
        className="relative z-10 flex flex-col w-full h-full sm:h-[90vh] sm:max-h-[800px] sm:w-[90vw] sm:max-w-[960px] sm:rounded-2xl bg-white shadow-2xl overflow-hidden"
      >
        {/* Header: tabs + close */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 flex-none">
          <nav className="flex gap-1 overflow-x-auto" aria-label="Workspace hub tabs">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`flex items-center gap-2 px-3 py-2 text-sm font-medium rounded-lg whitespace-nowrap transition-colors min-h-[44px] ${
                    activeTab === tab.id
                      ? 'bg-slate-800 text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-800'
                  }`}
                  aria-selected={activeTab === tab.id}
                  role="tab"
                >
                  <Icon className="h-4 w-4" />
                  {tab.label}
                </button>
              );
            })}
          </nav>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="flex-none ml-3 p-2 rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-700 transition-colors min-h-[44px] min-w-[44px] flex items-center justify-center"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Tab content */}
        <div className="flex-1 overflow-y-auto" role="tabpanel">
          {activeTab === 'setup' && isAdmin && (
            <HubSetupTab org={org} usage={usage} onWorkspaceRefresh={onWorkspaceRefresh} />
          )}
          {activeTab === 'members' && <HubMembersTab isAdmin={isAdmin} usage={usage} org={org} />}
          {activeTab === 'reports' && <HubReportsTab />}
          {activeTab === 'glossary' && isAdmin && (
            <OrgGlossaryPanel isAdmin={isAdmin} />
          )}
          {activeTab === 'briefings' && (
            <div className="p-4 max-w-4xl mx-auto">
              <BriefingsPanel org={org} userEmail={userEmail} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ─── Setup Tab (reuses SetupWizard + RAG multi-upload) ─── */
function HubSetupTab({
  org,
  usage,
  onWorkspaceRefresh,
}: {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse | null;
  onWorkspaceRefresh: () => Promise<void> | void;
}) {
  return (
    <div className="p-4 max-w-4xl mx-auto space-y-6">
      <SetupWizard
        org={org}
        usage={usage}
        onWorkspaceRefresh={onWorkspaceRefresh}
        onExit={() => { /* no-op in modal context */ }}
        hideDocUpload
      />
      {usage && (
        <RagMultiUpload
          ragDocLimit={usage.limits.rag_doc_limit}
          ragDocsUploaded={usage.usage.rag_docs_uploaded}
        />
      )}
    </div>
  );
}

/* ─── Reports Tab (Artifacts + compact Data Health) ─── */
function HubReportsTab() {
  return (
    <div className="p-4 max-w-4xl mx-auto space-y-4">
      {/* Data-health trigger pinned top-right */}
      <div className="flex justify-end">
        <div className="w-full sm:w-auto sm:min-w-[300px] sm:max-w-md">
          <DataHealthCard />
        </div>
      </div>
      <ArtifactsPanel />
    </div>
  );
}


/* ─── Members Tab (list for all; invite for admin) ─── */
function HubMembersTab({
  isAdmin,
  usage,
  org,
}: {
  isAdmin: boolean;
  usage: OrgUsageResponse | null;
  org: OrgSummaryResponse;
}) {
  const [members, setMembers] = useState<OrgMemberRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviting, setInviting] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setMembers(await listCurrentOrgMembers());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không tải được danh sách thành viên.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const seatLimit = Number(usage?.limits.seat_limit || org.seat_limit || 0);
  const seatsUsed = usage?.usage.seats_used ?? members.length;
  const atLimit = seatLimit > 0 && seatsUsed >= seatLimit;

  const handleInvite = async () => {
    const email = inviteEmail.trim();
    if (!email) return;
    setInviting(true);
    setError('');
    setMessage('');
    try {
      await inviteCurrentOrgMember({ email });
      setMessage(`Đã gửi lời mời tới ${email}.`);
      setInviteEmail('');
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể gửi lời mời.');
    } finally {
      setInviting(false);
    }
  };

  return (
    <div className="p-4 max-w-3xl mx-auto space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-800">Thành viên workspace</h3>
        {seatLimit > 0 && (
          <span className="text-xs text-slate-500">{seatsUsed}/{seatLimit} ghế đã dùng</span>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={load} className="text-xs underline ml-2">Thử lại</button>
        </div>
      )}

      {loading ? (
        <p className="text-xs text-slate-500">Đang tải danh sách...</p>
      ) : members.length > 0 ? (
        <div className="space-y-1">
          {members.map((m) => (
            <div key={m.user_id} className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm">
              <span className="flex-1 truncate text-slate-700">{m.user_email || m.user_id}</span>
              <span className="shrink-0 capitalize text-slate-500">{m.role}</span>
              {m.invite_pending && <span className="shrink-0 text-xs text-amber-600">Chờ xác nhận</span>}
            </div>
          ))}
        </div>
      ) : (
        <p className="text-sm text-slate-500">Chưa có thành viên nào.</p>
      )}

      {isAdmin && (
        <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-4 space-y-2">
          <p className="text-sm font-semibold text-slate-900">Mời thành viên</p>
          {message && <p className="text-xs text-emerald-700">{message}</p>}
          {atLimit ? (
            <p className="text-xs text-amber-700">
              Đã đạt giới hạn {seatLimit} thành viên. Nâng gói để thêm.
            </p>
          ) : (
            <div className="flex gap-2">
              <input
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') handleInvite(); }}
                placeholder="email@example.com"
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm placeholder:text-slate-400 focus:border-cyan-300 focus:outline-none focus:ring-2 focus:ring-cyan-100"
              />
              <button
                type="button"
                onClick={handleInvite}
                disabled={inviting || !inviteEmail.trim()}
                className="shrink-0 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {inviting ? 'Đang gửi...' : 'Mời'}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/* ─── RAG Multi-Upload Component ─── */
interface UploadingFile {
  id: string;
  name: string;
  status: 'uploading' | 'done' | 'error';
  error?: string;
}

function RagMultiUpload({
  ragDocLimit,
}: {
  ragDocLimit: number;
  ragDocsUploaded: number;
}) {
  const [docs, setDocs] = useState<OrgDocumentRecord[]>([]);
  const [uploading, setUploading] = useState<UploadingFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const ragUnavailable = ragDocLimit <= 0;
  const currentCount = docs.length;
  const atLimit = !ragUnavailable && currentCount >= ragDocLimit;

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const items = await getOrgDocuments();
      setDocs(items);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể tải danh sách tài liệu.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!ragUnavailable) loadDocs();
    else setLoading(false);
  }, [ragUnavailable, loadDocs]);

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;

    const remainingSlots = ragDocLimit - currentCount;
    const filesToUpload = Array.from(files).slice(0, remainingSlots);

    if (filesToUpload.length < files.length) {
      setError(`Chỉ có thể upload thêm ${remainingSlots} tệp (giới hạn ${ragDocLimit} tệp).`);
    }

    const newUploading: UploadingFile[] = filesToUpload.map((f, i) => ({
      id: `${Date.now()}-${i}`,
      name: f.name,
      status: 'uploading' as const,
    }));

    setUploading(prev => [...prev, ...newUploading]);

    for (let i = 0; i < filesToUpload.length; i++) {
      const file = filesToUpload[i];
      const uploadId = newUploading[i].id;
      try {
        await uploadOrgDocument(file);
        setUploading(prev =>
          prev.map(u => u.id === uploadId ? { ...u, status: 'done' as const } : u)
        );
      } catch (e) {
        setUploading(prev =>
          prev.map(u => u.id === uploadId ? { ...u, status: 'error' as const, error: e instanceof Error ? e.message : 'Lỗi upload' } : u)
        );
      }
    }

    // Refresh docs list after all uploads
    await loadDocs();

    // Clear completed uploads after a short delay
    setTimeout(() => {
      setUploading(prev => prev.filter(u => u.status === 'error'));
    }, 3000);
  };

  const handleDelete = async (docId: string) => {
    try {
      await deleteOrgDocument(docId);
      setDocs(prev => prev.filter(d => d.doc_id !== docId));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể xóa tài liệu.');
    }
  };

  if (ragUnavailable) return null;

  return (
    <div className="border border-slate-200 rounded-xl p-4 bg-white space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">📄 Tài liệu RAG</h3>
          <p className="text-xs text-slate-500 mt-0.5">
            {currentCount}/{ragDocLimit} tệp đã upload
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError('')} className="text-xs underline ml-2">Đóng</button>
        </div>
      )}

      {/* Upload area */}
      {!atLimit && (
        <div
          onClick={() => fileInputRef.current?.click()}
          className="border-2 border-dashed border-slate-200 rounded-lg p-4 text-center cursor-pointer hover:border-cyan-300 hover:bg-cyan-50/30 transition-colors"
        >
          <Upload className="h-5 w-5 mx-auto text-slate-400 mb-1" />
          <p className="text-sm text-slate-600">Bấm để chọn tệp (nhiều tệp cùng lúc)</p>
          <p className="text-xs text-slate-400 mt-0.5">PDF, DOCX, TXT, MD</p>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.doc,.txt,.md,.csv"
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
        </div>
      )}

      {atLimit && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-700">
          Đã đạt giới hạn {ragDocLimit} tệp. Xóa bớt để upload thêm.
        </div>
      )}

      {/* Upload progress */}
      {uploading.length > 0 && (
        <div className="space-y-1">
          {uploading.map(u => (
            <div key={u.id} className="flex items-center gap-2 text-xs py-1">
              {u.status === 'uploading' && <Loader2 className="h-3 w-3 animate-spin text-cyan-600" />}
              {u.status === 'done' && <CheckCircle2 className="h-3 w-3 text-emerald-600" />}
              {u.status === 'error' && <AlertCircle className="h-3 w-3 text-red-600" />}
              <span className="truncate flex-1 text-slate-700">{u.name}</span>
              {u.error && <span className="text-red-500 text-[11px]">{u.error}</span>}
            </div>
          ))}
        </div>
      )}

      {/* Existing docs list */}
      {loading && (
        <div className="space-y-2">
          {[1, 2].map(i => <div key={i} className="h-8 bg-slate-100 rounded animate-pulse" />)}
        </div>
      )}

      {!loading && docs.length > 0 && (
        <div className="space-y-1 max-h-40 overflow-y-auto">
          {docs.map(doc => (
            <div key={doc.doc_id} className="flex items-center gap-2 rounded-lg border border-slate-100 px-3 py-2 hover:bg-slate-50 transition-colors">
              <span className="flex-1 text-sm text-slate-700 truncate">{doc.title}</span>
              <button
                onClick={() => handleDelete(doc.doc_id)}
                className="flex-none p-1 text-slate-400 hover:text-red-600 transition-colors"
                aria-label={`Xóa ${doc.title}`}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      {!loading && docs.length === 0 && !error && (
        <p className="text-xs text-slate-400 text-center py-2">Chưa có tài liệu nào.</p>
      )}
    </div>
  );
}
