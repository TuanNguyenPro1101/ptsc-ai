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

  // content.findings from the artifact to_dict() shape is a list of message strings.
  const findings = result && Array.isArray(result.content?.findings)
    ? (result.content.findings as unknown[])
    : [];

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

          {findings.length > 0 && (
            <div className="text-xs">
              <button
                onClick={() => setShowDetails((v) => !v)}
                className="text-slate-500 underline hover:text-slate-700"
              >
                {showDetails ? 'Ẩn chi tiết' : `Xem chi tiết (${findings.length} mục)`}
              </button>
              {showDetails && (
                <ul className="mt-2 text-slate-600 bg-slate-50 border border-slate-100 rounded-lg p-2 space-y-1 list-disc list-inside">
                  {findings.map((f, i) => (
                    <li key={i}>{typeof f === 'object' ? JSON.stringify(f) : String(f)}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div className="flex gap-2 pt-1">
            {/* Always export via the backend so this matches the Reports tab byte-for-byte. */}
            <button
              onClick={() => { void exportArtifactAsHtml(result.id).catch(() => {}); }}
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
