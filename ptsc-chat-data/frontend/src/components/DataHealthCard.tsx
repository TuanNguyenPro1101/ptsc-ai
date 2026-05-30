import { useState, useEffect } from 'react';
import { runDataQualityAgent, exportArtifactAsHtml } from '../api';
import type { DataHealthResult } from '../types';

interface Props {
  /** Auto-trigger on mount (used after Excel import). */
  autoRun?: boolean;
  /** Callback when result is available (to show in Artifacts). */
  onResult?: (result: DataHealthResult) => void;
}

export function DataHealthCard({ autoRun = false, onResult }: Props) {
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<DataHealthResult | null>(null);
  const [error, setError] = useState('');
  const [showDetails, setShowDetails] = useState(false);

  const run = async () => {
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const data = await runDataQualityAgent();
      setResult(data);
      onResult?.(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không quét được. Vui lòng thử lại.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (autoRun) { run(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="border border-slate-200 rounded-xl p-4 bg-white space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-800">🩺 Sức khỏe dữ liệu</h3>
        {!loading && !result && (
          <button
            onClick={run}
            disabled={loading}
            className="px-3 py-1.5 text-xs font-medium bg-emerald-600 text-white rounded-md hover:bg-emerald-700 disabled:opacity-50 transition-colors"
          >
            Kiểm tra
          </button>
        )}
      </div>

      {loading && (
        <div className="space-y-2">
          <div className="h-3 w-2/3 bg-slate-100 rounded animate-pulse" />
          <div className="h-3 w-1/2 bg-slate-100 rounded animate-pulse" />
          <p className="text-xs text-slate-400 mt-1">Đang quét dữ liệu...</p>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={run} className="text-xs underline ml-2">Thử lại</button>
        </div>
      )}

      {result && (
        <div className="space-y-2">
          <p className="text-sm text-slate-700">{result.summary || 'Quét hoàn tất.'}</p>

          {result.findings && Object.keys(result.findings).length > 0 && (
            <div className="text-xs">
              <button
                onClick={() => setShowDetails((v) => !v)}
                className="text-slate-500 underline hover:text-slate-700"
              >
                {showDetails ? 'Ẩn chi tiết' : `Xem chi tiết (${Object.keys(result.findings).length} mục)`}
              </button>
              {showDetails && (
                <div className="mt-2 text-slate-600 bg-slate-50 border border-slate-100 rounded-lg p-2 space-y-1">
                  {Object.entries(result.findings).map(([key, val]) => (
                    <div key={key}>
                      <span className="font-medium">{key}:</span>{' '}
                      <span>{typeof val === 'object' ? JSON.stringify(val) : String(val)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="flex gap-2 pt-1">
            <button
              onClick={() => {
                if (result.artifact_id) {
                  exportArtifactAsHtml(result.artifact_id).catch(() => {});
                } else {
                  // Fallback: build HTML matching BE export_artifact_html format
                  const findingsHtml = result.findings && Object.keys(result.findings).length
                    ? `<h2>Findings</h2><ul>${Object.entries(result.findings).map(([k, v]) => `<li><strong>${k}:</strong> ${typeof v === 'object' ? JSON.stringify(v) : String(v)}</li>`).join('')}</ul>`
                    : '';
                  const html = `<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8">
  <title>Sức khỏe dữ liệu</title>
  <style>
    body{font-family:'Segoe UI',Tahoma,sans-serif;max-width:800px;margin:40px auto;padding:20px;color:#333}
    h1{color:#1a56db;border-bottom:2px solid #1a56db;padding-bottom:8px}
    h2{color:#374151;margin-top:24px}
    .meta{color:#6b7280;font-size:.9em;margin-bottom:24px}
    .meta span{margin-right:16px}
    ul{line-height:1.8}
    .badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:.8em;font-weight:600;background:#d1fae5;color:#065f46}
  </style>
</head>
<body>
  <h1>Sức khỏe dữ liệu</h1>
  <div class="meta">
    <span class="badge">data_health</span>
    <span>Created: ${new Date().toLocaleDateString('vi-VN')}</span>
    <span>By: ORCA</span>
  </div>
  ${result.summary ? `<p><strong>Summary:</strong> ${result.summary}</p>` : ''}
  ${findingsHtml}
  <hr>
  <p style="font-size:.8em;color:#9ca3af">Generated by ORCA AI Platform</p>
</body>
</html>`;
                  const blob = new Blob([html], { type: 'text/html' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer';
                  document.body.appendChild(a); a.click(); document.body.removeChild(a);
                  setTimeout(() => URL.revokeObjectURL(url), 10_000);
                }
              }}
              className="px-3 py-1.5 text-xs font-medium bg-slate-800 text-white rounded-md hover:bg-slate-700 transition-colors"
            >
              Xuất PDF
            </button>
            <button
              onClick={run}
              className="px-3 py-1.5 text-xs font-medium border border-slate-300 text-slate-600 rounded-md hover:bg-slate-50 transition-colors"
            >
              Quét lại
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
