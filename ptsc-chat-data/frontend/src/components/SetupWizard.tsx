import { useEffect, useMemo, useState } from 'react';
import {
  applyCurrentOrgTemplate,
  commitCurrentOrgImport,
  createCurrentOrgCheckoutSession,
  inviteCurrentOrgMember,
  listTemplates,
  previewCurrentOrgImport,
} from '../api';
import type {
  DataImportPreviewResponse,
  OrgSummaryResponse,
  TemplateCatalogEntry,
} from '../types';

interface SetupWizardProps {
  org: OrgSummaryResponse;
  onWorkspaceRefresh: () => Promise<void> | void;
  onExit: () => void;
  initialStep?: number;
}

const STEP_LABELS = [
  { id: 'template', title: 'Template', description: 'Chọn ngành cho workspace' },
  { id: 'data', title: 'Data', description: 'Upload Excel hoặc dùng sample data' },
  { id: 'members', title: 'Members', description: 'Mời team vào workspace' },
  { id: 'plan', title: 'Plan', description: 'Chọn trial, free hoặc paid' },
];

const TEMPLATE_ORDER = [
  'heavy_industry',
  'commerce_logistics',
  'real_estate_services',
  'mechanical_manufacturing',
];

function normalizeEmailList(value: string): string[] {
  return Array.from(
    new Set(
      value
        .split(/[\n,;]+/)
        .map((item) => item.trim().toLowerCase())
        .filter(Boolean),
    ),
  );
}

