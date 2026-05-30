import type { OrgReadinessResponse } from '../types';
import { CheckCircle2, AlertTriangle, ArrowRight } from 'lucide-react';
import { Badge } from './ui/badge';

const STEP_LABELS: Record<string, string> = {
  template: 'Chọn template ngành',
  data: 'Import dữ liệu',
};

interface WorkspaceReadinessBannerProps {
  readiness: OrgReadinessResponse;
  isAdmin: boolean;
  forceVisible?: boolean;
  actionHref?: string;
  actionLabel?: string;
}

function describeMissingSteps(readiness: OrgReadinessResponse): string {
  const labels = readiness.missing_steps.map((s) => STEP_LABELS[s] || s).filter(Boolean);
  if (!labels.length) return 'các bước cấu hình chính';
  if (labels.length === 1) return labels[0];
  return `${labels.slice(0, -1).join(', ')} và ${labels[labels.length - 1]}`;
}

export function WorkspaceReadinessBanner({
  readiness, isAdmin, forceVisible = false, actionHref, actionLabel,
}: WorkspaceReadinessBannerProps) {
  if ((!isAdmin && !forceVisible) || (readiness.is_ready && !forceVisible)) return null;

  const isReady = readiness.is_ready;

  return (
    <section className={`rounded-xl border px-4 py-4 shadow-sm ${
      isReady ? 'border-emerald-200 bg-emerald-50' : 'border-amber-200 bg-amber-50'
    }`}>
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-start gap-3 min-w-0">
          <div className={`flex-none mt-0.5 h-8 w-8 rounded-lg flex items-center justify-center ${
            isReady ? 'bg-emerald-100' : 'bg-amber-100'
          }`}>
            {isReady
              ? <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              : <AlertTriangle className="h-4 w-4 text-amber-600" />
            }
          </div>
          <div className="min-w-0">
            <p className={`text-[10px] font-bold uppercase tracking-widest mb-0.5 ${
              isReady ? 'text-emerald-600' : 'text-amber-600'
            }`}>Workspace Readiness</p>
            <h3 className={`text-sm font-bold ${isReady ? 'text-emerald-900' : 'text-amber-900'}`}>
              {isReady ? 'Workspace đã sẵn sàng' : 'Workspace chưa setup xong'}
            </h3>
            <p className={`mt-0.5 text-xs leading-relaxed ${isReady ? 'text-emerald-800' : 'text-amber-800'}`}>
              {isReady
                ? 'Template và dữ liệu đã sẵn sàng. Bạn có thể bắt đầu hỏi ORCA.'
                : `Còn thiếu: ${describeMissingSteps(readiness)}.`}
            </p>
          </div>
        </div>
        {actionHref && actionLabel && (
          <a
            href={actionHref}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-all hover:shadow-sm active:scale-95 ${
              isReady
                ? 'border-emerald-300 bg-white text-emerald-700 hover:bg-emerald-50'
                : 'border-amber-300 bg-white text-amber-700 hover:bg-amber-50'
            }`}
          >
            {actionLabel}
            <ArrowRight className="h-3.5 w-3.5" />
          </a>
        )}
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <Badge variant={readiness.template_applied ? 'success' : 'warning'} className="text-[10px]">
          Template: {readiness.template_applied ? '✓ done' : '○ pending'}
        </Badge>
        <Badge variant={readiness.has_data ? 'success' : 'warning'} className="text-[10px]">
          Data: {readiness.has_data ? '✓ done' : '○ pending'}
        </Badge>
      </div>
    </section>
  );
}
