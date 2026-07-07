import { useEffect, useMemo, useRef, useState } from 'react';
import {
  applyCurrentOrgTemplate,
  buildAbsoluteApiUrl,
  commitCurrentOrgImport,
  deleteOrgDocument,
  getCurrentOrgDataCoverage,
  getCurrentOrg,
  getCurrentOrgSetupState,
  getOrgDocuments,
  listTemplates,
  previewCurrentOrgImport,
  runCurrentOrgImportAiMap,
  updateCurrentOrgProfile,
  updateCurrentOrgSetupState,
  uploadOrgDocument,
} from '../api';
import type {
  DataCoverageResponse,
  DataImportCommitResponse,
  DataImportIssue,
  DataImportMappingPlan,
  DataImportPreviewResponse,
  OrgFeatureSettingState,
  OrgDocumentRecord,
  OrgSummaryResponse,
  OrgUsageResponse,
  TemplateCatalogEntry,
} from '../types';
import { FileDropzone } from './FileDropzone';

// Accepted by extension (react-dropzone matches the listed extensions
// regardless of the browser-reported MIME).
const EXCEL_ACCEPT = {
  'text/csv': ['.csv'],
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
  'application/vnd.ms-excel.sheet.macroEnabled.12': ['.xlsm'],
};

interface SetupWizardProps {
  org: OrgSummaryResponse;
  usage?: OrgUsageResponse | null;
  aiExcelImportState?: OrgFeatureSettingState | null;
  onWorkspaceRefresh: () => Promise<void> | void;
  onAskQuestion?: (question: string) => void;
  onExit: () => void;
  initialStep?: number;
  /** When true, ignore org.onboarding_completed_at and force starting at
   *  initialStep (used for re-import flow in already-ready workspaces). */
  forceInitialStep?: boolean;
  /** Hide the built-in single-file RAG doc upload (e.g. inside Workspace Hub,
   *  which provides its own multi-file uploader) to avoid a duplicate widget. */
  hideDocUpload?: boolean;
}

const STEP_LABELS = [
  { id: 'template', title: 'Template', description: 'Chọn ngành và khóa mẫu dữ liệu cho workspace.' },
  { id: 'upload', title: 'Upload', description: 'Tải mẫu Excel, điền dữ liệu và kiểm tra lỗi trước khi import.' },
  { id: 'review', title: 'Review', description: 'Xác nhận thay thế toàn bộ dữ liệu hiện có trước khi commit.' },
  { id: 'done', title: 'Done', description: 'Workspace đã sẵn sàng để truy vấn trên dữ liệu riêng.' },
] as const;

const STEP_INDEX_BY_ID: Record<string, number> = {
  template: 0,
  upload: 1,
  review: 2,
  done: 3,
};
const ISSUE_PREVIEW_LIMIT = 2;
const ISSUE_GROUP_PREVIEW_LIMIT = 5;

const TEMPLATE_ORDER = [
  'heavy_industry',
  'commerce_logistics',
  'real_estate_services',
  'mechanical_manufacturing',
];

function previewCacheKey(orgId: string): string {
  return `orca_setup_preview:${orgId}`;
}

function safeReadPreview(orgId: string): DataImportPreviewResponse | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.localStorage.getItem(previewCacheKey(orgId));
    if (!raw) return null;
    return JSON.parse(raw) as DataImportPreviewResponse;
  } catch {
    return null;
  }
}

function safeWritePreview(orgId: string, preview: DataImportPreviewResponse | null): void {
  if (typeof window === 'undefined') return;
  try {
    if (!preview) {
      window.localStorage.removeItem(previewCacheKey(orgId));
      return;
    }
    window.localStorage.setItem(previewCacheKey(orgId), JSON.stringify(preview));
  } catch {
    // ignore storage failures
  }
}

function deriveInitialStep(org: OrgSummaryResponse, fallbackStep: number): number {
  if (org.onboarding_completed_at) {
    return STEP_INDEX_BY_ID.done;
  }
  const savedStep = String(org.setup_step || '').trim().toLowerCase();
  if (savedStep && savedStep in STEP_INDEX_BY_ID) {
    return STEP_INDEX_BY_ID[savedStep];
  }
  if (org.active_import_batch_id) {
    return STEP_INDEX_BY_ID.review;
  }
  if (org.industry) {
    return STEP_INDEX_BY_ID.upload;
  }
  return fallbackStep;
}

function groupIssuesBySheet(issues: DataImportIssue[]): Array<{ sheet: string; issues: DataImportIssue[] }> {
  const grouped = new Map<string, DataImportIssue[]>();
  issues.forEach((issue) => {
    const sheet = issue.sheet || 'Khác';
    grouped.set(sheet, [...(grouped.get(sheet) || []), issue]);
  });
  return Array.from(grouped.entries()).map(([sheet, groupedIssues]) => ({ sheet, issues: groupedIssues }));
}

function cloneMappingPlan(plan: DataImportMappingPlan | null): DataImportMappingPlan | null {
  if (!plan) return null;
  return JSON.parse(JSON.stringify(plan)) as DataImportMappingPlan;
}

function summarizeSelectedFiles(files: File[]): string {
  if (files.length === 0) return '';
  if (files.length === 1) return files[0].name;
  return `${files.length} file · ${files.map((file) => file.name).join(', ')}`;
}

function hasImportOptions(options: {
  description?: string;
  mappingPlanId?: string;
  mappingPlanJson?: DataImportMappingPlan | null;
}): boolean {
  return Boolean(
    options.description?.trim()
    || options.mappingPlanId?.trim()
    || options.mappingPlanJson,
  );
}

