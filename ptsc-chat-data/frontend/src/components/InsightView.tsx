import { InsightResponse } from '../types';
import { TrendingUp, AlertTriangle, Database, Lightbulb } from 'lucide-react';
import { MarkdownLite } from './MarkdownLite';

function ConfidenceBadge({ confidence }: { confidence: number }) {
  const pct = Math.round(confidence * 100);

  if (pct >= 90) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-bold text-emerald-700 px-2 py-0.5 bg-emerald-50 border border-emerald-200 rounded-full">
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
        Tin cậy cao
      </span>
    );
  }
  if (pct >= 70) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-slate-600 px-2 py-0.5 bg-slate-100 border border-slate-200 rounded-full">
        <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
        Đáng tin cậy
      </span>
    );
  }
  if (pct >= 50) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-bold text-amber-700 px-2 py-0.5 bg-amber-50 border border-amber-200 rounded-full">
        <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
        Cần kiểm tra
      </span>
    );
  }
  return null;
}

export function InsightView({ insight }: { insight: InsightResponse }) {
  const causesToShow = (insight.causes || []).filter(Boolean).slice(0, 3);

  return (
    <div className="bg-paper flex-1 rounded-xl border border-line-soft overflow-hidden shadow-card">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-line-soft bg-paper-soft">
        <div className="flex items-center gap-2">
          <Lightbulb className="h-4 w-4 text-orca-amber" />
          <h2 className="text-sm font-bold text-ink">Phân tích thông minh</h2>
        </div>
        <ConfidenceBadge confidence={insight.confidence} />
      </div>

      <div className="p-5 space-y-4 text-sm">
        {/* Summary */}
        <div className="rounded-lg bg-[#f0f7ff] border border-blue-100 px-4 py-3">
          <MarkdownLite
            text={insight.summary}
            className="text-slate-800 font-medium leading-relaxed"
          />
        </div>

        {/* Causes */}
        {causesToShow.length > 0 && (
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <span className="text-[10px] font-bold text-violet-600 uppercase tracking-wider">
                Nguyên nhân
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              {causesToShow.map((cause, i) => (
                <span
                  key={i}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-violet-50 border border-violet-200 text-[11px] text-violet-800 font-medium leading-snug"
                >
                  {cause}
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Trends + Anomalies */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {insight.trends && insight.trends.length > 0 && (
            <div className="rounded-lg border border-emerald-100 bg-emerald-50/50 p-3.5">
              <div className="flex items-center gap-1.5 mb-2.5">
                <TrendingUp className="h-3.5 w-3.5 text-emerald-600" />
                <h3 className="text-[10px] font-bold text-emerald-700 uppercase tracking-wider">
                  Xu hướng
                </h3>
              </div>
              <ul className="space-y-1.5 text-xs text-slate-700">
                {insight.trends.map((t, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="flex-none mt-1 h-1 w-1 rounded-full bg-emerald-400" />
                    <span className="leading-relaxed">{t}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {insight.anomalies && insight.anomalies.length > 0 && (
            <div className="rounded-lg border border-amber-100 bg-amber-50/50 p-3.5">
              <div className="flex items-center gap-1.5 mb-2.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                <h3 className="text-[10px] font-bold text-amber-700 uppercase tracking-wider">
                  Bất thường
                </h3>
              </div>
              <ul className="space-y-1.5 text-xs text-slate-700">
                {insight.anomalies.map((t, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="flex-none mt-1 h-1 w-1 rounded-full bg-amber-400" />
                    <span className="leading-relaxed">{t}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        {/* Data sources */}
        {(insight.data_sources || []).length > 0 && (
          <div className="pt-3 border-t border-line-soft">
            <div className="flex items-center gap-1.5 mb-2">
              <Database className="h-3 w-3 text-slate-400" />
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                Nguồn dữ liệu
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto pr-1">
              {(insight.data_sources || []).map((source, i) => (
                <span
                  key={i}
                  title={source}
                  className="px-2 py-1 bg-slate-100 text-[10px] rounded border border-slate-200 text-slate-600 font-mono leading-tight"
                >
                  {source}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
