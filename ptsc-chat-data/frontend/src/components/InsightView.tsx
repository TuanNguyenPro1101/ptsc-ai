import { InsightResponse } from '../types';

export function InsightView({ insight }: { insight: InsightResponse }) {
  return (
    <div className="bg-white flex-1 p-5 rounded-lg border border-slate-200 overflow-hidden">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-bold text-slate-700">Phân tích Thông minh (Insights)</h2>
        <div className="flex items-center gap-2">
          <span className="text-[10px] text-slate-400">Độ tin cậy:</span>
          <span className="text-[10px] font-bold text-emerald-600 px-1.5 py-0.5 bg-emerald-50 rounded">
            {Math.round(insight.confidence * 100)}%
          </span>
        </div>
      </div>
      
      <div className="space-y-4 text-sm">
        <div className="p-3 bg-indigo-50 border-l-4 border-indigo-500 rounded-r">
          <p className="text-indigo-900 font-medium">
            {insight.summary}
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {insight.trends && insight.trends.length > 0 && (
            <div>
              <h3 className="text-[11px] font-bold text-slate-400 uppercase mb-2">📈 Xu hướng</h3>
              <ul className="space-y-1.5 text-xs text-slate-600">
                {insight.trends.map((t, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="flex-none">•</span>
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
                    <span className="flex-none">•</span>
                    <span>{t}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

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
      </div>
    </div>
  );
}