function waitMs(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

function confidenceBadge(score: number): { label: string; className: string } {
  if (score >= 0.85) {
    return { label: 'Cao', className: 'bg-emerald-100 text-emerald-800' };
  }
  if (score >= 0.6) {
    return { label: 'Cần review', className: 'bg-amber-100 text-amber-800' };
  }
  return { label: 'Chưa rõ', className: 'bg-rose-100 text-rose-800' };
}

function columnDecisionLabel(status: DataImportMappingPlan['files'][number]['sheets'][number]['column_mappings'][number]['decision_status']): { label: string; className: string } {
  if (status === 'confirmed') {
    return { label: 'Đã xác nhận', className: 'bg-emerald-100 text-emerald-800' };
  }
  if (status === 'needs_confirmation') {
    return { label: 'Cần xác nhận', className: 'bg-amber-100 text-amber-800' };
  }
  if (status === 'unresolved') {
    return { label: 'Chưa resolve', className: 'bg-rose-100 text-rose-800' };
  }
  return { label: 'Đề xuất', className: 'bg-slate-200 text-slate-700' };
}

export function SetupWizard({ org, usage = null, aiExcelImportState = null, onWorkspaceRefresh, onAskQuestion, onExit, initialStep = 0, forceInitialStep = false, hideDocUpload = false }: SetupWizardProps) {
  const [currentStep, setCurrentStep] = useState(forceInitialStep ? initialStep : deriveInitialStep(org, initialStep));
  const [templates, setTemplates] = useState<TemplateCatalogEntry[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState(String(org.setup_template || org.industry || '').trim());
  const [importFiles, setImportFiles] = useState<File[]>([]);
  const importResultRef = useRef<HTMLDivElement | null>(null);
  const importFilesRef = useRef<File[]>([]);
  const setImportFilesAndRef = (files: File[]) => {
    setImportFiles(files);
    importFilesRef.current = files;
  };
  const [importPreview, setImportPreview] = useState<DataImportPreviewResponse | null>(safeReadPreview(org.org_id));
  const [editedMappingPlan, setEditedMappingPlan] = useState<DataImportMappingPlan | null>(
    cloneMappingPlan(safeReadPreview(org.org_id)?.mapping_plan || null),
  );
  const [importDescription, setImportDescription] = useState('');
  const [importCommitBatchId, setImportCommitBatchId] = useState(String(org.active_import_batch_id || '').trim());
  const [replaceConfirmed, setReplaceConfirmed] = useState(false);
  const [stepLoading, setStepLoading] = useState('');
  const [actionError, setActionError] = useState('');
  const [actionMessage, setActionMessage] = useState('');
  const [lastCommitResult, setLastCommitResult] = useState<DataImportCommitResponse | null>(null);
  const [coverage, setCoverage] = useState<DataCoverageResponse | null>(null);
  const [orgName, setOrgName] = useState(String(org.org_name || '').trim());
  const [orgDocs, setOrgDocs] = useState<OrgDocumentRecord[]>([]);
  const [docFile, setDocFile] = useState<File | null>(null);
  const [docLoading, setDocLoading] = useState(false);
  const [docError, setDocError] = useState('');
  // Track active sheet tab per file (keyed by file_sha256)
  const [activeSheetTab, setActiveSheetTab] = useState<Record<string, string>>({});
  const [expandedIssueGroups, setExpandedIssueGroups] = useState<Record<string, boolean>>({});
  const [showAllIssueGroups, setShowAllIssueGroups] = useState(false);

  const onboardingDone = Boolean(org.onboarding_completed_at);
  // First import = empty workspace with nothing to replace yet. Used to soften
  // the destructive "replace all" framing on first run (it only matters on re-import).
  const isFirstImport = !onboardingDone && !org.active_imported_at && !org.active_import_batch_id;

  useEffect(() => {
    setSelectedTemplate(String(org.setup_template || org.industry || '').trim());
    setImportCommitBatchId(String(org.active_import_batch_id || '').trim());
    setOrgName(String(org.org_name || '').trim());
    if (!forceInitialStep) {
      setCurrentStep(deriveInitialStep(org, initialStep));
    }
  }, [initialStep, forceInitialStep, org.active_import_batch_id, org.industry, org.onboarding_completed_at, org.org_name, org.setup_step, org.setup_template]);

  useEffect(() => {
    let active = true;
    setTemplatesLoading(true);
    listTemplates()
      .then((items) => {
        if (!active) return;
        setTemplates(items);
      })
      .catch((error) => {
        if (!active) return;
        setActionError(error instanceof Error ? error.message : 'Không thể tải danh sách template.');
      })
      .finally(() => {
        if (!active) return;
        setTemplatesLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (forceInitialStep) return; // skip state sync when forcing a step
    let active = true;
    getCurrentOrgSetupState()
      .then((state) => {
        if (!active) return;
        if (state.setup_template) {
          setSelectedTemplate(String(state.setup_template).trim());
        }
        if (state.onboarding_completed_at) {
          setCurrentStep(STEP_INDEX_BY_ID.done);
          return;
        }
        const savedStep = STEP_INDEX_BY_ID[String(state.setup_step || '').trim().toLowerCase()];
        if (Number.isFinite(savedStep)) {
          setCurrentStep(savedStep);
        }
      })
      .catch(() => {
        // keep org-derived fallback
      });
    return () => {
      active = false;
    };
  }, [org.org_id, forceInitialStep]);

  useEffect(() => {
    safeWritePreview(org.org_id, importPreview);
  }, [org.org_id, importPreview]);

  function updateEditedPlan(
    updater: (current: DataImportMappingPlan) => DataImportMappingPlan,
  ) {
    setEditedMappingPlan((current) => {
      if (!current) return current;
      const next = updater(cloneMappingPlan(current) || current);
      return next;
    });
    setReplaceConfirmed(false);
  }

  function handleTargetTableChange(fileSha: string, sourceSheet: string, targetTable: string) {
    updateEditedPlan((current) => {
      current.requires_mapping_confirmation = false;
      current.files = current.files.map((file) => {
        if (file.file_sha256 !== fileSha) return file;
        return {
          ...file,
          sheets: file.sheets.map((sheet) => {
            if (sheet.source_sheet !== sourceSheet) return sheet;
            return {
              ...sheet,
              target_table: targetTable || null,
            };
          }),
        };
      });
      return current;
    });
  }

  function handleTargetColumnChange(
    fileSha: string,
    sourceSheet: string,
    sourceColumn: string,
    targetColumn: string,
  ) {
    updateEditedPlan((current) => {
      current.requires_mapping_confirmation = false;
      current.files = current.files.map((file) => {
        if (file.file_sha256 !== fileSha) return file;
        return {
          ...file,
          sheets: file.sheets.map((sheet) => {
            if (sheet.source_sheet !== sourceSheet) return sheet;
            return {
              ...sheet,
              column_mappings: sheet.column_mappings.map((mapping) => (
                mapping.source_column !== sourceColumn
                  ? mapping
                  : {
                      ...mapping,
                      target_column: targetColumn || null,
                      decision_status: targetColumn ? 'confirmed' : 'unresolved',
                      confidence: Math.max(mapping.confidence || 0, 0.78),
                    }
              )),
            };
          }),
        };
      });
      return current;
    });
  }

  const orderedTemplates = useMemo(() => {
    const bySlug = new Map(templates.map((item) => [item.slug, item]));
    return TEMPLATE_ORDER.map((slug) => bySlug.get(slug)).filter(Boolean) as TemplateCatalogEntry[];
  }, [templates]);

  const groupedIssues = useMemo(
    () => groupIssuesBySheet(importPreview?.errors || []),
    [importPreview],
  );

  const blockCount = importPreview?.summary.block_count || 0;
  const warnCount = importPreview?.summary.warn_count || 0;
  const committableCount = importPreview?.summary.committable_tables_count ?? 0;
  // Partial-import policy: proceed to review when ≥1 table is committable. Block-level
  // issues skip individual tables, not the whole import. But when NOTHING is committable,
  // block — the file is too messy to import any table. ORCA has already applied its best
  // mapping (alias hints + AI mapping where available) by this point, so a zero here means
  // the data itself needs fixing, not ORCA's mapping. The commit button at step 3 is still
  // gated on user confirmation (replaceConfirmed).
  const canContinueToReview = Boolean(importPreview) && committableCount > 0;
  const aiMappingAvailable = Boolean(importPreview?.ai_mapping_available);
  const aiMappingLockedReason = importPreview?.ai_mapping_locked_reason || (
    aiExcelImportState?.allowed && !aiExcelImportState?.enabled
      ? 'Workspace admin đang tắt AI Excel Import.'
      : aiExcelImportState?.locked_reason || ''
  );
  const shouldHighlightAiMapping = Boolean(importPreview?.requires_ai_mapping);
  const selectedTemplateEntry = orderedTemplates.find((template) => template.slug === selectedTemplate) || null;
  const selectedImportLabel = summarizeSelectedFiles(importFiles);
  const hasHighDropRatio = Boolean(
    importPreview?.errors?.some((e) => e.code === 'high_drop_ratio')
  );
  const totalPredictedDropped = Object.values(importPreview?.predicted_dropped_rows || {}).reduce((s, n) => s + n, 0);
  const templateDownloadHref = selectedTemplate
    ? buildAbsoluteApiUrl(`/templates/${selectedTemplate}/excel`)
    : undefined;
  const ragDocLimit = Number(usage?.limits.rag_doc_limit || 0);
  const ragDocsUploaded = Number(usage?.usage.rag_docs_uploaded || 0);
  const ragDocsUsed = Math.max(ragDocsUploaded, orgDocs.length);
  const ragUnavailable = ragDocLimit <= 0;
  const ragAtLimit = !ragUnavailable && ragDocsUsed >= ragDocLimit;

  useEffect(() => {
    if (currentStep !== STEP_INDEX_BY_ID.done || ragUnavailable) return;
    let active = true;
    getOrgDocuments()
      .then((items) => { if (active) setOrgDocs(items); })
      .catch(() => {});
    return () => { active = false; };
  }, [currentStep, ragUnavailable]);

  async function handleUploadDoc() {
    if (!docFile) return;
    setDocLoading(true);
    setDocError('');
    try {
      await uploadOrgDocument(docFile);
      setDocFile(null);
      setOrgDocs(await getOrgDocuments());
      await Promise.resolve(onWorkspaceRefresh());
    } catch (error) {
      setDocError(error instanceof Error ? error.message : 'Không thể tải tài liệu.');
    } finally {
      setDocLoading(false);
    }
  }

  async function handleDeleteDoc(docId: string) {
    setDocLoading(true);
    setDocError('');
    try {
      await deleteOrgDocument(docId);
      setOrgDocs(await getOrgDocuments());
      await Promise.resolve(onWorkspaceRefresh());
    } catch (error) {
      setDocError(error instanceof Error ? error.message : 'Không thể xóa tài liệu.');
    } finally {
      setDocLoading(false);
    }
  }

  async function persistSetupStep(setupStep: string, onboardingCompleted = false) {
    await updateCurrentOrgSetupState({
      setupStep,
      setupTemplate: selectedTemplate || undefined,
      onboardingCompleted,
    });
  }

  async function handleTemplateContinue() {
    if (!orgName.trim()) {
      setActionError('Nhập tên workspace trước khi tiếp tục.');
      return;
    }
    if (!selectedTemplate) {
      setActionError('Chọn một template trước khi tiếp tục.');
      return;
    }
    setStepLoading('template');
    setActionError('');
    setActionMessage('');
    try {
      await updateCurrentOrgProfile({ orgName: orgName.trim() });
      await applyCurrentOrgTemplate(selectedTemplate, false, 'keep');
      await persistSetupStep('upload');
      await Promise.resolve(onWorkspaceRefresh());
      setImportPreview(null);
      setEditedMappingPlan(null);
      setImportFilesAndRef([]);
      setImportDescription('');
      setReplaceConfirmed(false);
      setActionMessage('Đã lưu tên workspace, áp dụng template và lưu trạng thái onboarding.');
      setCurrentStep(STEP_INDEX_BY_ID.upload);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể áp dụng template.');
    } finally {
      setStepLoading('');
    }
  }

  async function handlePreviewImport() {
    if (importFiles.length === 0) {
      setActionError('Chọn ít nhất 1 file trước khi kiểm tra.');
      return;
    }
    setStepLoading('preview');
    setActionError('');
    setActionMessage('');
    try {
      const previewArgs = importFiles.length === 1 ? importFiles[0] : importFiles;
      const draftPreviewOptions = {
        description: importDescription.trim() || undefined,
        mappingPlanId: importPreview?.mapping_plan_id || undefined,
        mappingPlanJson: editedMappingPlan,
      };
      const previewOptions = hasImportOptions(draftPreviewOptions) ? draftPreviewOptions : undefined;
      const preview = previewOptions
        ? await previewCurrentOrgImport(previewArgs, previewOptions)
        : await previewCurrentOrgImport(previewArgs);
      setImportPreview(preview);
      setEditedMappingPlan(cloneMappingPlan(preview.mapping_plan || null));
      setReplaceConfirmed(false);
      setActionMessage(
        preview.summary.block_count > 0
          ? `Đã kiểm tra file. Còn ${preview.summary.block_count} lỗi chặn cần sửa trước khi import.`
          : preview.summary.can_commit
            ? 'Mapping đã hợp lệ để sang bước review.'
            : 'Preview đã xong. Rà soát lại mapping bên dưới rồi sang bước review.',
      );
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể kiểm tra file upload.');
    } finally {
      setStepLoading('');
    }
  }

  async function handleRunAiMapping() {
    if (importFiles.length === 0) {
      setActionError('Chọn ít nhất 1 file trước khi dùng AI để mapping.');
      return;
    }
    setStepLoading('ai_map');
    setActionError('');
    setActionMessage('');
    try {
      const previewArgs = importFiles.length === 1 ? importFiles[0] : importFiles;
      // Only feed a prior plan back to the AI when it already came from the AI
      // agent (user is refining an AI result). A *deterministic* preview plan is
      // an automatic best-guess, NOT a user choice — passing it back makes the
      // backend treat its wrong guesses as "forced" so the AI can't override them
      // (e.g. "ngày bán" stuck on `channel`). Start the AI clean in that case.
      // Feed a prior plan back to the AI only when it represents a user choice (an AI result or a
      // user-edited plan), not a deterministic auto-guess. Use the typed mapping_source: the old
      // check matched 'premium-excel-agent' in prompt_version — a string the backend never emits, so
      // it was ALWAYS false and a user's AI refinements were silently dropped on re-run. (M0.2)
      const priorSource = String(editedMappingPlan?.mapping_source || '');
      const priorIsAiPlan = priorSource === 'ai' || priorSource === 'user_edited';
      const draftPreviewOptions = priorIsAiPlan
        ? {
            description: importDescription.trim() || undefined,
            mappingPlanId: importPreview?.mapping_plan_id || undefined,
            mappingPlanJson: editedMappingPlan,
          }
        : { description: importDescription.trim() || undefined };
      const previewOptions = hasImportOptions(draftPreviewOptions) ? draftPreviewOptions : undefined;
      const preview = previewOptions
        ? await runCurrentOrgImportAiMap(previewArgs, previewOptions)
        : await runCurrentOrgImportAiMap(previewArgs);
      setImportPreview(preview);
      setEditedMappingPlan(cloneMappingPlan(preview.mapping_plan || null));
      setReplaceConfirmed(false);
      // Build a concrete success line so the user sees the AI actually ran:
      // how many sheets were matched to a target table + best confidence.
      const mappedSheets = (preview.mapping_plan?.files || [])
        .flatMap((f) => f.sheets)
        .filter((s) => Boolean(s.target_table));
      const sheetCount = mappedSheets.length;
      const bestConf = mappedSheets.reduce((m, s) => Math.max(m, s.confidence || 0), 0);
      const confPct = Math.round(bestConf * 100);
      // Honest status (M0.2): never claim "AI đã map" when the AI actually fell back to the
      // deterministic mapper (failed/timed-out) — the user must know to double-check.
      let detail: string;
      if (preview.ai_mapping_status === 'fallback') {
        detail = 'AI chưa áp dụng được (lỗi hoặc quá thời gian) — đang hiển thị mapping tự động, vui lòng rà lại trước khi commit. ';
      } else if (preview.ai_mapping_status === 'not_needed') {
        detail = sheetCount > 0
          ? `Dữ liệu đã rõ — map tự động ${sheetCount} sheet (độ khớp cao nhất ${confPct}%). `
          : 'Dữ liệu đã rõ nhưng chưa khớp được sheet nào với template. ';
      } else {
        detail = sheetCount > 0
          ? `AI đã map ${sheetCount} sheet (độ khớp cao nhất ${confPct}%). `
          : 'AI đã chạy nhưng chưa khớp được sheet nào với template. ';
      }
      setActionMessage(
        preview.summary.can_commit
          ? `${detail}Đã sẵn sàng — bấm "Sang bước review".`
          : `${detail}Xem bảng mapping bên dưới; còn ${preview.summary.block_count} lỗi chặn cần xử lý trước khi commit.`,
      );
      // Scroll the freshly-rendered result into view (the success banner sits at
      // the top of the modal, easy to miss when the user is scrolled down).
      setTimeout(() => importResultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể chạy AI mapping cho bộ file này.');
    } finally {
      setStepLoading('');
    }
  }

  async function handleUploadContinue() {
    if (!canContinueToReview) {
      setActionError('Cần preview sạch lỗi chặn trước khi sang bước review.');
      return;
    }
    setStepLoading('upload');
    setActionError('');
    try {
      await persistSetupStep('review');
      setCurrentStep(STEP_INDEX_BY_ID.review);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể lưu trạng thái wizard.');
    } finally {
      setStepLoading('');
    }
  }


  async function handleConfirmImport() {
    if (!replaceConfirmed) {
      setActionError('Cần xác nhận replace toàn bộ dữ liệu trước khi import.');
      return;
    }
    const files = importFilesRef.current.length > 0 ? importFilesRef.current : importFiles;
    if (files.length === 0) {
      setActionError('');
      setActionMessage('Bộ file cần được chọn lại. Vui lòng quay lại bước upload.');
      setCurrentStep(STEP_INDEX_BY_ID.upload);
      setReplaceConfirmed(false);
      return;
    }
    setStepLoading('commit');
    setActionError('');
    setActionMessage('');
    const previousBatchId = String(org.active_import_batch_id || importCommitBatchId || '').trim();
    try {
      const commitArgs = files.length === 1 ? files[0] : files;
      const draftCommitOptions = {
        mappingPlanId: importPreview?.mapping_plan_id || undefined,
        mappingPlanJson: editedMappingPlan,
      };
      const commitOptions = hasImportOptions(draftCommitOptions) ? draftCommitOptions : undefined;
      const result = commitOptions
        ? await commitCurrentOrgImport(commitArgs, commitOptions)
        : await commitCurrentOrgImport(commitArgs);
      setImportCommitBatchId(result.batch_id);
      setLastCommitResult(result);
      setImportPreview(null);
      setEditedMappingPlan(null);
      setImportFilesAndRef([]);
      setReplaceConfirmed(false);
      safeWritePreview(org.org_id, null);
      await persistSetupStep('done', true);
      await Promise.resolve(onWorkspaceRefresh());
      const baseMsg = 'Import thành công. Workspace đã sẵn sàng để dùng dữ liệu riêng.';
      const droppedMsg = result.dropped_total > 0
        ? ` Đã bỏ ${result.dropped_total} dòng do thiếu mã tham chiếu.`
        : '';
      setActionMessage(baseMsg + droppedMsg);
      // Load capability map for done step
      try {
        const cov = await getCurrentOrgDataCoverage();
        setCoverage(cov);
      } catch {
        // non-critical
      }
      setCurrentStep(STEP_INDEX_BY_ID.done);
    } catch (error) {
      let acceptedBatchId = '';
      for (let attempt = 0; attempt < 3; attempt += 1) {
        if (attempt > 0) {
          await waitMs(1500);
        }
        try {
          const currentOrg = await getCurrentOrg();
          const nextBatchId = String(currentOrg.active_import_batch_id || '').trim();
          if (nextBatchId && nextBatchId !== previousBatchId) {
            acceptedBatchId = nextBatchId;
            break;
          }
        } catch {
          // best-effort status probe only
        }
      }

      if (acceptedBatchId) {
        setImportCommitBatchId(acceptedBatchId);
        setImportPreview(null);
        setEditedMappingPlan(null);
        setImportFilesAndRef([]);
        setReplaceConfirmed(false);
        safeWritePreview(org.org_id, null);
        await Promise.resolve(onWorkspaceRefresh());
        await persistSetupStep('done', true);
        setCurrentStep(STEP_INDEX_BY_ID.done);
        setActionMessage('Commit vẫn đang xử lý ở máy chủ. ORCA đã nhận batch mới nên chưa cần retry; workspace sẽ tự cập nhật khi hoàn tất.');
        return;
      }

      setActionError(error instanceof Error ? error.message : 'Không thể commit import.');
    } finally {
      setStepLoading('');
    }
  }

  function handleResetToUpload() {
    setCurrentStep(STEP_INDEX_BY_ID.upload);
    setReplaceConfirmed(false);
    setActionError('');
  }

  return (
    <section className="rounded-3xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-4 py-5 sm:px-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="min-w-0">
            <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-cyan-700">
              Setup Wizard · Bước {currentStep + 1}/4
            </p>
            <h2 className="mt-1 text-xl font-bold text-slate-900">{STEP_LABELS[currentStep].title}</h2>
            <p className="mt-1 max-w-3xl text-sm leading-relaxed text-slate-600">
              {STEP_LABELS[currentStep].description}
            </p>
          </div>
          <button
            type="button"
            onClick={onExit}
            className="inline-flex items-center justify-center rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
          >
            Quay lại dashboard
          </button>
        </div>
      </div>

      <div className="grid gap-2 border-b border-slate-200 px-4 py-4 sm:grid-cols-2 lg:grid-cols-4 sm:px-5">
        {STEP_LABELS.map((step, index) => {
          const completed = onboardingDone || index < currentStep;
          const active = !onboardingDone && index === currentStep;
          return (
            <div
              key={step.id}
              className={`rounded-2xl border px-3 py-3 ${
                active
                  ? 'border-cyan-300 bg-cyan-50'
                  : completed
                    ? 'border-emerald-300 bg-emerald-50'
                    : 'border-slate-200 bg-slate-50'
              }`}
            >
              <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">
                Step {index + 1}{completed ? ' ✓' : ''}
              </p>
              <p className="mt-1 text-sm font-semibold text-slate-900">{step.title}</p>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">{step.description}</p>
            </div>
          );
        })}
      </div>

      {(actionError || actionMessage) && (
        <div className={`mx-4 mt-4 rounded-2xl px-4 py-3 text-sm sm:mx-5 ${actionError ? 'border border-rose-200 bg-rose-50 text-rose-700' : 'border border-emerald-200 bg-emerald-50 text-emerald-800'}`}>
          {actionError || actionMessage}
        </div>
      )}

      <div className="px-4 py-5 sm:px-5">
        {currentStep === STEP_INDEX_BY_ID.template && (
          <div className="space-y-5">
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <label className="block text-sm font-medium text-slate-700">
                Tên workspace <span className="text-rose-500">*</span>
                <input
                  type="text"
                  value={orgName}
                  onChange={(event) => setOrgName(event.target.value)}
                  placeholder="Ví dụ: Công ty TNHH ABC"
                  className="mt-2 block w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm placeholder:text-slate-400 focus:border-cyan-300 focus:outline-none focus:ring-2 focus:ring-cyan-100"
                />
              </label>
              {!orgName.trim() && (
                <p className="mt-1 text-xs text-rose-600">Tên workspace là bắt buộc để tiếp tục.</p>
              )}
            </div>

            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              {templatesLoading ? (
                <p className="text-sm text-slate-500">Đang tải template catalog...</p>
              ) : orderedTemplates.map((template) => {
                const active = selectedTemplate === template.slug;
                return (
                  <button
                    key={template.slug}
                    type="button"
                    onClick={() => setSelectedTemplate(template.slug)}
                    className={`rounded-2xl border p-4 text-left transition ${
                      active ? 'border-cyan-300 bg-cyan-50' : 'border-slate-200 bg-slate-50 hover:border-cyan-200 hover:bg-white'
                    }`}
                  >
                    <p className="text-base font-bold text-slate-900">{template.name}</p>
                    <p className="mt-1 text-sm leading-relaxed text-slate-600">{template.description}</p>
                    <p className="mt-3 text-xs font-medium text-slate-500">
                      {template.metric_count} KPIs · {template.sample_doc_count} sample docs
                    </p>
                  </button>
                );
              })}
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={handleTemplateContinue}
                disabled={stepLoading === 'template' || !selectedTemplate || !orgName.trim()}
                className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {stepLoading === 'template' ? 'Đang áp dụng...' : 'Khóa template và tiếp tục'}
              </button>
            </div>
          </div>
        )}

        {currentStep === STEP_INDEX_BY_ID.upload && (
          <div className="space-y-5">
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr),minmax(0,0.9fr)]">
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-sm font-semibold text-slate-900">1. Tải mẫu Excel theo template đã chọn</p>
                <p className="mt-1 text-sm leading-relaxed text-slate-600">
                  Template mới có sheet hướng dẫn, comment trên header, dropdown enum và dòng ví dụ có sentinel.
                </p>
                <div className="mt-4 flex flex-wrap gap-2">
                  <a
                    href={templateDownloadHref}
                    download={selectedTemplate ? `orca_template_${selectedTemplate}.xlsx` : undefined}
                    className={`inline-flex items-center justify-center rounded-xl px-3 py-2 text-sm font-semibold transition ${
                      templateDownloadHref
                        ? 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-100'
                        : 'cursor-not-allowed border border-slate-100 bg-slate-100 text-slate-400'
                    }`}
                  >
                    Tải mẫu Excel
                  </a>
                  {selectedTemplateEntry && (
                    <span className="inline-flex items-center rounded-full border border-cyan-200 bg-cyan-50 px-3 py-1 text-xs font-semibold text-cyan-800">
                      {selectedTemplateEntry.name}
                    </span>
                  )}
                </div>
              </div>

              <div className="space-y-4">
                {isFirstImport ? (
                  <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm text-cyan-900">
                    <p className="font-semibold">Nạp dữ liệu lần đầu</p>
                    <p className="mt-2 leading-relaxed">
                      Tải mẫu đã điền lên để nạp dữ liệu đầu tiên cho workspace. Bạn có thể kiểm tra trước và import lại bất kỳ lúc nào.
                    </p>
                  </div>
                ) : (
                  <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                    <p className="font-semibold">Lưu ý import</p>
                    <p className="mt-2 leading-relaxed">
                      Tải lên sẽ <span className="font-bold">XÓA &amp; THAY TOÀN BỘ</span> dữ liệu hiện có của workspace.
                      Hãy chuẩn bị file đầy đủ trước khi commit.
                    </p>
                  </div>
                )}

                <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm text-cyan-900">
                  <p className="font-semibold">Tài liệu cho RAG</p>
                  <p className="mt-2 leading-relaxed">
                    Sau khi hoàn tất, vào mục "Tài liệu (RAG)" trong cài đặt workspace để tải lên tài liệu của bạn (PDF, .md, .txt, .docx) và hỏi theo văn bản.
                    {usage && !ragUnavailable && ` Hiện đang dùng ${ragDocsUsed}/${ragDocLimit} tài liệu của gói.`}
                  </p>
                  {ragUnavailable && (
                    <span className="mt-2 block text-xs text-cyan-800">Plan hiện tại chưa mở RAG docs.</span>
                  )}
                </div>
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="block text-sm font-medium text-slate-700">2. Chọn bộ file để kiểm tra schema import</p>
              <FileDropzone
                className="mt-2"
                accept={EXCEL_ACCEPT}
                multiple
                onFiles={(files) => {
                  setImportFilesAndRef(files);
                  setImportPreview(null);
                  setEditedMappingPlan(null);
                  setReplaceConfirmed(false);
                  setActionMessage('');
                }}
                label="Kéo thả hoặc bấm để chọn 1 hoặc nhiều file nguồn"
                hint="CSV, XLSX, XLSM · hỗ trợ file/sheet không theo mẫu chuẩn"
                inputAriaLabel="Chọn file Excel để kiểm tra"
              />
              <label className="mt-4 block text-sm font-medium text-slate-700">
                Mô tả nhanh về bộ dữ liệu (không bắt buộc)
                <textarea
                  value={importDescription}
                  onChange={(event) => setImportDescription(event.target.value)}
                  placeholder="Ví dụ: file 1 là danh mục máy, file 2 là chạy máy theo ngày, file 3 là downtime"
                  className="mt-2 min-h-[88px] w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm leading-relaxed placeholder:text-slate-400 focus:border-cyan-300 focus:outline-none focus:ring-2 focus:ring-cyan-100"
                />
              </label>
              {importFiles.length > 0 && (
                <p className="mt-2 text-sm text-slate-600">
                  Đã chọn: <span className="font-semibold text-slate-900">{selectedImportLabel}</span>
                </p>
              )}
              {!importFiles.length && onboardingDone && (
                <p className="mt-2 text-xs text-slate-500">
                  Workspace đã có dữ liệu{org.active_import_source_path ? ` (${org.active_import_source_path.split('/').pop()})` : ''}. Chọn file mới để thay thế.
                </p>
              )}
              <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <button
                  type="button"
                  onClick={handlePreviewImport}
                  disabled={importFiles.length === 0 || stepLoading === 'preview'}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {stepLoading === 'preview' ? 'Đang kiểm tra...' : 'Kiểm tra file'}
                </button>
                {importPreview && (
                  <p className="text-sm text-slate-600">
                    {importPreview.table_summaries.length} bảng đích · {blockCount} block · {warnCount} warn
                  </p>
                )}
              </div>
            </div>

            <div className={`rounded-2xl border p-4 text-sm ${
              aiExcelImportState?.allowed
                ? 'border-cyan-200 bg-cyan-50 text-cyan-950'
                : 'border-slate-200 bg-slate-50 text-slate-700'
            }`}>
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <p className="font-semibold">Premium AI Excel Import</p>
                  <p className="mt-2 leading-relaxed">
                    {aiExcelImportState?.allowed
                      ? 'Khi file/sheet không theo đúng mẫu ORCA, bạn có thể dùng AI để gợi ý mapping schema trước khi commit.'
                      : aiMappingLockedReason || 'Feature này hiện chỉ mở cho workspace đủ điều kiện.'}
                  </p>
                  {importPreview?.requires_ai_mapping && (
                    <p className="mt-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
                      ORCA phát hiện bộ file này đang cần AI hỗ trợ vì schema chưa khớp hoàn toàn với template chuẩn.
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={handleRunAiMapping}
                  disabled={importFiles.length === 0 || !aiMappingAvailable || stepLoading === 'ai_map'}
                  className={`rounded-xl px-4 py-2 text-sm font-semibold transition ${
                    aiMappingAvailable
                      ? 'bg-cyan-700 text-white hover:bg-cyan-800 disabled:cursor-not-allowed disabled:opacity-60'
                      : 'cursor-not-allowed border border-slate-200 bg-white text-slate-400'
                  }`}
                >
                  {stepLoading === 'ai_map' ? 'AI đang mapping...' : 'Dùng AI để mapping'}
                </button>
              </div>
              {aiMappingLockedReason && (
                <p className="mt-3 text-xs leading-relaxed text-slate-600">
                  {aiMappingLockedReason}
                </p>
              )}
              {aiExcelImportState?.allowed && (
                <p className="mt-2 text-[11px] font-medium text-cyan-800">
                  Tier yêu cầu: {aiExcelImportState.required_tiers.map((item) => item.charAt(0).toUpperCase() + item.slice(1)).join(' / ')}
                </p>
              )}
            </div>

            {importPreview && (
              <div className="space-y-4" ref={importResultRef}>
                {importPreview.ai_summary && (
                  <div className="rounded-2xl border border-cyan-200 bg-cyan-50 px-4 py-3 text-sm leading-relaxed text-cyan-900">
                    {importPreview.ai_summary}
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-3">
                  <div className={`rounded-2xl border px-4 py-3 ${blockCount > 0 ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`}>
                    <p className="text-xs font-bold uppercase tracking-[0.16em]">Block</p>
                    <p className="mt-1 text-2xl font-bold">{blockCount}</p>
                  </div>
                  <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900">
                    <p className="text-xs font-bold uppercase tracking-[0.16em]">Warn</p>
                    <p className="mt-1 text-2xl font-bold">{warnCount}</p>
                  </div>
                  <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-slate-800">
                    <p className="text-xs font-bold uppercase tracking-[0.16em]">Commit</p>
                    <p className="mt-1 text-sm font-semibold">{importPreview.summary.can_commit ? 'Được phép khi xác nhận replace' : 'Bị chặn cho đến khi hết block'}</p>
                  </div>
                </div>

                {/* Only show when AI mapping is NOT available — if aiMappingAvailable, the
                    Premium AI Excel Import box below already explains the mismatch. */}
                {!aiMappingAvailable && (shouldHighlightAiMapping || importPreview.suggested_action === 'ai_mapping_review') && (
                  <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
                    <p className="font-semibold">Schema đang cần review sâu hơn</p>
                    <p className="mt-2 leading-relaxed">
                      {aiMappingLockedReason || 'Preview deterministic đang cần bạn chỉnh tay vì AI mapping chưa khả dụng cho workspace hoặc bộ file này.'}
                    </p>
                  </div>
                )}

                {editedMappingPlan && (
                  <div className="rounded-2xl border border-slate-200 bg-white p-4">
                    <p className="text-sm font-semibold text-slate-900">Review mapping theo file / sheet</p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-500">
                      Các sheet/cột confidence thấp có thể điều chỉnh bên dưới trước khi commit.
                    </p>

                    <div className="mt-4 space-y-4">
                      {editedMappingPlan.files.map((filePlan) => {
                        const activeSheet = activeSheetTab[filePlan.file_sha256] || filePlan.sheets[0]?.source_sheet || '';
                        const activeSheetData = filePlan.sheets.find((s) => s.source_sheet === activeSheet);
                        return (
                          <div key={filePlan.file_sha256} className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                            <p className="text-sm font-semibold text-slate-900">{filePlan.file_name}</p>
                            <p className="mt-1 text-xs text-slate-500">{filePlan.sheets.length} sheet được nhận diện</p>

                            {/* Tab strip — one tab per sheet */}
                            {filePlan.sheets.length > 1 && (
                              <div className="mt-3 flex flex-wrap gap-1 border-b border-slate-200 pb-0">
                                {filePlan.sheets.map((sheet) => {
                                  const isActive = sheet.source_sheet === activeSheet;
                                  const badge = confidenceBadge(sheet.confidence || 0);
                                  return (
                                    <button
                                      key={sheet.source_sheet}
                                      type="button"
                                      onClick={() => setActiveSheetTab((prev) => ({ ...prev, [filePlan.file_sha256]: sheet.source_sheet }))}
                                      className={`-mb-px inline-flex items-center gap-1.5 rounded-t-xl border border-b-0 px-3 py-2 text-xs font-semibold transition-colors ${
                                        isActive
                                          ? 'border-slate-200 bg-white text-slate-900'
                                          : 'border-transparent bg-transparent text-slate-500 hover:text-slate-700'
                                      }`}
                                    >
                                      {sheet.source_sheet}
                                      <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${badge.className}`}>
                                        {Math.round((sheet.confidence || 0) * 100)}%
                                      </span>
                                    </button>
                                  );
                                })}
                              </div>
                            )}

                            {/* Active sheet content */}
                            {activeSheetData && (
                              <div className={`rounded-2xl border border-slate-200 bg-white p-4 ${filePlan.sheets.length > 1 ? 'rounded-tl-none mt-0 border-t-0' : 'mt-3'}`}>
                                <div className="flex flex-col gap-2 lg:flex-row lg:items-start lg:justify-between">
                                  <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                                    <span>Header dòng {activeSheetData.header_row_index}</span>
                                    <span>{activeSheetData.row_count} dòng dữ liệu</span>
                                    <span>confidence {Math.round((activeSheetData.confidence || 0) * 100)}%</span>
                                    <span className={`rounded-full px-2 py-0.5 font-semibold ${confidenceBadge(activeSheetData.confidence || 0).className}`}>
                                      {confidenceBadge(activeSheetData.confidence || 0).label}
                                    </span>
                                  </div>
                                  <label className="text-xs font-medium text-slate-600">
                                    Bảng đích
                                    <select
                                      value={activeSheetData.target_table || ''}
                                      onChange={(event) => handleTargetTableChange(filePlan.file_sha256, activeSheetData.source_sheet, event.target.value)}
                                      className="mt-1 block min-w-[220px] rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-cyan-300 focus:outline-none focus:ring-2 focus:ring-cyan-100"
                                    >
                                      <option value="">Chưa chọn</option>
                                      {activeSheetData.candidate_target_tables.map((candidate) => (
                                        <option key={candidate.table_name} value={candidate.table_name}>
                                          {candidate.table_name} ({Math.round((candidate.confidence || 0) * 100)}%)
                                        </option>
                                      ))}
                                    </select>
                                  </label>
                                </div>

                                {activeSheetData.sample_rows.length > 0 && (
                                  <div className="mt-3 rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-3 py-3">
                                    <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">Mẫu dữ liệu</p>
                                    <div className="mt-2 space-y-2">
                                      {activeSheetData.sample_rows.map((row, index) => (
                                        <pre key={index} className="overflow-x-auto whitespace-pre-wrap text-xs text-slate-600">
                                          {JSON.stringify(row, null, 2)}
                                        </pre>
                                      ))}
                                    </div>
                                  </div>
                                )}

                                <div className="mt-4 grid gap-3 xl:grid-cols-2">
                                  {activeSheetData.column_mappings.map((mapping) => (
                                    <div key={`${activeSheetData.source_sheet}-${mapping.source_column}`} className="rounded-2xl border border-slate-200 bg-slate-50 px-3 py-3">
                                      <div className="flex items-start justify-between gap-3">
                                        <div>
                                          <p className="text-sm font-semibold text-slate-900">{mapping.source_column}</p>
                                          <p className="mt-1 text-xs text-slate-500">
                                            {mapping.transform_type} · {mapping.required ? 'bắt buộc' : 'tuỳ chọn'} · {Math.round((mapping.confidence || 0) * 100)}%
                                          </p>
                                        </div>
                                        <span className={`rounded-full px-2 py-1 text-[11px] font-semibold ${columnDecisionLabel(mapping.decision_status).className}`}>
                                          {columnDecisionLabel(mapping.decision_status).label}
                                        </span>
                                      </div>
                                      <label className="mt-3 block text-xs font-medium text-slate-600">
                                        Cột đích
                                        <select
                                          value={mapping.target_column || ''}
                                          onChange={(event) => handleTargetColumnChange(filePlan.file_sha256, activeSheetData.source_sheet, mapping.source_column, event.target.value)}
                                          className="mt-1 block w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700 focus:border-cyan-300 focus:outline-none focus:ring-2 focus:ring-cyan-100"
                                        >
                                          <option value="">Bỏ qua cột này</option>
                                          {mapping.candidate_target_columns.map((candidate) => (
                                            <option key={candidate.target_column} value={candidate.target_column}>
                                              {candidate.target_column} · {candidate.label_vi || candidate.data_type} · {Math.round((candidate.confidence || 0) * 100)}%
                                            </option>
                                          ))}
                                        </select>
                                      </label>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Tables detected — compact pill strip */}
                <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-400">Bảng nhận diện được</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {importPreview.table_summaries.map((table) => (
                      <span
                        key={table.table_name}
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium ${
                          table.row_count > 0
                            ? 'border-cyan-200 bg-white text-slate-800'
                            : 'border-slate-200 bg-white text-slate-400'
                        }`}
                      >
                        {table.table_name}
                        <span className={`font-normal ${table.row_count > 0 ? 'text-cyan-600' : 'text-slate-400'}`}>
                          {table.row_count} dòng
                        </span>
                      </span>
                    ))}
                  </div>
                </div>

                {/* Issues — grouped and collapsed by default for large messy imports */}
                {groupedIssues.length > 0 && (
                  <div className="space-y-3">
                    <div className="flex flex-col gap-2 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                      <div>
                        <p className="text-sm font-semibold text-slate-900">
                          {blockCount} block · {warnCount} warn
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          Hiển thị {showAllIssueGroups ? groupedIssues.length : Math.min(groupedIssues.length, ISSUE_GROUP_PREVIEW_LIMIT)} / {groupedIssues.length} nhóm sheet.
                        </p>
                      </div>
                      {groupedIssues.length > ISSUE_GROUP_PREVIEW_LIMIT && (
                        <button
                          type="button"
                          onClick={() => setShowAllIssueGroups((current) => !current)}
                          className="self-start rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 sm:self-auto"
                        >
                          {showAllIssueGroups ? 'Thu gọn nhóm' : `Xem tất cả ${groupedIssues.length} nhóm`}
                        </button>
                      )}
                    </div>
                    {(showAllIssueGroups ? groupedIssues : groupedIssues.slice(0, ISSUE_GROUP_PREVIEW_LIMIT)).map((group) => {
                      const expanded = Boolean(expandedIssueGroups[group.sheet]);
                      const visibleIssues = expanded ? group.issues : group.issues.slice(0, ISSUE_PREVIEW_LIMIT);
                      const groupBlockCount = group.issues.filter((issue) => issue.severity === 'block').length;
                      const groupWarnCount = group.issues.length - groupBlockCount;
                      return (
                        <div key={group.sheet} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
                          <div className="flex flex-col gap-2 border-b border-slate-100 bg-slate-50 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                            <div>
                              <p className="text-sm font-semibold text-slate-900">{group.sheet}</p>
                              <p className="mt-0.5 text-xs text-slate-500">
                                {groupBlockCount} block · {groupWarnCount} warn
                              </p>
                            </div>
                            {group.issues.length > ISSUE_PREVIEW_LIMIT && (
                              <button
                                type="button"
                                onClick={() => setExpandedIssueGroups((current) => ({
                                  ...current,
                                  [group.sheet]: !expanded,
                                }))}
                                className="self-start rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 sm:self-auto"
                              >
                                {expanded ? 'Thu gọn' : `Xem ${group.issues.length - ISSUE_PREVIEW_LIMIT} cảnh báo`}
                              </button>
                            )}
                          </div>
                          {visibleIssues.map((issue, index) => (
                            <div
                              key={`${group.sheet}-${issue.code}-${issue.row || 'na'}-${issue.column || 'na'}-${index}`}
                              className={`flex items-start gap-3 border-b border-slate-100 px-4 py-3 last:border-b-0 ${
                                issue.severity === 'block' ? 'bg-rose-50/60' : 'bg-amber-50/60'
                              }`}
                            >
                              <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                                issue.severity === 'block'
                                  ? 'bg-rose-100 text-rose-700'
                                  : 'bg-amber-100 text-amber-700'
                              }`}>
                                {issue.severity}
                              </span>
                              <div className="min-w-0 flex-1">
                                <p className="text-sm text-slate-800">{issue.message_vi}</p>
                                {issue.fix_vi && (
                                  <p className="mt-0.5 text-xs text-slate-500">{issue.fix_vi}</p>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {totalPredictedDropped > 0 && (
              <div className={`rounded-2xl border px-4 py-3 text-sm ${hasHighDropRatio ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-slate-200 bg-slate-50 text-slate-700'}`}>
                <p className="font-semibold">
                  {hasHighDropRatio ? '⚠ Cảnh báo: nhiều dòng sẽ bị bỏ khi import' : 'Dự kiến bỏ dòng khi import'}
                </p>
                <p className="mt-1 leading-relaxed">
                  Tổng cộng <span className="font-bold">{totalPredictedDropped} dòng</span> sẽ bị loại do mã FK không khớp với dimension.
                  Dòng hợp lệ vẫn được nạp đầy đủ.
                </p>
                {Object.entries(importPreview?.predicted_dropped_rows || {}).map(([sheet, count]) => (
                  <p key={sheet} className="mt-1 text-xs opacity-80">
                    {sheet}: {count} dòng
                  </p>
                ))}
              </div>
            )}

            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <button
                type="button"
                onClick={() => setCurrentStep(STEP_INDEX_BY_ID.template)}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Quay lại template
              </button>
              <div className="flex flex-col items-stretch gap-1.5 sm:items-end">
                <button
                  type="button"
                  onClick={handleUploadContinue}
                  disabled={stepLoading === 'upload' || !canContinueToReview}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Sang bước review
                </button>
                {!importPreview && (
                  <p className="max-w-sm text-right text-[11px] leading-relaxed text-slate-500">
                    Kiểm tra file trước để sang bước review.
                  </p>
                )}
                {importPreview && committableCount === 0 && (
                  <p className="max-w-sm text-right text-[11px] leading-relaxed text-amber-700">
                    ORCA đã thử map hết khả năng nhưng chưa sheet nào đủ điều kiện import. Xem các lỗi chặn bên dưới và sửa theo gợi ý, rồi kiểm tra lại file.
                  </p>
                )}
              </div>
            </div>
          </div>
        )}

        {currentStep === STEP_INDEX_BY_ID.review && (
          <div className="space-y-5">
            {isFirstImport ? (
              <div className="rounded-2xl border border-cyan-200 bg-cyan-50 px-4 py-4 text-sm text-cyan-900">
                <p className="font-semibold">Xác nhận nạp dữ liệu lần đầu</p>
                <p className="mt-2 leading-relaxed">
                  File này sẽ được nạp vào workspace để bắt đầu. Hãy đảm bảo file đầy đủ trước khi import — bạn vẫn có thể import lại sau này.
                </p>
              </div>
            ) : (
              <div className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-4 text-sm text-rose-900">
                <p className="font-semibold">Xác nhận replace toàn bộ dữ liệu</p>
                <p className="mt-2 leading-relaxed">
                  Lần import này sẽ xóa sạch dữ liệu hiện có của workspace và thay bằng nội dung trong file upload.
                  Chỉ tiếp tục khi bạn chắc chắn đây là file đầy đủ.
                </p>
              </div>
            )}

            {/* Partial-import notice: some tables will be skipped */}
            {importPreview && !importPreview.summary.can_commit && blockCount > 0 && (
              <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                <p className="font-semibold">Import một phần — {blockCount} lỗi chặn sẽ bỏ qua</p>
                <p className="mt-1 leading-relaxed">
                  Các bảng có lỗi chặn sẽ được bỏ qua. Dữ liệu hợp lệ từ các bảng còn lại vẫn được nạp vào workspace.
                  {importPreview.summary.committable_tables_count === 0 && ' Hiện tại chưa có bảng nào đủ điều kiện — commit vẫn chạy nhưng sẽ không ghi dữ liệu.'}
                </p>
              </div>
            )}

            <div className="grid gap-4 lg:grid-cols-[minmax(0,1.05fr),minmax(0,0.95fr)]">
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-sm font-semibold text-slate-900">Tóm tắt import</p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="rounded-2xl border border-slate-200 bg-white px-3 py-3">
                    <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Template</p>
                    <p className="mt-1 text-sm font-semibold text-slate-900">{selectedTemplateEntry?.name || selectedTemplate || 'Chưa chọn'}</p>
                  </div>
                  <div className="rounded-2xl border border-slate-200 bg-white px-3 py-3">
                    <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Batch hiện tại</p>
                    <p className="mt-1 text-sm font-semibold text-slate-900">{importCommitBatchId || 'Chưa import'}</p>
                  </div>
                </div>
                <div className="mt-4 rounded-2xl border border-slate-200 bg-white px-4 py-3">
                  <p className="text-sm font-semibold text-slate-900">Kết quả validation</p>
                  <p className="mt-2 text-sm text-slate-700">
                    {importPreview?.summary.can_commit
                      ? (importPreview.summary.skipped_tables_count ?? 0) > 0
                        ? `Import một phần: ${importPreview.summary.committable_tables_count ?? 0} bảng đủ điều kiện, ${importPreview.summary.skipped_tables_count ?? 0} bảng bị bỏ qua. ${warnCount > 0 ? `${warnCount} cảnh báo phụ.` : ''}`
                        : `Sẵn sàng commit. ${warnCount > 0 ? `${warnCount} cảnh báo không chặn.` : 'Không có lỗi.'}`
                      : blockCount > 0 && committableCount > 0
                        ? `Import một phần: ${committableCount} bảng đủ điều kiện, ${blockCount} lỗi chặn sẽ khiến các bảng còn lại bị bỏ qua.`
                        : blockCount > 0
                        ? `Còn ${blockCount} lỗi chặn — chưa có bảng nào đủ điều kiện import.`
                        : 'Cần xác nhận lại mapping ở bước upload trước khi commit.'}
                  </p>
                  {importFiles.length > 0 ? (
                    <p className="mt-2 text-xs text-slate-500">Bộ file sẵn sàng để commit: {selectedImportLabel}</p>
                  ) : (
                    <p className="mt-2 text-xs text-amber-700">
                      Bộ file đã bị mất khỏi phiên trình duyệt. Bấm "Quay lại bước upload" để chọn lại.
                    </p>
                  )}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-4">
                <label className="flex items-start gap-3 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={replaceConfirmed}
                    onChange={(event) => setReplaceConfirmed(event.target.checked)}
                    className="mt-1 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-400"
                  />
                  <span>
                    {isFirstImport ? (
                      <>Tôi xác nhận đây là file dữ liệu chính thức để nạp vào workspace.</>
                    ) : (
                      <>Tôi hiểu rằng thao tác này sẽ <span className="font-bold text-slate-900">XÓA &amp; THAY TOÀN BỘ</span> dữ liệu hiện có của workspace bằng file import này.</>
                    )}
                  </span>
                </label>

                <div className="mt-4 flex flex-col gap-3">
                  <button
                    type="button"
                    onClick={handleConfirmImport}
                    disabled={stepLoading === 'commit' || !replaceConfirmed || importFiles.length === 0}
                    className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {stepLoading === 'commit' ? 'Đang import...' : 'Commit import vào workspace'}
                  </button>
                  <button
                    type="button"
                    onClick={handleResetToUpload}
                    className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
                  >
                    Quay lại bước upload
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {currentStep === STEP_INDEX_BY_ID.done && (
          <div className="space-y-5">
            <div className="rounded-3xl border border-emerald-200 bg-[radial-gradient(circle_at_top_left,_rgba(16,185,129,0.14),_transparent_38%),linear-gradient(180deg,#f5fffb_0%,#ecfdf5_100%)] p-5">
              <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-emerald-700">Workspace Ready</p>
              <h3 className="mt-2 text-2xl font-bold text-slate-900">Dữ liệu riêng đã sẵn sàng</h3>
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-700">
                Template đã được khóa, file import đã load vào workspace riêng và luồng onboarding đã được lưu lại để có thể audit hoặc resume về sau.
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-2xl border border-emerald-200 bg-white px-4 py-3">
                  <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Template</p>
                  <p className="mt-1 text-sm font-semibold text-slate-900">{selectedTemplateEntry?.name || selectedTemplate || 'N/A'}</p>
                </div>
                <div className="rounded-2xl border border-emerald-200 bg-white px-4 py-3">
                  <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Batch ID</p>
                  <p className="mt-1 break-all text-sm font-semibold text-slate-900">{importCommitBatchId || 'Đã lưu trong workspace'}</p>
                </div>
                <div className="rounded-2xl border border-emerald-200 bg-white px-4 py-3">
                  <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Trạng thái</p>
                  <p className="mt-1 text-sm font-semibold text-slate-900">Sẵn sàng để hỏi ORCA</p>
                </div>
              </div>
            </div>

            {lastCommitResult?.data_health_status === 'pending' && (
              <div className="rounded-2xl border border-sky-200 bg-sky-50 px-4 py-4 text-sm text-sky-900">
                <p className="font-semibold">Data Quality Copilot đang chạy nền</p>
                <p className="mt-2 leading-relaxed">
                  ORCA đang quét nhanh chất lượng dữ liệu ngay sau import. Báo cáo sẽ xuất hiện trong mục báo cáo/artifacts khi hoàn tất.
                </p>
              </div>
            )}

            {lastCommitResult && lastCommitResult.dropped_total > 0 && (
              <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-4">
                <p className="text-sm font-semibold text-amber-800">
                  Đã bỏ {lastCommitResult.dropped_total} dòng do thiếu mã tham chiếu
                </p>
                <p className="mt-1 text-xs text-amber-700">
                  Các dòng dưới đây bị loại khỏi workspace vì khoá ngoại không khớp với dimension tương ứng.
                  Bổ sung dữ liệu dimension còn thiếu rồi re-upload để phục hồi.
                </p>
                <table className="mt-3 w-full text-xs">
                  <thead>
                    <tr className="border-b border-amber-200">
                      <th className="pb-1 text-left font-semibold text-amber-700">Sheet</th>
                      <th className="pb-1 text-left font-semibold text-amber-700">Cột FK</th>
                      <th className="pb-1 text-left font-semibold text-amber-700">Bảng tham chiếu</th>
                      <th className="pb-1 text-left font-semibold text-amber-700">Mã thiếu (ví dụ)</th>
                      <th className="pb-1 text-right font-semibold text-amber-700">Số dòng bỏ</th>
                    </tr>
                  </thead>
                  <tbody>
                    {lastCommitResult.dropped_rows.map((item, i) => (
                      <tr key={i} className="border-b border-amber-100">
                        <td className="py-1 pr-3 text-amber-900">{item.sheet}</td>
                        <td className="py-1 pr-3 text-amber-900">{item.fk_column}</td>
                        <td className="py-1 pr-3 text-amber-900">{item.target_table}</td>
                        <td className="py-1 pr-3 text-amber-700">{item.sample_values && item.sample_values.length > 0 ? item.sample_values.join(', ') : '—'}</td>
                        <td className="py-1 text-right font-semibold text-amber-900">{item.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Skipped tables notice (partial import) */}
            {lastCommitResult?.skipped_tables && lastCommitResult.skipped_tables.length > 0 && (
              <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3">
                <p className="text-sm font-semibold text-amber-800">
                  Import một phần: {lastCommitResult.skipped_tables.length} bảng bị bỏ qua
                </p>
                <ul className="mt-2 space-y-1">
                  {lastCommitResult.skipped_tables.map((s, i) => (
                    <li key={i} className="text-xs text-amber-700">
                      <span className="font-medium">{s.table}</span>
                      {s.missing_columns.length > 0 && (
                        <span> — thiếu cột bắt buộc: {s.missing_columns.join(', ')}</span>
                      )}
                    </li>
                  ))}
                </ul>
                <p className="mt-2 text-xs text-amber-600">
                  Import lại với file bổ sung cột còn thiếu để mở khóa thêm câu hỏi.
                </p>
              </div>
            )}

            {/* Capability Card — 2-column answerable / locked */}
            {coverage && coverage.questions.length > 0 && (
              <div className="rounded-2xl border border-slate-200 bg-white p-4">
                <p className="text-sm font-semibold text-slate-800">
                  Thẻ năng lực — {coverage.questions.filter((q) => q.status === 'answerable').length}/{coverage.questions.length} câu hỏi sẵn sàng
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  {/* Answerable column */}
                  <div>
                    <p className="mb-2 text-[11px] font-bold uppercase tracking-wide text-emerald-700">✅ Hỏi được ngay</p>
                    <ul className="space-y-1.5">
                      {coverage.questions.filter((q) => q.status === 'answerable').map((q) => (
                        <li key={q.id}>
                          <button
                            type="button"
                            onClick={() => {
                              onAskQuestion?.(q.text);
                              onExit();
                            }}
                            title="Bấm để đóng wizard và hỏi trong chat"
                            className="w-full rounded-lg border border-emerald-100 bg-emerald-50 px-3 py-2 text-left text-xs font-medium text-emerald-800 transition hover:bg-emerald-100"
                          >
                            {q.text}
                          </button>
                        </li>
                      ))}
                      {coverage.questions.filter((q) => q.status === 'answerable').length === 0 && (
                        <li className="text-xs text-slate-400">Chưa có câu hỏi nào sẵn sàng.</li>
                      )}
                    </ul>
                  </div>
                  {/* Locked column */}
                  <div>
                    <p className="mb-2 text-[11px] font-bold uppercase tracking-wide text-slate-500">🔒 Mở khóa thêm</p>
                    <ul className="space-y-1.5">
                      {coverage.questions.filter((q) => q.status === 'locked').map((q) => (
                        <li key={q.id}>
                          <button
                            type="button"
                            onClick={() => setCurrentStep(STEP_INDEX_BY_ID.upload)}
                            className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs text-slate-500 transition hover:bg-slate-100"
                          >
                            <span className="block">{q.text}</span>
                            {(q.needs_tables_labels || q.needs_tables).length > 0 && (
                              <span className="mt-0.5 block text-[10px] text-slate-400">
                                Cần import: {(q.needs_tables_labels || q.needs_tables).join(', ')}
                              </span>
                            )}
                          </button>
                        </li>
                      ))}
                      {coverage.questions.filter((q) => q.status === 'locked').length === 0 && (
                        <li className="text-xs text-emerald-600">Tất cả câu hỏi đã mở khóa!</li>
                      )}
                    </ul>
                  </div>
                </div>
              </div>
            )}

            {!ragUnavailable && !hideDocUpload && (
              <div className="rounded-2xl border border-cyan-200 bg-cyan-50 px-4 py-4">
                <p className="text-sm font-semibold text-cyan-900">
                  Tải tài liệu để hỏi theo văn bản (không bắt buộc)
                </p>
                <p className="mt-1 text-sm leading-relaxed text-cyan-800">
                  Hỗ trợ PDF, .md, .txt, .docx, .pptx, .xlsx. Đã dùng {ragDocsUsed}/{ragDocLimit} tài liệu của gói.
                </p>
                <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
                  <input
                    type="file"
                    accept=".pdf,.md,.txt,.docx,.pptx,.xlsx"
                    onChange={(event) => { setDocFile(event.target.files?.[0] || null); setDocError(''); }}
                    className="block w-full rounded-xl border border-cyan-200 bg-white px-3 py-2 text-sm sm:flex-1"
                  />
                  <button
                    type="button"
                    onClick={handleUploadDoc}
                    disabled={!docFile || docLoading || ragAtLimit}
                    className="shrink-0 rounded-xl bg-cyan-700 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-800 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {docLoading ? 'Đang tải...' : 'Tải tài liệu lên'}
                  </button>
                </div>
                {ragAtLimit && (
                  <p className="mt-2 text-xs text-cyan-800">Đã đạt giới hạn {ragDocLimit} tài liệu của gói. Xóa bớt để tải thêm.</p>
                )}
                {docError && <p className="mt-2 text-xs text-rose-600">{docError}</p>}
                {orgDocs.length > 0 && (
                  <ul className="mt-3 space-y-1">
                    {orgDocs.map((doc) => (
                      <li key={doc.doc_id} className="flex items-center justify-between gap-2 rounded-lg bg-white px-3 py-2 text-sm text-slate-700">
                        <span className="truncate">{doc.title || doc.doc_id}</span>
                        <button
                          type="button"
                          onClick={() => handleDeleteDoc(doc.doc_id)}
                          disabled={docLoading}
                          className="shrink-0 text-xs font-semibold text-rose-600 transition hover:text-rose-700 disabled:opacity-60"
                        >
                          Xóa
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <button
                type="button"
                onClick={onExit}
                className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800"
              >
                Trải nghiệm ngay
              </button>
              <button
                type="button"
                onClick={() => setCurrentStep(STEP_INDEX_BY_ID.upload)}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Re-upload dữ liệu khác
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
