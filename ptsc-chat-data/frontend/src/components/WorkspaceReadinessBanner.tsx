import type { OrgReadinessResponse } from '../types';

const STEP_LABELS: Record<string, string> = {
  template: 'chọn template ngành',
  data: 'import dữ liệu',
};

interface WorkspaceReadinessBannerProps {
  readiness: OrgReadinessResponse;
  isAdmin: boolean;
  forceVisible?: boolean;
  actionHref?: string;
  actionLabel?: string;
}

function describeMissingSteps(readiness: OrgReadinessResponse): string {
  const labels = readiness.missing_steps
    .map((step) => STEP_LABELS[step] || step)
    .filter(Boolean);

  if (labels.length === 0) {
    return 'các bước cấu hình chính';
  }

  if (labels.length === 1) {
    return labels[0];
  }

  return `${labels.slice(0, -1).join(', ')} và ${labels[labels.length - 1]}`;
}

export function WorkspaceReadinessBanner({
  readiness,
  isAdmin,
  forceVisible = false,
  actionHref,
  actionLabel,
}: WorkspaceReadinessBannerProps) {
  if ((!isAdmin && !forceVisible) || (readiness.is_ready && !forceVisible)) {
    return null;
  }

  const missingCopy = describeMissingSteps(readiness);
  const isReady = readiness.is_ready;
  const wrapClass = isReady
    ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
    : 'border-amber-200 bg-amber-50 text-amber-900';
  const chipClass = isReady
    ? 'border-emerald-200 bg-white text-emerald-800'
    : 'border-amber-200 bg-white text-amber-800';
  const title = isReady ? 'Tenant đã sẵn sàng cho truy vấn' : 'Tenant chưa setup xong';
  const detail = isReady
    ? 'Template và dữ liệu chính đã sẵn sàng. Bạn có thể chuyển lại workspace chính để bắt đầu hỏi ORCA.'
    : `Tenant chưa setup xong: ${missingCopy}. Bạn vẫn có thể chat thử, nhưng dữ liệu chưa sẵn sàng.`;

  return (
    <section className={`rounded-2xl border px-4 py-4 shadow-sm ${wrapClass}`}>
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0">
          <p className="text-[11px] font-bold uppercase tracking-[0.18em] opacity-70">Workspace Readiness</p>
          <h3 className="mt-1 text-base font-bold">{title}</h3>
          <p className="mt-1 text-sm leading-relaxed opacity-90">{detail}</p>
        </div>
        {actionHref && actionLabel && (
          <a
            href={actionHref}
            className="inline-flex items-center justify-center rounded-xl border border-current px-3 py-2 text-sm font-semibold transition hover:bg-white/70"
          >
            {actionLabel}
          </a>
        )}
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${chipClass}`}>
          Template: {readiness.template_applied ? 'done' : 'pending'}
        </span>
        <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${chipClass}`}>
          Data: {readiness.has_data ? 'done' : 'pending'}
        </span>
      </div>
    </section>
  );
}