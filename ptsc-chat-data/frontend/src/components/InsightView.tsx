import { InsightResponse } from '../types';
import { HelpCircle } from 'lucide-react';
import { MarkdownLite } from './MarkdownLite';

function ConfidenceBadge({ confidence }: { confidence: number }) {
  const pct = Math.round(confidence * 100);

  if (pct >= 90) {
    return (
      <span className="text-[10px] font-bold text-emerald-600 px-1.5 py-0.5 bg-emerald-50 border border-emerald-200 rounded">
        Tin cậy cao
      </span>
    );
  }
  if (pct >= 70) {
    return (
      <span className="text-[10px] font-semibold text-slate-500 px-1.5 py-0.5 bg-slate-100 border border-slate-200 rounded">
        Đáng tin cậy
      </span>
    );
  }
  if (pct >= 50) {
    return (
      <span className="text-[10px] font-bold text-amber-600 px-1.5 py-0.5 bg-amber-50 border border-amber-200 rounded">
        Cần kiểm tra
      </span>
    );
  }
  return null;
}

export function InsightView({ insight }: { insight: InsightResponse }) {
  const causesToShow = (insight.causes || []).filter(Boolean).slice(0, 3);

  return (
    <div className="bg-white flex-1 p-5 rounded-lg border border-slate-200 overflow-hidden">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-bold text-slate-700">Phân tích Thông minh</h2>
        <ConfidenceBadge confidence={insight.confidence} />
      </div>

      <div className="space-y-4 text-sm">
        <div className="p-3 bg-indigo-50 border-l-4 border-indigo-500 rounded-r">
          <MarkdownLite text={insight.summary} className="text-indigo-900 font-medium leading-relaxed" />
        </div>

        {causesToShow.length > 0 && (
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <HelpCircle className="h-3.5 w-3.5 text-violet-500" />
              <span className="text-[11px] font-bold text-violet-600 uppercase tracking-wide">Vì sao?</span>
            </div>
            <div className="flex flex-wrap gap-2">
              {causesToShow.map((cause, i) => (
                <span
                  key={i}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm bg-violet-50 border border-violet-200 text-[11px] text-violet-800 font-medium leading-snug"
                >
                  {cause}
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {insight.trends && insight.trends.length > 0 && (
            <div>
              <h3 className="text-[11px] font-bold text-slate-400 uppercase mb-2">📈 Xu hướng</h3>
              <ul className="space-y-1.5 text-xs text-slate-600">
                {insight.trends.map((t, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="flex-none mt-px text-slate-300">•</span>
                    <span>{t}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {insight.anomalies && insight.anomalies.length > 0 && (
            <div>
              <h3 className="text-[11px] font-bold text-slate-400 uppercase mb-2">⚠️ Bất thường</h3>
              <ul className="space-y-1.5 text-xs text-slate-600">
                {insight.anomalies.map((t, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="flex-none mt-px text-slate-300">•</span>
                    <span>{t}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        {(insight.data_sources || []).length > 0 && (
          <div className="mt-4 pt-4 border-t border-slate-100">
            <span className="text-[11px] font-bold text-slate-400 uppercase">Nguồn dữ liệu:</span>
            <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2 max-h-32 overflow-y-auto pr-1">
              {(insight.data_sources || []).map((source, i) => (
                <span
                  key={i}
                  title={source}
                  className="px-2 py-1.5 bg-slate-100 text-[10px] rounded border border-slate-200 text-slate-600 font-mono leading-tight break-all"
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
