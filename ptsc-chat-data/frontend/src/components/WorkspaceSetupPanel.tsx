import { useCallback, useEffect, useMemo, useState } from 'react';
import { useDropzone } from 'react-dropzone';
import TemplatePreviewModal from './TemplatePreviewModal';
import SwitchTemplateModal from './SwitchTemplateModal';
import ContactSalesModal from './ContactSalesModal';
import WizardSidebar from './WizardSidebar';

const REGULATED_SLUGS = new Set(['financial_services']);
import {
  applyCurrentOrgTemplate,
  autoSuggestColumnDescription,
  commitCurrentOrgImport,
  createCurrentOrgCheckoutSession,
  createCurrentOrgPortalSession,
  deleteOrgDocument,
  getCurrentOrgDefinitions,
  getOrgDocuments,
  inviteCurrentOrgMember,
  listCurrentOrgMembers,
  listTemplates,
  previewCurrentOrgImport,
  selectCurrentOrgPlan,
  updateCurrentOrgDefinitions,
  updateCurrentOrgProfile,
  uploadOrgDocument,
} from '../api';
import type {
  BillingCheckoutSessionResponse,
  DataImportCommitResponse,
  BillingPortalSessionResponse,
  BillingPriceSelectionResponse,
  DataImportPreviewResponse,
  OrgDefinitionsResponse,
  OrgDocumentRecord,
  OrgMemberRecord,
  OrgSummaryResponse,
  OrgUsageResponse,
  TemplateCatalogEntry,
} from '../types';

interface WorkspaceSetupPanelProps {
  org: OrgSummaryResponse;
  usage: OrgUsageResponse;
  onWorkspaceRefresh: () => Promise<void> | void;
  onSendStarterQuestion: (question: string) => void;
}

const WIZARD_STEPS = [
  { name: 'Tài khoản', sub: 'Đã đăng nhập' },
  { name: 'Tổ chức', sub: 'Thông tin công ty' },
  { name: 'Gói dịch vụ', sub: 'Chọn plan phù hợp' },
  { name: 'Template ngành', sub: 'KPI + tài liệu mẫu' },
  { name: 'Upload dữ liệu', sub: 'Excel hoặc sample corpus' },
  { name: 'Tùy chỉnh KPI', sub: 'Override definitions' },
  { name: 'Tài liệu (RAG)', sub: 'Upload tài liệu tra cứu' },
  { name: 'Câu hỏi đầu tiên', sub: 'Thử ORCA ngay' },
];

const COMPANY_SIZE_OPTIONS = ['1-50', '50-200', '200-1,000', '1,000+'];
const PLAN_OPTIONS = [
  { slug: 'starter', label: 'Starter', accent: 'border-cyan-200 bg-cyan-50' },
  { slug: 'growth', label: 'Growth', accent: 'border-emerald-200 bg-emerald-50' },
  { slug: 'business', label: 'Business', accent: 'border-amber-200 bg-amber-50' },
] as const;

function columnKey(tableName: string, columnName: string): string {
  return `${tableName}.${columnName}`;
}