export function SetupWizard({ org, onWorkspaceRefresh, onExit, initialStep = 0 }: SetupWizardProps) {
  const [currentStep, setCurrentStep] = useState(initialStep);
  const [templates, setTemplates] = useState<TemplateCatalogEntry[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState(String(org.industry || '').trim());
  const [dataMode, setDataMode] = useState<'upload' | 'sample'>('sample');
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importPreview, setImportPreview] = useState<DataImportPreviewResponse | null>(null);
  const [inviteEmails, setInviteEmails] = useState('');
  const [inviteRole, setInviteRole] = useState<'admin' | 'analyst' | 'viewer'>('viewer');
  const [planChoice, setPlanChoice] = useState<'trial' | 'free' | 'paid'>('trial');
  const [paidPlan, setPaidPlan] = useState<'starter' | 'growth' | 'business'>('growth');
  const [stepLoading, setStepLoading] = useState('');
  const [actionError, setActionError] = useState('');
  const [actionMessage, setActionMessage] = useState('');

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
        setActionError(error instanceof Error ? error.message : 'Không thể tải template catalog.');
      })
      .finally(() => {
        if (!active) return;
        setTemplatesLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const orderedTemplates = useMemo(() => {
    const bySlug = new Map(templates.map((item) => [item.slug, item]));
    return TEMPLATE_ORDER.map((slug) => bySlug.get(slug)).filter(Boolean) as TemplateCatalogEntry[];
  }, [templates]);

  async function handleTemplateContinue() {
    if (!selectedTemplate) {
      setActionError('Chọn một template trước khi tiếp tục.');
      return;
    }
    setStepLoading('template');
    setActionError('');
    setActionMessage('');
    try {
      await applyCurrentOrgTemplate(selectedTemplate, false, 'keep');
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage('Đã áp dụng template cho workspace.');
      setCurrentStep(1);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể áp dụng template.');
    } finally {
      setStepLoading('');
    }
  }

  async function handlePreviewImport() {
    if (!importFile) return;
    setStepLoading('preview');
    setActionError('');
    try {
      const preview = await previewCurrentOrgImport(importFile);
      setImportPreview(preview);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể preview file upload.');
    } finally {
      setStepLoading('');
    }
  }

  async function handleDataContinue() {
    setStepLoading('data');
    setActionError('');
    setActionMessage('');
    try {
      if (dataMode === 'sample') {
        const templateToApply = selectedTemplate || String(org.industry || '').trim();
        if (!templateToApply) {
          throw new Error('Cần chọn template trước khi nạp sample data.');
        }
        await applyCurrentOrgTemplate(templateToApply, true, 'keep');
      } else {
        if (!importFile) {
          throw new Error('Chọn file Excel trước khi import dữ liệu.');
        }
        await commitCurrentOrgImport(importFile);
      }
      await Promise.resolve(onWorkspaceRefresh());
      setActionMessage(dataMode === 'sample' ? 'Đã nạp sample data.' : 'Đã import dữ liệu vào workspace.');
      setCurrentStep(2);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể hoàn tất bước dữ liệu.');
    } finally {
      setStepLoading('');
    }
  }

  async function handleMembersContinue(skip = false) {
    setStepLoading('members');
    setActionError('');
    setActionMessage('');
    try {
      const emails = normalizeEmailList(inviteEmails);
      if (!skip && emails.length > 0) {
        for (const email of emails) {
          await inviteCurrentOrgMember({ email, role: inviteRole });
        }
        setActionMessage(`Đã gửi ${emails.length} lời mời thành viên.`);
      } else {
        setActionMessage('Bỏ qua bước mời thành viên lúc này.');
      }
      await Promise.resolve(onWorkspaceRefresh());
      setCurrentStep(3);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể hoàn tất bước thành viên.');
    } finally {
      setStepLoading('');
    }
  }

  async function handlePlanComplete() {
    setStepLoading('plan');
    setActionError('');
    setActionMessage('');
    try {
      if (planChoice === 'paid') {
        const origin = typeof window !== 'undefined' ? window.location.origin : '';
        const checkout = await createCurrentOrgCheckoutSession({
          plan: paidPlan,
          startTrial: false,
          successUrl: origin ? `${origin}/dashboard` : '/dashboard',
          cancelUrl: origin ? `${origin}/dashboard/setup` : '/dashboard/setup',
        });
        if (checkout.checkout_url) {
          window.location.assign(checkout.checkout_url);
          return;
        }
        setActionMessage('Checkout đã được tạo nhưng chưa có URL live. Quay lại chat để tiếp tục.');
      } else if (planChoice === 'free') {
        setActionMessage('Đã giữ workspace ở chế độ hiện tại. Có thể nâng cấp sau.');
      } else {
        setActionMessage('Đã giữ trial mặc định 14 ngày cho workspace.');
      }
      await Promise.resolve(onWorkspaceRefresh());
      onExit();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Không thể hoàn tất bước plan.');
    } finally {
      setStepLoading('');
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-col gap-3 border-b border-slate-200 pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-cyan-700">
            Setup Wizard · Bước {currentStep + 1}/4
          </p>
          <h2 className="mt-1 text-xl font-bold text-slate-900">{STEP_LABELS[currentStep].title}</h2>
          <p className="mt-1 text-sm text-slate-600">{STEP_LABELS[currentStep].description}</p>
        </div>
        <button
          type="button"
          onClick={onExit}
          className="inline-flex items-center justify-center rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
        >
          Back to chat
        </button>
      </div>

      <div className="mt-4 grid gap-2 sm:grid-cols-4">
        {STEP_LABELS.map((step, index) => (
          <div
            key={step.id}
            className={`rounded-2xl border px-3 py-3 ${
              index === currentStep ? 'border-cyan-300 bg-cyan-50' : index < currentStep ? 'border-emerald-200 bg-emerald-50' : 'border-slate-200 bg-slate-50'
            }`}
          >
            <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Step {index + 1}</p>
            <p className="mt-1 text-sm font-semibold text-slate-900">{step.title}</p>
          </div>
        ))}
      </div>

      {(actionError || actionMessage) && (
        <div className={`mt-4 rounded-2xl px-4 py-3 text-sm ${actionError ? 'border border-rose-200 bg-rose-50 text-rose-700' : 'border border-emerald-200 bg-emerald-50 text-emerald-800'}`}>
          {actionError || actionMessage}
        </div>
      )}

      <div className="mt-5">
        {currentStep === 0 && (
          <div className="space-y-4">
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
                    className={`rounded-2xl border p-4 text-left transition ${active ? 'border-cyan-300 bg-cyan-50' : 'border-slate-200 bg-slate-50 hover:border-cyan-200 hover:bg-white'}`}
                  >
                    <p className="text-base font-bold text-slate-900">{template.name}</p>
                    <p className="mt-1 text-sm text-slate-600">{template.description}</p>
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
                disabled={stepLoading === 'template' || !selectedTemplate}
                className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {stepLoading === 'template' ? 'Đang áp dụng...' : 'Tiếp tục với template này'}
              </button>
            </div>
          </div>
        )}

        {currentStep === 1 && (
          <div className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <button
                type="button"
                onClick={() => setDataMode('upload')}
                className={`rounded-2xl border p-4 text-left transition ${dataMode === 'upload' ? 'border-cyan-300 bg-cyan-50' : 'border-slate-200 bg-slate-50 hover:border-cyan-200 hover:bg-white'}`}
              >
                <p className="text-base font-bold text-slate-900">Upload Excel</p>
                <p className="mt-1 text-sm text-slate-600">Import file dữ liệu vào workspace riêng của tenant.</p>
              </button>
              <button
                type="button"
                onClick={() => setDataMode('sample')}
                className={`rounded-2xl border p-4 text-left transition ${dataMode === 'sample' ? 'border-cyan-300 bg-cyan-50' : 'border-slate-200 bg-slate-50 hover:border-cyan-200 hover:bg-white'}`}
              >
                <p className="text-base font-bold text-slate-900">Use sample data</p>
                <p className="mt-1 text-sm text-slate-600">Nạp sample corpus mặc định để chat thử ngay.</p>
              </button>
            </div>

            {dataMode === 'upload' && (
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <label className="block text-sm font-medium text-slate-700">
                  Chọn file Excel
                  <input
                    type="file"
                    accept=".csv,.xlsx,.xlsm"
                    onChange={(event) => setImportFile(event.target.files?.[0] || null)}
                    className="mt-2 block w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
                  />
                </label>
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={handlePreviewImport}
                    disabled={!importFile || stepLoading === 'preview' || stepLoading === 'data'}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {stepLoading === 'preview' ? 'Đang preview...' : 'Preview file'}
                  </button>
                  {importPreview && (
                    <p className="text-sm text-slate-600">
                      {importPreview.table_summaries.length} bảng · {importPreview.file_name}
                    </p>
                  )}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setCurrentStep(0)}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Quay lại
              </button>
              <button
                type="button"
                onClick={handleDataContinue}
                disabled={stepLoading === 'data' || (dataMode === 'upload' && !importFile)}
                className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {stepLoading === 'data' ? 'Đang xử lý...' : 'Tiếp tục'}
              </button>
            </div>
          </div>
        )}

        {currentStep === 2 && (
          <div className="space-y-4">
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
              <label className="block text-sm font-medium text-slate-700">
                Email thành viên
                <textarea
                  value={inviteEmails}
                  onChange={(event) => setInviteEmails(event.target.value)}
                  placeholder="teammate@company.com\nfinance@company.com"
                  rows={4}
                  className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                />
              </label>
              <label className="mt-3 block text-sm font-medium text-slate-700">
                Role mặc định
                <select
                  value={inviteRole}
                  onChange={(event) => setInviteRole(event.target.value as 'admin' | 'analyst' | 'viewer')}
                  className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                >
                  <option value="viewer">Viewer</option>
                  <option value="analyst">Analyst</option>
                  <option value="admin">Admin</option>
                </select>
              </label>
            </div>

            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setCurrentStep(1)}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Quay lại
              </button>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleMembersContinue(true)}
                  disabled={stepLoading === 'members'}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Skip for now
                </button>
                <button
                  type="button"
                  onClick={() => handleMembersContinue(false)}
                  disabled={stepLoading === 'members'}
                  className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {stepLoading === 'members' ? 'Đang gửi...' : 'Gửi lời mời và tiếp tục'}
                </button>
              </div>
            </div>
          </div>
        )}

        {currentStep === 3 && (
          <div className="space-y-4">
            <div className="grid gap-4 md:grid-cols-3">
              {[
                { value: 'trial', title: 'Trial 14 ngày', detail: 'Giữ trial mặc định để tiếp tục chat ngay.' },
                { value: 'free', title: 'Free / giữ hiện trạng', detail: 'Không mở checkout ở bước này.' },
                { value: 'paid', title: 'Paid', detail: 'Mở Stripe checkout để hoàn tất thanh toán.' },
              ].map((option) => (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setPlanChoice(option.value as 'trial' | 'free' | 'paid')}
                  className={`rounded-2xl border p-4 text-left transition ${planChoice === option.value ? 'border-cyan-300 bg-cyan-50' : 'border-slate-200 bg-slate-50 hover:border-cyan-200 hover:bg-white'}`}
                >
                  <p className="text-base font-bold text-slate-900">{option.title}</p>
                  <p className="mt-1 text-sm text-slate-600">{option.detail}</p>
                </button>
              ))}
            </div>

            {planChoice === 'paid' && (
              <label className="block text-sm font-medium text-slate-700">
                Gói thanh toán
                <select
                  value={paidPlan}
                  onChange={(event) => setPaidPlan(event.target.value as 'starter' | 'growth' | 'business')}
                  className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition focus:border-cyan-400"
                >
                  <option value="starter">Starter</option>
                  <option value="growth">Growth</option>
                  <option value="business">Business</option>
                </select>
              </label>
            )}

            <div className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setCurrentStep(2)}
                className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                Quay lại
              </button>
              <button
                type="button"
                onClick={handlePlanComplete}
                disabled={stepLoading === 'plan'}
                className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {stepLoading === 'plan' ? 'Đang xử lý...' : 'Hoàn tất setup'}
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}