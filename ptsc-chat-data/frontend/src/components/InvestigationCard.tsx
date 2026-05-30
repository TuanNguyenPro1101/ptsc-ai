import { useState, useEffect } from 'react';
import { runInvestigationAgent, exportArtifactAsHtml } from '../api';
import type { InvestigationResult } from '../types';

interface Props {
  /** Pre-filled metric from the analytics result plan/question. */
  defaultMetric?: string;
  /** Pre-filled period from the analytics result plan/question. */
  defaultPeriod?: string;
}

export function InvestigationCard({ defaultMetric, defaultPeriod }: Props) {
  const [metric, setMetric] = useState(defaultMetric || '');
  const [period, setPeriod] = useState(defaultPeriod || '');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<InvestigationResult | null>(null);
  const [error, setError] = useState('');
  const showForm = !defaultMetric || !defaultPeriod;
  const [toastVisible, setToastVisible] = useState(false);

  const run = async () => {
    if (!metric.trim() || !period.trim()) return;
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const data = await runInvestigationAgent({ metric: metric.trim(), period: period.trim() });
      if (data.error) {
        setError(data.error);
      } else {
        setResult(data);
        setToastVisible(true);
        setTimeout(() => setToastVisible(false), 3000);
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : '';
      if (msg.includes('404') || msg.includes('Not Found')) {
        setError('Chưa đủ dữ liệu để điều tra kỳ này.');
      } else {
        setError(msg || 'Không thể chạy điều tra. Vui lòng thử lại.');
      }
    } finally {
      setLoading(false);
    }
  };

  // Auto-run when both metric and period are pre-filled
  useEffect(() => {
    if (defaultMetric && defaultPeriod) { run(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="border border-slate-200 rounded-xl p-4 bg-white space-y-3 relative">
      {toastVisible && (
        <div className="absolute top-2 right-2 px-3 py-1.5 text-xs bg-emerald-600 text-white rounded-lg shadow animate-fade-in">
          Đã lưu vào Báo cáo
        </div>
      )}

      <h3 className="text-sm font-semibold text-slate-800">🔍 Điều tra nguyên nhân</h3>

      {showForm && (
        <div className="flex gap-2 items-end flex-wrap">
          <div className="flex-1 min-w-[120px]">
            <label className="text-[11px] text-slate-500 block mb-0.5">Chỉ số</label>
            <input
              value={metric}
              onChange={(e) => setMetric(e.target.value)}
              placeholder="vd: revenue"
              className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-cyan-300"
            />
          </div>
          <div className="flex-1 min-w-[120px]">
            <label className="text-[11px] text-slate-500 block mb-0.5">Kỳ so sánh</label>
            <input
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              placeholder="vd: Q1 2024"
              className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-cyan-300"
            />
          </div>
          <button
            onClick={run}
            disabled={loading || !metric.trim() || !period.trim()}
            className="px-3 py-1.5 text-sm font-medium bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50 transition-colors"
          >
            Chạy
          </button>
        </div>
      )}

      {loading && (
        <div className="space-y-2">
          <div className="h-4 w-3/4 bg-slate-100 rounded animate-pulse" />
          <div className="h-4 w-1/2 bg-slate-100 rounded animate-pulse" />
          <div className="h-4 w-2/3 bg-slate-100 rounded animate-pulse" />
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={run} className="text-xs underline ml-2">Thử lại</button>
        </div>
      )}

      {result && (
        <div className="space-y-3">
          {result.narrative && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Phát hiện</h4>
              <p className="text-sm text-slate-700 leading-relaxed">{result.narrative}</p>
            </div>
          )}

          {result.top_contributors && result.top_contributors.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Top nguyên nhân</h4>
              <ul className="text-xs space-y-1">
                {result.top_contributors.map((c, i) => (
                  <li key={i} className="bg-slate-50 border border-slate-100 rounded p-1.5">
                    {JSON.stringify(c)}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {result.rag_evidence && result.rag_evidence.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Bằng chứng</h4>
              <ul className="text-xs space-y-1">
                {result.rag_evidence.map((e, i) => (
                  <li key={i} className="text-slate-600">{String(e.citation || e.content || JSON.stringify(e))}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex gap-2 pt-1">
            <button
              onClick={() => {
                if (result.artifact_id) {
                  exportArtifactAsHtml(result.artifact_id).catch(() => {});
                  return;
                }
                // Fallback: build HTML matching BE export_artifact_html format
                const findings = result.top_contributors?.map((c: Record<string, unknown>) =>
                  `${String(c.name || c.dimension || '')}: ${String(c.value ?? '')}${c.delta != null ? ` (${String(c.delta)})` : ''}`
                ) || [];
                const findingsHtml = findings.length
                  ? `<h2>Findings</h2><ul>${findings.map((f: string) => `<li>${f}</li>`).join('')}</ul>`
                  : '';
                const narrativeHtml = result.narrative
                  ? `<h2>Analysis</h2><p>${result.narrative}</p>`
                  : '';
                const varianceHtml = result.variance != null
                  ? `<h2>Variance</h2><p>${result.variance}</p>`
                  : '';
                const html = `<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8">
  <title>${result.title || 'Điều tra nguyên nhân'}</title>
  <style>
    body{font-family:'Segoe UI',Tahoma,sans-serif;max-width:800px;margin:40px auto;padding:20px;color:#333}
    h1{color:#1a56db;border-bottom:2px solid #1a56db;padding-bottom:8px}
    h2{color:#374151;margin-top:24px}
    .meta{color:#6b7280;font-size:.9em;margin-bottom:24px}
    .meta span{margin-right:16px}
    ul{line-height:1.8}
    .badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:.8em;font-weight:600;background:#dbeafe;color:#1e40af}
  </style>
</head>
<body>
  <h1>${result.title || 'Điều tra nguyên nhân'}</h1>
  <div class="meta">
    <span class="badge">investigation</span>
    <span>Created: ${new Date().toLocaleDateString('vi-VN')}</span>
    <span>By: ORCA</span>
  </div>
  ${result.summary ? `<p><strong>Summary:</strong> ${result.summary}</p>` : ''}
  ${varianceHtml}${findingsHtml}${narrativeHtml}
  <hr>
  <p style="font-size:.8em;color:#9ca3af">Generated by ORCA AI Platform</p>
</body>
</html>`;
                const blob = new Blob([html], { type: 'text/html' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.target = '_blank';
                a.rel = 'noopener noreferrer';
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                setTimeout(() => URL.revokeObjectURL(url), 10_000);
              }}
              className="px-3 py-1.5 text-xs font-medium bg-slate-800 text-white rounded-md hover:bg-slate-700 transition-colors"
            >
              Xuất PDF
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