export function WorkspaceSetupPanel({
  org,
  usage,
  onWorkspaceRefresh,
  onSendStarterQuestion,
}: WorkspaceSetupPanelProps) {
  const [currentStep, setCurrentStep] = useState(0);
  const [templates, setTemplates] = useState<TemplateCatalogEntry[]>([]);
  const [members, setMembers] = useState<OrgMemberRecord[]>([]);
  const [definitions, setDefinitions] = useState<OrgDefinitionsResponse | null>(null);
  const [loadingTemplates, setLoadingTemplates] = useState(false);
  const [_loadingMembers, setLoadingMembers] = useState(false);
  const [definitionsLoading, setDefinitionsLoading] = useState(false);
  const [actionMessage, setActionMessage] = useState('');
  const [actionError, setActionError] = useState('');
  const [profileLoading, setProfileLoading] = useState(false);
  const [planLoading, setPlanLoading] = useState('');
  const [templateLoading, setTemplateLoading] = useState('');
  const [memberLoading, setMemberLoading] = useState(false);
  const [definitionSaving, setDefinitionSaving] = useState(false);
  const [autoSuggestLoading, setAutoSuggestLoading] = useState(false);
  const [bootstrapSampleCorpus, setBootstrapSampleCorpus] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState(org.industry || '');
  const [previewTemplate, setPreviewTemplate] = useState<TemplateCatalogEntry | null>(null);
  const [switchTarget, setSwitchTarget] = useState<TemplateCatalogEntry | null>(null);
  const [contactSalesTemplate, setContactSalesTemplate] = useState<TemplateCatalogEntry | null>(null);
  const [selectedMetricName, setSelectedMetricName] = useState('');
  const [selectedColumnEntry, setSelectedColumnEntry] = useState('');
  const [profile, setProfile] = useState({
    orgName: org.org_name || '',
    companySize: org.company_size || '',
    country: org.country || 'Vietnam',
    phone: org.phone || '',
  });
  const [metricEditor, setMetricEditor] = useState({
    label: '',
    description: '',
    formulaExpression: '',
    grain: '',
    owner: '',
    tags: '',
    aliases: '',
  });
  const [columnEditor, setColumnEditor] = useState({
    label: '',
    description: '',
  });
  const [memberDraft, setMemberDraft] = useState({
    email: '',
    role: 'viewer' as 'admin' | 'analyst' | 'viewer',
  });
  const [selectionPreview, setSelectionPreview] = useState<BillingPriceSelectionResponse | null>(null);
  const [checkoutPreview, setCheckoutPreview] = useState<BillingCheckoutSessionResponse | null>(null);
  const [portalPreview, setPortalPreview] = useState<BillingPortalSessionResponse | null>(null);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importLoading, setImportLoading] = useState(false);
  const [importProgress, setImportProgress] = useState(0);
  const [useSampleData, setUseSampleData] = useState(false);
  const [importPreview, setImportPreview] = useState<DataImportPreviewResponse | null>(null);
  const [importCommit, setImportCommit] = useState<DataImportCommitResponse | null>(null);
  const [showDiffModal, setShowDiffModal] = useState(false);
  const [ragDocuments, setRagDocuments] = useState<OrgDocumentRecord[]>([]);
  const [ragDocLoading, setRagDocLoading] = useState(false);
  const [ragDocFile, setRagDocFile] = useState<File | null>(null);

  useEffect(() => {
    setProfile({
      orgName: org.org_name || '',
      companySize: org.company_size || '',
      country: org.country || 'Vietnam',
      phone: org.phone || '',
    });
    setSelectedTemplate(org.industry || '');
  }, [org]);

  useEffect(() => {
    let active = true;
    setLoadingTemplates(true);
    listTemplates()
      .then((items) => {
        if (!active) return;
        setTemplates(items);
      })
      .catch((error) => {
        if (!active) return;
        setActionError(error instanceof Error ? error.message : 'Không thể tải catalog template.');
      })
      .finally(() => {
        if (!active) return;
        setLoadingTemplates(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    setLoadingMembers(true);
    listCurrentOrgMembers()
      .then((items) => {
        if (!active) return;
        setMembers(items);
      })
      .catch((error) => {
        if (!active) return;
        setActionError(error instanceof Error ? error.message : 'Không thể tải danh sách thành viên.');
      })
      .finally(() => {
        if (!active) return;
        setLoadingMembers(false);
      });
    return () => {
      active = false;
    };
  }, [org.org_id]);

  useEffect(() => {
    let active = true;
    setDefinitionsLoading(true);
    getCurrentOrgDefinitions()
      .then((payload) => {
        if (!active) return;
        setDefinitions(payload);
        setSelectedMetricName((current) => current || payload.metrics[0]?.name || '');
        setSelectedColumnEntry((current) => current || columnKey(payload.columns[0]?.table_name || '', payload.columns[0]?.column_name || ''));
      })
      .catch((error) => {
        if (!active) return;
        setActionError(error instanceof Error ? error.message : 'Không thể tải custom definitions.');
      })
      .finally(() => {
        if (!active) return;
        setDefinitionsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [org.org_id, org.industry]);

  const onDrop = useCallback((accepted: File[]) => {
    if (accepted[0]) { setImportFile(accepted[0]); setImportPreview(null); }
  }, []);
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: { 'text/csv': ['.csv'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'], 'application/vnd.ms-excel.sheet.macroEnabled.12': ['.xlsm'] },
    multiple: false,
    disabled: importLoading || useSampleData,
  });

  const atDocLimit = usage.usage.rag_docs_uploaded >= usage.limits.rag_doc_limit && usage.limits.rag_doc_limit > 0;

  const appliedTemplateSlug = String(org.industry || '').trim();
  const selectedTemplateEntry = templates.find((item) => item.slug === selectedTemplate) || null;
  const currentTemplate = templates.find((item) => item.slug === appliedTemplateSlug) || selectedTemplateEntry;
  const selectedMetric = useMemo(
    () => definitions?.metrics.find((item) => item.name === selectedMetricName) || definitions?.metrics[0] || null,
    [definitions, selectedMetricName],
  );
  const selectedColumn = useMemo(
    () => definitions?.columns.find((item) => columnKey(item.table_name, item.column_name) === selectedColumnEntry) || definitions?.columns[0] || null,
    [definitions, selectedColumnEntry],
  );

  useEffect(() => {
    if (!selectedMetric) return;
    setMetricEditor({
      label: selectedMetric.label || '',
      description: selectedMetric.description || '',
      formulaExpression: selectedMetric.formula_expression || '',
      grain: selectedMetric.grain || '',
      owner: selectedMetric.owner || '',
      tags: (selectedMetric.tags || []).join(', '),
      aliases: (selectedMetric.aliases || []).join(', '),
    });
  }, [selectedMetric?.name, definitions?.updated_at]);

  useEffect(() => {
    if (!selectedColumn) return;
    setColumnEditor({
      label: selectedColumn.label || '',
      description: selectedColumn.description || '',
    });
  }, [selectedColumn?.table_name, selectedColumn?.column_name, definitions?.updated_at]);

  const setupSteps = [
    Boolean(org.company_size || org.country || org.phone),
    Boolean(org.plan && org.plan !== 'trial'),
    Boolean(appliedTemplateSlug),
    Boolean(org.active_import_batch_id || importCommit?.batch_id || importPreview?.table_summaries?.length),
    Boolean((definitions?.metric_override_count || 0) + (definitions?.column_override_count || 0)),
    members.length > 1,
    Boolean(org.vn_tax_code),
    Boolean(org.onboarding_completed_at),
  ];
  const completedIndices = new Set<number>([
    0, // Tài khoản — always done (user is authenticated)
    ...(setupSteps[0] || setupSteps[6] ? [1] : []),  // Tổ chức
    ...(setupSteps[1] ? [2] : []),                    // Gói dịch vụ
    ...(setupSteps[2] ? [3] : []),                    // Template
    ...(setupSteps[3] ? [4] : []),                    // Upload
    ...(setupSteps[4] ? [5] : []),                    // KPI
    ...(ragDocuments.length > 0 ? [6] : []),          // Tài liệu RAG
    ...(setupSteps[7] ? [7] : []),                    // Câu hỏi đầu tiên
  ]);

  async function handleSaveProfile() {
    setProfileLoading(true);
    setActionError('');
    setActionMessage('');
    try {
      await updateCurrentOrgProfile({
        orgName: profile.orgName,
        companySize: profile.companySize,
        country: profile.country,
        phone: profile.phone,
      });
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage('Đã lưu thông tin workspace.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể lưu thông tin workspace.');
    } finally {
      setProfileLoading(false);
    }
  }

  async function handleSelectPlan(plan: 'starter' | 'growth' | 'business') {
    setPlanLoading(plan);
    setActionError('');
    setActionMessage('');
    try {
      const selection = await selectCurrentOrgPlan({ plan, currency: 'USD', cycle: 'monthly', startTrial: true });
      const checkout = await createCurrentOrgCheckoutSession({ plan, currency: 'USD', cycle: 'monthly', startTrial: true });
      setSelectionPreview(selection);
      setCheckoutPreview(checkout);
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage(`Đã chuyển workspace sang gói ${plan}.`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể cập nhật gói dịch vụ.');
    } finally {
      setPlanLoading('');
    }
  }

  async function handlePortalPreview() {
    setPlanLoading('portal');
    setActionError('');
    try {
      const portal = await createCurrentOrgPortalSession();
      setPortalPreview(portal);
      setActionMessage('Đã tạo preview cho customer portal.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể tạo portal preview.');
    } finally {
      setPlanLoading('');
    }
  }

  async function handleApplyTemplate(slug: string, mode: 'fresh' | 'keep' = 'keep') {
    // If switching away from an existing template, show confirmation modal first
    if (selectedTemplate && selectedTemplate !== slug && !switchTarget) {
      const target = templates.find((t) => t.slug === slug);
      if (target) { setSwitchTarget(target); return; }
    }
    setSwitchTarget(null);
    setTemplateLoading(slug);
    setActionError('');
    setActionMessage('');
    try {
      const response = await applyCurrentOrgTemplate(slug, bootstrapSampleCorpus, mode);
      setSelectedTemplate(response.template.slug);
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage(`Đã áp dụng template ${response.template.name}.`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể áp dụng template.');
    } finally {
      setTemplateLoading('');
    }
  }

  async function handleInviteMember() {
    if (!memberDraft.email.trim()) return;
    setMemberLoading(true);
    setActionError('');
    setActionMessage('');
    try {
      const member = await inviteCurrentOrgMember({
        email: memberDraft.email.trim(),
        role: memberDraft.role,
      });
      const refreshedMembers = await listCurrentOrgMembers();
      setMembers(refreshedMembers);
      setMemberDraft({ email: '', role: 'viewer' });
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage(`Đã gửi lời mời thành viên. Hết hạn: ${member.expires_at}`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể gửi lời mời thành viên.');
    } finally {
      setMemberLoading(false);
    }
  }

  function startProgressAnimation() {
    setImportProgress(0);
    const tick = setInterval(() => {
      setImportProgress((p) => (p < 85 ? p + Math.random() * 12 : p));
    }, 300);
    return () => { clearInterval(tick); setImportProgress(100); };
  }

  async function handlePreviewImport() {
    if (!importFile) return;
    setImportLoading(true);
    setActionError('');
    setActionMessage('');
    const stop = startProgressAnimation();
    try {
      const preview = await previewCurrentOrgImport(importFile);
      stop();
      setImportPreview(preview);
      setActionMessage('Đã tạo preview cho file upload.');
    } catch (error) {
      stop();
      const msg = error instanceof Error ? error.message : 'Không thể preview file.';
      setActionError(`Upload failed: ${msg}`);
    } finally {
      setImportLoading(false);
    }
  }

  async function handleCommitImport() {
    if (!importFile) return;
    if (atDocLimit) { setActionError(`Đã đạt giới hạn ${usage.limits.rag_doc_limit} tài liệu. Nâng gói để upload thêm.`); return; }
    setImportLoading(true);
    setActionError('');
    setActionMessage('');
    const stop = startProgressAnimation();
    try {
      const payload = await commitCurrentOrgImport(importFile);
      stop();
      setImportCommit(payload);
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage('Đã import dữ liệu vào workspace và kích hoạt mart riêng.');
    } catch (error) {
      stop();
      const msg = error instanceof Error ? error.message : 'Không thể import dữ liệu vào workspace.';
      setActionError(`Import failed: ${msg}`);
    } finally {
      setImportLoading(false);
    }
  }

  async function handleLoadSampleData() {
    if (!selectedTemplate) return;
    setImportLoading(true);
    setActionError('');
    setActionMessage('');
    const stop = startProgressAnimation();
    try {
      await applyCurrentOrgTemplate(selectedTemplate, true, 'keep');
      stop();
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage('Đã tải sample corpus cho template vào workspace.');
    } catch (error) {
      stop();
      setActionError(error instanceof Error ? error.message : 'Không thể tải sample corpus.');
    } finally {
      setImportLoading(false);
    }
  }

  async function handleSaveDefinitions() {
    if (!selectedMetric || !selectedColumn) return;
    setDefinitionSaving(true);
    setActionError('');
    setActionMessage('');
    try {
      const payload = await updateCurrentOrgDefinitions({
        metrics: [
          {
            name: selectedMetric.name,
            label: metricEditor.label,
            description: metricEditor.description,
            formulaExpression: metricEditor.formulaExpression,
            grain: metricEditor.grain,
            owner: metricEditor.owner,
            tags: metricEditor.tags.split(',').map((item) => item.trim()).filter(Boolean),
            aliases: metricEditor.aliases.split(',').map((item) => item.trim()).filter(Boolean),
          },
        ],
        columns: [
          {
            tableName: selectedColumn.table_name,
            columnName: selectedColumn.column_name,
            label: columnEditor.label,
            description: columnEditor.description,
          },
        ],
      });
      setDefinitions(payload);
      setActionMessage('Đã lưu custom definitions cho workspace.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể lưu custom definitions.');
    } finally {
      setDefinitionSaving(false);
    }
  }

  async function handleClearDefinitions() {
    if (!selectedMetric || !selectedColumn) return;
    setDefinitionSaving(true);
    setActionError('');
    setActionMessage('');
    try {
      const payload = await updateCurrentOrgDefinitions({
        metrics: [{ name: selectedMetric.name, clearOverride: true }],
        columns: [{ tableName: selectedColumn.table_name, columnName: selectedColumn.column_name, clearOverride: true }],
      });
      setDefinitions(payload);
      setActionMessage('Đã xóa override đang chọn.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể xóa override.');
    } finally {
      setDefinitionSaving(false);
    }
  }

  async function handleRevertAll() {
    if (!definitions) return;
    const overriddenMetrics = definitions.metrics.filter((m) => m.overridden);
    const overriddenColumns = definitions.columns.filter((c) => c.overridden);
    if (overriddenMetrics.length === 0 && overriddenColumns.length === 0) return;
    const confirmed = window.confirm(
      `Bạn có chắc muốn xóa tất cả ${overriddenMetrics.length + overriddenColumns.length} override và về lại template mặc định?`,
    );
    if (!confirmed) return;
    setDefinitionSaving(true);
    setActionError('');
    setActionMessage('');
    try {
      const payload = await updateCurrentOrgDefinitions({
        metrics: overriddenMetrics.map((m) => ({ name: m.name, clearOverride: true })),
        columns: overriddenColumns.map((c) => ({ tableName: c.table_name, columnName: c.column_name, clearOverride: true })),
      });
      setDefinitions(payload);
      setShowDiffModal(false);
      setActionMessage('Đã xóa tất cả override, về lại template mặc định.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể revert override.');
    } finally {
      setDefinitionSaving(false);
    }
  }

  async function handleAutoSuggest() {
    if (!selectedColumn) return;
    setAutoSuggestLoading(true);
    setActionError('');
    try {
      const result = await autoSuggestColumnDescription({
        tableName: selectedColumn.table_name,
        columnName: selectedColumn.column_name,
        sampleValues: [],
      });
      if (result.rateLimited) {
        setActionError('Auto-suggest rate limit reached (50/day). Try again tomorrow.');
      } else if (result.suggestedDescription) {
        setColumnEditor((prev) => ({ ...prev, description: result.suggestedDescription }));
        setActionMessage('Gợi ý đã được điền vào ô mô tả. Chỉnh sửa trước khi lưu nếu cần.');
      } else {
        setActionError('Không thể tạo gợi ý lúc này. Kiểm tra OPENAI_API_KEY.');
      }
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Auto-suggest thất bại.');
    } finally {
      setAutoSuggestLoading(false);
    }
  }

  async function handleMarkCompleted() {
    setProfileLoading(true);
    setActionError('');
    try {
      await updateCurrentOrgProfile({ onboardingCompleted: true });
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage('Đã đánh dấu hoàn tất onboarding.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể cập nhật trạng thái onboarding.');
    } finally {
      setProfileLoading(false);
    }
  }

  async function handleLoadRagDocuments() {
    setRagDocLoading(true);
    try {
      const docs = await getOrgDocuments();
      setRagDocuments(docs);
    } catch {
      // non-critical; RAG may not be configured on this env
    } finally {
      setRagDocLoading(false);
    }
  }

  async function handleUploadRagDocument() {
    if (!ragDocFile) return;
    setRagDocLoading(true);
    setActionError('');
    setActionMessage('');
    try {
      await uploadOrgDocument(ragDocFile);
      setRagDocFile(null);
      const docs = await getOrgDocuments();
      setRagDocuments(docs);
      setActionMessage('Đã upload tài liệu vào corpus RAG của workspace.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể upload tài liệu.');
    } finally {
      setRagDocLoading(false);
    }
  }

  async function handleDeleteRagDocument(docId: string) {
    setRagDocLoading(true);
    setActionError('');
    try {
      await deleteOrgDocument(docId);
      setRagDocuments((prev) => prev.filter((d) => d.doc_id !== docId));
      setActionMessage('Đã xoá tài liệu.');
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể xoá tài liệu.');
    } finally {
      setRagDocLoading(false);
    }
  }

  return (
    <>
    <section className="rounded-lg border border-line bg-paper p-5 shadow-panel">
      <div className="flex items-center justify-between border-b border-slate-200 pb-4">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-cyan-700">Workspace Setup · Bước {currentStep + 1}/{WIZARD_STEPS.length}</p>
          <h3 className="mt-0.5 text-lg font-bold text-slate-900">{WIZARD_STEPS[currentStep].name}</h3>
          <p className="mt-0.5 text-sm text-slate-500">{WIZARD_STEPS[currentStep].sub}</p>
        </div>
        <div className="flex gap-1">
          {WIZARD_STEPS.map((_, i) => (
            <button
              key={i}
              type="button"
              onClick={() => setCurrentStep(i)}
              className={`h-2 rounded-full transition-all ${currentStep === i ? 'w-6 bg-rail' : completedIndices.has(i) ? 'w-2 bg-emerald' : 'w-2 bg-line'}`}
              aria-label={`Bước ${i + 1}`}
            />
          ))}
        </div>
      </div>

      {(actionMessage || actionError) && (
        <div className={`mt-4 rounded-2xl px-4 py-3 text-sm ${actionError ? 'border border-rose-200 bg-rose-50 text-rose-700' : 'border border-emerald-200 bg-emerald-50 text-emerald-800'}`}>
          {actionError || actionMessage}
        </div>
      )}

      <div className="mt-5 flex gap-8">
        <WizardSidebar steps={WIZARD_STEPS} activeIndex={currentStep} completedIndices={completedIndices} />
        <div className="flex-1 min-w-0 flex flex-col gap-4">
        {currentStep === 0 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 1 · Tài khoản</p>
              <h4 className="text-base font-bold text-slate-900">Tài khoản đã sẵn sàng</h4>
            </div>
            <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
              Active
            </span>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
              <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Workspace</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">{org.org_name || 'Workspace'}</p>
              <p className="mt-0.5 break-all text-xs text-slate-500">{org.org_id}</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
              <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Billing status</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">{org.billing_status || 'trialing'}</p>
              <p className="mt-0.5 text-xs text-slate-500">Đi tiếp để hoàn thiện tổ chức, plan và template.</p>
            </div>
          </div>
        </article>
        )}

        {currentStep === 1 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 2 · Tổ chức</p>
              <h4 className="text-base font-bold text-slate-900">Thông tin công ty</h4>
            </div>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-700">
              {org.onboarding_completed_at ? 'Saved' : 'Draft'}
            </span>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <label className="text-sm text-slate-700">
              Company name
              <input
                value={profile.orgName}
                onChange={(event) => setProfile((prev) => ({ ...prev, orgName: event.target.value }))}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
              />
            </label>
            <label className="text-sm text-slate-700">
              Company size
              <select
                value={profile.companySize}
                onChange={(event) => setProfile((prev) => ({ ...prev, companySize: event.target.value }))}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
              >
                <option value="">Select...</option>
                {COMPANY_SIZE_OPTIONS.map((option) => (
                  <option key={option} value={option}>{option}</option>
                ))}
              </select>
            </label>
            <label className="text-sm text-slate-700">
              Country
              <input
                value={profile.country}
                onChange={(event) => setProfile((prev) => ({ ...prev, country: event.target.value }))}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
              />
            </label>
            <label className="text-sm text-slate-700">
              Phone
              <input
                value={profile.phone}
                onChange={(event) => setProfile((prev) => ({ ...prev, phone: event.target.value }))}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
              />
            </label>
          </div>
          <button
            type="button"
            onClick={handleSaveProfile}
            disabled={profileLoading}
            className="mt-4 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {profileLoading ? 'Đang lưu...' : 'Lưu thông tin workspace'}
          </button>
        </article>
        )}

        {currentStep === 2 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 3 · Gói dịch vụ</p>
              <h4 className="text-base font-bold text-slate-900">Chọn plan phù hợp</h4>
            </div>
            <span className="rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-semibold text-amber-800">
              {usage.plan}
            </span>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-3">
            {PLAN_OPTIONS.map((plan) => {
              const catalogLimit = plan.slug === 'starter' ? '500 queries' : plan.slug === 'growth' ? '2,000 queries' : '10,000 queries';
              const active = usage.plan === plan.slug;
              return (
                <div key={plan.slug} className={`rounded-2xl border px-4 py-4 ${plan.accent} ${active ? 'ring-2 ring-slate-900/10' : ''}`}>
                  <p className="text-sm font-bold text-slate-900">{plan.label}</p>
                  <p className="mt-1 text-xs text-slate-600">{catalogLimit}</p>
                  <button
                    type="button"
                    onClick={() => handleSelectPlan(plan.slug)}
                    disabled={planLoading !== '' && planLoading !== plan.slug}
                    className="mt-4 w-full rounded-xl bg-white px-3 py-2 text-sm font-semibold text-slate-900 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {planLoading === plan.slug ? 'Đang cập nhật...' : active ? 'Selected' : 'Start trial'}
                  </button>
                </div>
              );
            })}
          </div>
          {(selectionPreview || checkoutPreview || portalPreview) && (
            <div className="mt-4 space-y-3 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              {selectionPreview && (
                <p>
                  Gói hiện tại: <span className="font-semibold text-slate-900">{selectionPreview.org.plan}</span>
                  {' · '}
                  {selectionPreview.selected_price.currency} {selectionPreview.selected_price.amount}/{selectionPreview.selected_price.cycle}
                </p>
              )}
              {checkoutPreview && (
                <p>
                  Checkout scaffold: <span className="font-semibold text-slate-900">{checkoutPreview.mode}</span>
                  {' · '}
                  Missing: {checkoutPreview.missing_config.join(', ') || 'none'}
                </p>
              )}
              <button
                type="button"
                onClick={handlePortalPreview}
                disabled={planLoading === 'portal'}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {planLoading === 'portal' ? 'Đang tạo preview...' : 'Preview customer portal'}
              </button>
              {portalPreview && (
                <p className="text-xs text-slate-600">
                  Portal scaffold: {portalPreview.mode} · Missing: {portalPreview.missing_config.join(', ') || 'none'}
                </p>
              )}
            </div>
          )}
        </article>
        )}

        {currentStep === 3 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 4 · Template ngành</p>
              <h4 className="text-base font-bold text-slate-900">Industry template</h4>
            </div>
            <label className="inline-flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={bootstrapSampleCorpus}
                onChange={(event) => setBootstrapSampleCorpus(event.target.checked)}
                className="h-4 w-4 rounded border-slate-300"
              />
              Bootstrap sample corpus when RAG is ready
            </label>
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            {loadingTemplates ? (
              <p className="text-sm text-slate-500">Đang tải template catalog...</p>
            ) : templates.map((template) => {
              const active = selectedTemplate === template.slug;
              const regulated = REGULATED_SLUGS.has(template.slug);
              return (
                <div key={template.slug} className={`rounded-2xl border p-4 ${active ? 'border-cyan-300 bg-cyan-50/70' : 'border-slate-200 bg-slate-50/70'}`}>
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-base font-bold text-slate-900">{template.name}</p>
                    {regulated && (
                      <span className="flex-shrink-0 rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-700">
                        ⚠ Regulated
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-sm text-slate-600">{template.metric_count} KPIs · {template.sample_doc_count} sample docs</p>
                  <div className="mt-3 space-y-1 text-xs text-slate-600">
                    {template.starter_questions.slice(0, 2).map((question) => (
                      <p key={question}>• {question}</p>
                    ))}
                  </div>
                  <div className="mt-4 flex gap-2">
                    <button
                      type="button"
                      onClick={() => setPreviewTemplate(template)}
                      className="rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50"
                    >
                      Preview
                    </button>
                    <button
                      type="button"
                      onClick={() => regulated ? setContactSalesTemplate(template) : handleApplyTemplate(template.slug)}
                      disabled={!regulated && templateLoading !== '' && templateLoading !== template.slug}
                      className="rounded-xl bg-slate-900 px-3 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      {regulated ? 'Contact sales' : templateLoading === template.slug ? 'Đang áp dụng...' : active ? 'Current template' : 'Use this template'}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
          {currentTemplate && (
            <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm font-semibold text-slate-900">Starter questions for {currentTemplate.name}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                {currentTemplate.starter_questions.slice(0, 5).map((question) => (
                  <button
                    key={question}
                    type="button"
                    onClick={() => onSendStarterQuestion(question)}
                    className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-cyan-300 hover:bg-cyan-50"
                  >
                    {question}
                  </button>
                ))}
              </div>
            </div>
          )}
        </article>
        )}

        {currentStep === 4 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 5 · Upload dữ liệu</p>
              <h4 className="text-base font-bold text-slate-900">Upload dữ liệu</h4>
            </div>
            <div className="flex items-center gap-2">
              <span className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${atDocLimit ? 'bg-rose-100 text-rose-700' : 'bg-slate-100 text-slate-700'}`}>
                {usage.usage.rag_docs_uploaded}/{usage.limits.rag_doc_limit} docs
              </span>
            </div>
          </div>

          {atDocLimit && (
            <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
              Đã đạt giới hạn {usage.limits.rag_doc_limit} tài liệu của gói hiện tại. Nâng lên Growth hoặc Business để upload thêm.
            </div>
          )}

          <div className="mt-4 flex items-center justify-between">
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
              <span className="relative inline-flex h-5 w-9 items-center">
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={useSampleData}
                  onChange={(e) => { setUseSampleData(e.target.checked); setImportFile(null); setImportPreview(null); }}
                  disabled={importLoading}
                />
                <span className={`absolute inset-0 rounded-full transition ${useSampleData ? 'bg-cyan-500' : 'bg-slate-200'}`} />
                <span className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${useSampleData ? 'translate-x-4' : ''}`} />
              </span>
              Use template sample corpus
            </label>
            {selectedTemplate && !useSampleData && (
              <a
                href={`${String(import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')}/api/templates/${selectedTemplate}/excel`}
                download={`orca_template_${selectedTemplate}.xlsx`}
                className="text-xs text-cyan-700 underline underline-offset-2 hover:text-cyan-900"
              >
                Download template ↓
              </a>
            )}
          </div>

          {useSampleData ? (
            <div className="mt-4 rounded-2xl border border-cyan-200 bg-cyan-50 p-4">
              <p className="text-sm font-semibold text-cyan-900">Template sample corpus</p>
              <p className="mt-1 text-xs text-cyan-700">
                Tải {currentTemplate?.sample_doc_count ?? 0} tài liệu mẫu từ template <strong>{currentTemplate?.name || selectedTemplate}</strong> vào workspace — không cần upload file.
              </p>
              <button
                type="button"
                onClick={handleLoadSampleData}
                disabled={importLoading || !selectedTemplate}
                className="mt-3 rounded-xl bg-cyan-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {importLoading ? 'Đang tải...' : 'Load sample corpus'}
              </button>
            </div>
          ) : (
            <>
              <div
                {...getRootProps()}
                className={`mt-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-4 py-8 text-center transition ${
                  isDragActive
                    ? 'border-cyan-400 bg-cyan-50'
                    : importFile
                    ? 'border-emerald-300 bg-emerald-50'
                    : atDocLimit
                    ? 'cursor-not-allowed border-slate-200 bg-slate-50 opacity-60'
                    : 'border-slate-300 bg-slate-50 hover:border-cyan-300 hover:bg-cyan-50/40'
                }`}
              >
                <input {...getInputProps()} />
                {importFile ? (
                  <>
                    <span className="text-2xl">📄</span>
                    <p className="text-sm font-semibold text-slate-800">{importFile.name}</p>
                    <p className="text-xs text-slate-500">{(importFile.size / 1024).toFixed(1)} KB · click or drag to replace</p>
                  </>
                ) : isDragActive ? (
                  <>
                    <span className="text-2xl">📂</span>
                    <p className="text-sm font-semibold text-cyan-700">Drop file here</p>
                  </>
                ) : (
                  <>
                    <span className="text-2xl">⬆</span>
                    <p className="text-sm font-semibold text-slate-700">Drag & drop CSV or XLSX here</p>
                    <p className="text-xs text-slate-500">or click to browse · max {usage.limits.rag_doc_limit} docs on this plan</p>
                  </>
                )}
              </div>

              {importLoading && (
                <div className="mt-3">
                  <div className="mb-1 flex items-center justify-between text-xs text-slate-500">
                    <span>{importFile?.name}</span>
                    <span>{Math.round(importProgress)}%</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className="h-full rounded-full bg-cyan-500 transition-all duration-300"
                      style={{ width: `${importProgress}%` }}
                    />
                  </div>
                </div>
              )}

              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  onClick={handlePreviewImport}
                  disabled={!importFile || importLoading}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {importLoading ? 'Uploading...' : 'Preview'}
                </button>
                <button
                  type="button"
                  onClick={handleCommitImport}
                  disabled={!importFile || importLoading || atDocLimit}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Import to workspace
                </button>
                {importFile && !importLoading && (
                  <button
                    type="button"
                    onClick={() => { setImportFile(null); setImportPreview(null); }}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-500 transition hover:text-slate-700"
                  >
                    ✕
                  </button>
                )}
              </div>
            </>
          )}

          {importPreview && (
            <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              <p className="font-semibold text-slate-900">
                {importPreview.file_name} · {Math.max(1, Math.round(importPreview.file_size_bytes / 1024))} KB
              </p>
              <div className="mt-3 space-y-2">
                {importPreview.table_summaries.map((table) => (
                  <div key={table.table_name} className="rounded-xl border border-slate-200 bg-white px-3 py-2">
                    <p className="font-medium text-slate-900">{table.table_name}</p>
                    <p className="text-xs text-slate-500">{table.row_count} rows · {table.columns.join(', ')}</p>
                  </div>
                ))}
              </div>
              {importPreview.missing_tables.length > 0 && (
                <p className="mt-3 text-xs text-amber-700">
                  ⚠ Missing tables: {importPreview.missing_tables.join(', ')} — file may be incomplete for this template.
                </p>
              )}
            </div>
          )}
          {(importCommit || org.active_import_batch_id) && (
            <div className="mt-4 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              <p className="font-semibold">✓ Active imported mart</p>
              <p className="mt-1 text-xs">
                Batch: {importCommit?.batch_id || org.active_import_batch_id}
                {org.active_imported_at ? ` · ${org.active_imported_at.slice(0, 19).replace('T', ' ')}` : ''}
              </p>
              {importCommit && Object.keys(importCommit.imported_tables || {}).length > 0 && (
                <p className="mt-2 text-xs">
                  Imported: {Object.entries(importCommit.imported_tables).map(([name, count]) => `${name} (${count})`).join(', ')}
                </p>
              )}
            </div>
          )}
        </article>
        )}

        {currentStep === 5 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 6 · Tùy chỉnh KPI</p>
              <h4 className="text-base font-bold text-slate-900">Custom definitions</h4>
            </div>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-700">
              {(definitions?.metric_override_count || 0) + (definitions?.column_override_count || 0)} overrides
            </span>
          </div>
          {definitions && (definitions.metric_override_count + definitions.column_override_count) > 0 && (
            <div className="mt-3 flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 px-3 py-2">
              <p className="text-xs font-medium text-amber-800">
                Bạn đã tùy chỉnh {definitions.metric_override_count + definitions.column_override_count} KPI/column khác với template mặc định.
              </p>
              <button
                type="button"
                onClick={() => setShowDiffModal(true)}
                className="ml-3 shrink-0 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-800 transition hover:bg-amber-100"
              >
                View diff
              </button>
            </div>
          )}
          {definitionsLoading || !definitions ? (
            <p className="mt-4 text-sm text-slate-500">Đang tải semantic definitions...</p>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="grid gap-3">
                <label className="text-sm text-slate-700">
                  KPI to override
                  <select
                    value={selectedMetric?.name || ''}
                    onChange={(event) => setSelectedMetricName(event.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                  >
                    {definitions.metrics.map((metric) => (
                      <option key={metric.name} value={metric.name}>
                        {metric.label} {metric.overridden ? '(override)' : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-sm text-slate-700">
                  KPI label
                  <input
                    value={metricEditor.label}
                    onChange={(event) => setMetricEditor((prev) => ({ ...prev, label: event.target.value }))}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                  />
                </label>
                <label className="text-sm text-slate-700">
                  KPI description
                  <textarea
                    value={metricEditor.description}
                    onChange={(event) => setMetricEditor((prev) => ({ ...prev, description: event.target.value }))}
                    rows={4}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                  />
                </label>
                <label className="text-sm text-slate-700">
                  Formula expression
                  <textarea
                    value={metricEditor.formulaExpression}
                    onChange={(event) => setMetricEditor((prev) => ({ ...prev, formulaExpression: event.target.value }))}
                    rows={3}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-xs outline-none transition focus:border-cyan-400"
                  />
                </label>
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="text-sm text-slate-700">
                    Grain
                    <input
                      value={metricEditor.grain}
                      onChange={(event) => setMetricEditor((prev) => ({ ...prev, grain: event.target.value }))}
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                    />
                  </label>
                  <label className="text-sm text-slate-700">
                    Owner
                    <input
                      value={metricEditor.owner}
                      onChange={(event) => setMetricEditor((prev) => ({ ...prev, owner: event.target.value }))}
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                    />
                  </label>
                </div>
                <div className="grid gap-3 md:grid-cols-2">
                  <label className="text-sm text-slate-700">
                    Tags
                    <input
                      value={metricEditor.tags}
                      onChange={(event) => setMetricEditor((prev) => ({ ...prev, tags: event.target.value }))}
                      placeholder="revenue, core, finance"
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                    />
                  </label>
                  <label className="text-sm text-slate-700">
                    Aliases
                    <input
                      value={metricEditor.aliases}
                      onChange={(event) => setMetricEditor((prev) => ({ ...prev, aliases: event.target.value }))}
                      placeholder="doanh thu, revenue"
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                    />
                  </label>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-sm font-semibold text-slate-900">Column descriptions</p>
                <label className="mt-3 block text-sm text-slate-700">
                  Column to override
                  <select
                    value={selectedColumn ? columnKey(selectedColumn.table_name, selectedColumn.column_name) : ''}
                    onChange={(event) => setSelectedColumnEntry(event.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                  >
                    {definitions.columns.map((column) => (
                      <option key={columnKey(column.table_name, column.column_name)} value={columnKey(column.table_name, column.column_name)}>
                        {column.table_name}.{column.column_name} {column.overridden ? '(override)' : ''}
                      </option>
                    ))}
                  </select>
                </label>
                {selectedColumn && (
                  <div className="mt-3 grid gap-3">
                    <label className="text-sm text-slate-700">
                      Column label
                      <input
                        value={columnEditor.label}
                        onChange={(event) => setColumnEditor((prev) => ({ ...prev, label: event.target.value }))}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                      />
                    </label>
                    <div>
                      <div className="flex items-center justify-between">
                        <span className="text-sm text-slate-700">Business description</span>
                        <button
                          type="button"
                          onClick={handleAutoSuggest}
                          disabled={autoSuggestLoading || !selectedColumn}
                          className="rounded-lg border border-cyan-200 bg-cyan-50 px-2.5 py-1 text-[11px] font-semibold text-cyan-700 transition hover:bg-cyan-100 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                          {autoSuggestLoading ? 'Đang tạo...' : '✦ Auto-suggest'}
                        </button>
                      </div>
                      <textarea
                        value={columnEditor.description}
                        onChange={(event) => setColumnEditor((prev) => ({ ...prev, description: event.target.value }))}
                        rows={3}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                      />
                    </div>
                    <p className="text-xs text-slate-500">
                      {selectedColumn.table_label} · {selectedColumn.dtype} · {selectedColumn.required ? 'required' : 'optional'}
                    </p>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap gap-3">
                <button
                  type="button"
                  onClick={handleSaveDefinitions}
                  disabled={definitionSaving || !selectedMetric || !selectedColumn}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {definitionSaving ? 'Đang lưu...' : 'Save custom definitions'}
                </button>
                <button
                  type="button"
                  onClick={handleClearDefinitions}
                  disabled={definitionSaving || !selectedMetric || !selectedColumn}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Reset selected overrides
                </button>
              </div>
            </div>
          )}
        </article>
        )}

        {currentStep === 6 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 7 · Tài liệu (RAG)</p>
              <h4 className="text-base font-bold text-slate-900">Upload tài liệu tra cứu</h4>
            </div>
            <span className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${atDocLimit ? 'bg-rose-100 text-rose-700' : 'bg-slate-100 text-slate-700'}`}>
              {usage.usage.rag_docs_uploaded}/{usage.limits.rag_doc_limit} tài liệu
            </span>
          </div>

          {org.plan === 'trial' && (
            <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800">
              Tính năng upload tài liệu RAG chỉ dành cho gói trả phí. Nâng gói để sử dụng.
            </div>
          )}

          {org.plan !== 'trial' && (
            <>
              {atDocLimit && (
                <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
                  Đã đạt giới hạn {usage.limits.rag_doc_limit} tài liệu của gói hiện tại. Nâng lên Growth hoặc Business để upload thêm.
                </div>
              )}

              <div className="mt-4 space-y-3">
                <div className="flex items-center gap-3">
                  <label className="flex-1 cursor-pointer rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600 transition hover:border-cyan-300">
                    <input
                      type="file"
                      accept=".txt,.md,.pdf,.docx"
                      className="sr-only"
                      disabled={ragDocLoading || atDocLimit}
                      onChange={(e) => setRagDocFile(e.target.files?.[0] ?? null)}
                    />
                    {ragDocFile ? ragDocFile.name : 'Chọn file .txt / .md / .pdf / .docx'}
                  </label>
                  <button
                    type="button"
                    onClick={handleUploadRagDocument}
                    disabled={!ragDocFile || ragDocLoading || atDocLimit}
                    className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {ragDocLoading ? 'Đang xử lý...' : 'Upload'}
                  </button>
                  <button
                    type="button"
                    onClick={handleLoadRagDocuments}
                    disabled={ragDocLoading}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-60"
                  >
                    Làm mới
                  </button>
                </div>

                {ragDocuments.length > 0 && (
                  <div className="space-y-2">
                    {ragDocuments.map((doc) => (
                      <div key={doc.doc_id} className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3 py-2">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-medium text-slate-900">{doc.title}</p>
                          <p className="text-xs text-slate-500">
                            {doc.doc_type}
                            {doc.size ? ` · ${(doc.size / 1024).toFixed(0)} KB` : ''}
                            {doc.created_at ? ` · ${doc.created_at.slice(0, 10)}` : ''}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleDeleteRagDocument(doc.doc_id)}
                          disabled={ragDocLoading}
                          className="ml-3 shrink-0 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-60"
                        >
                          Xoá
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                {ragDocuments.length === 0 && !ragDocLoading && (
                  <p className="text-sm text-slate-500">
                    Chưa có tài liệu. Upload để ORCA trả lời theo văn bản riêng của workspace.
                  </p>
                )}
              </div>
            </>
          )}
        </article>
        )}

        {currentStep === 7 && (
        <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Bước 8 · Câu hỏi đầu tiên</p>
              <h4 className="text-base font-bold text-slate-900">Câu hỏi đầu tiên</h4>
            </div>
            {org.onboarding_completed_at && (
              <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">Hoàn tất</span>
            )}
          </div>
          <p className="mt-3 text-sm leading-relaxed text-slate-600">
            Thử một câu hỏi mẫu để kiểm tra dữ liệu, rồi mời thêm thành viên nếu cần.
          </p>
          {currentTemplate && currentTemplate.starter_questions && currentTemplate.starter_questions.length > 0 && (
            <div className="mt-4">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Câu hỏi gợi ý</p>
              <div className="flex flex-wrap gap-2">
                {currentTemplate.starter_questions.slice(0, 4).map((q: string, qi: number) => (
                  <button
                    key={qi}
                    type="button"
                    onClick={() => onSendStarterQuestion(q)}
                    className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700 transition hover:border-cyan-300 hover:bg-cyan-50 hover:text-cyan-800"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}
          <div className="mt-4 flex flex-col gap-3 md:flex-row">
            <input
              value={memberDraft.email}
              onChange={(event) => setMemberDraft((prev) => ({ ...prev, email: event.target.value }))}
              placeholder="teammate@company.com"
              className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
            />
            <button
              type="button"
              onClick={handleInviteMember}
              disabled={memberLoading}
              className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {memberLoading ? 'Đang mời...' : 'Mời thành viên'}
            </button>
          </div>
          <button
            type="button"
            onClick={handleMarkCompleted}
            disabled={profileLoading}
            className="mt-4 w-full rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {profileLoading ? 'Đang cập nhật...' : 'Hoàn tất onboarding ✓'}
          </button>
        </article>
        )}

        {/* Back / Next navigation */}
        <div className="mt-4 flex justify-between border-t border-slate-100 pt-4">
          <button
            type="button"
            onClick={() => setCurrentStep((s) => Math.max(0, s - 1))}
            disabled={currentStep === 0}
            className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-40"
          >
            ← Quay lại
          </button>
          {currentStep < WIZARD_STEPS.length - 1 && (
            <button
              type="button"
              onClick={() => setCurrentStep((s) => Math.min(WIZARD_STEPS.length - 1, s + 1))}
              className="rounded-xl bg-rail px-4 py-2 text-sm font-semibold text-orca-amber transition hover:bg-rail/90"
            >
              Tiếp theo →
            </button>
          )}
        </div>
      </div>
    </div>

      {showDiffModal && definitions && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          onClick={() => setShowDiffModal(false)}
        >
          <div
            className="relative max-h-[80vh] w-full max-w-3xl overflow-auto rounded-2xl bg-white p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900">
                Template vs override — {definitions.metric_override_count + definitions.column_override_count} thay đổi
              </h3>
              <button
                type="button"
                onClick={() => setShowDiffModal(false)}
                className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100"
                aria-label="Close"
              >
                ✕
              </button>
            </div>

            {definitions.metrics.filter((m) => m.overridden).length > 0 && (
              <div className="mb-4">
                <p className="mb-2 text-[11px] font-bold uppercase tracking-widest text-slate-500">KPI metrics</p>
                <div className="space-y-3">
                  {definitions.metrics.filter((m) => m.overridden).map((metric) => {
                    const tmpl = currentTemplate?.metrics.find((t) => t.name === metric.name);
                    return (
                      <div key={metric.name} className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 p-3">
                        <div className="rounded-lg bg-slate-50 p-3">
                          <p className="mb-1 text-[10px] font-bold uppercase tracking-widest text-slate-400">Template</p>
                          <p className="text-sm font-semibold text-slate-700">{tmpl?.label || metric.name}</p>
                          <p className="mt-1 text-xs text-slate-500">{tmpl?.description || '—'}</p>
                        </div>
                        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                          <p className="mb-1 text-[10px] font-bold uppercase tracking-widest text-amber-600">Override</p>
                          <p className="text-sm font-semibold text-slate-800">{metric.label}</p>
                          <p className="mt-1 text-xs text-slate-600">{metric.description || '—'}</p>
                          {metric.formula_expression && (
                            <p className="mt-1 font-mono text-[10px] text-slate-500">{metric.formula_expression}</p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {definitions.columns.filter((c) => c.overridden).length > 0 && (
              <div className="mb-4">
                <p className="mb-2 text-[11px] font-bold uppercase tracking-widest text-slate-500">Column descriptions</p>
                <div className="space-y-3">
                  {definitions.columns.filter((c) => c.overridden).map((col) => (
                    <div key={`${col.table_name}.${col.column_name}`} className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 p-3">
                      <div className="rounded-lg bg-slate-50 p-3">
                        <p className="mb-1 text-[10px] font-bold uppercase tracking-widest text-slate-400">Template</p>
                        <p className="text-sm font-semibold text-slate-700">{col.table_name}.{col.column_name}</p>
                        <p className="mt-1 text-xs text-slate-500">—</p>
                      </div>
                      <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                        <p className="mb-1 text-[10px] font-bold uppercase tracking-widest text-amber-600">Override</p>
                        <p className="text-sm font-semibold text-slate-800">{col.label || col.column_name}</p>
                        <p className="mt-1 text-xs text-slate-600">{col.description || '—'}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex justify-end gap-3 border-t border-slate-100 pt-4">
              <button
                type="button"
                onClick={() => setShowDiffModal(false)}
                className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Đóng
              </button>
              <button
                type="button"
                onClick={handleRevertAll}
                disabled={definitionSaving}
                className="rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {definitionSaving ? 'Đang xóa...' : 'Revert all to template'}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
    {previewTemplate && (
      <TemplatePreviewModal
        template={previewTemplate}
        isApplied={selectedTemplate === previewTemplate.slug}
        applying={templateLoading === previewTemplate.slug}
        onSelect={handleApplyTemplate}
        onClose={() => setPreviewTemplate(null)}
      />
    )}
    {switchTarget && (
      <SwitchTemplateModal
        currentTemplate={currentTemplate}
        nextTemplate={switchTarget}
        orgSlug={org.org_id}
        applying={templateLoading === switchTarget.slug}
        onConfirm={(mode) => handleApplyTemplate(switchTarget.slug, mode)}
        onClose={() => setSwitchTarget(null)}
      />
    )}
    {contactSalesTemplate && (
      <ContactSalesModal
        templateName={contactSalesTemplate.name}
        onClose={() => setContactSalesTemplate(null)}
      />
    )}
  </>
  );
}
