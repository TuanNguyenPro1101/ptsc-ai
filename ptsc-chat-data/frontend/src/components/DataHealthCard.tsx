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
  const detailedFindings = result && Array.isArray(result.content?.detailed_findings)
    ? (result.content.detailed_findings as Array<Record<string, any>>)
    : [];
  const recommendedActions = result && Array.isArray(result.content?.recommended_actions)
    ? (result.content.recommended_actions as unknown[])
    : [];
  const impactedQuestions = result && Array.isArray(result.content?.impacted_questions)
    ? (result.content.impacted_questions as unknown[])
    : [];
  const skippedChecks = result && Array.isArray(result.content?.skipped_checks)
    ? (result.content.skipped_checks as Array<Record<string, unknown>>)
    : [];
  const healthScore = typeof result?.content?.health_score === 'number'
    ? result.content.health_score
    : null;
  const readinessLabel = typeof result?.content?.readiness_label === 'string'
    ? result.content.readiness_label
    : '';
  const readinessStatus = String(result?.content?.readiness_status || '');
  const scoreTone = readinessStatus === 'needs_fix'
    ? 'border-rose-200 bg-rose-50 text-rose-800'
    : readinessStatus === 'insufficient_data'
      ? 'border-slate-200 bg-slate-100 text-slate-700'
    : readinessStatus === 'usable_with_warnings'
      ? 'border-amber-200 bg-amber-50 text-amber-900'
      : 'border-emerald-200 bg-emerald-50 text-emerald-800';

  return (
    <div className="border border-slate-200 rounded-xl p-4 bg-white space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-800">Sức khỏe dữ liệu</h3>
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
        <div className="space-y-3">
          <div className={`grid grid-cols-[88px,minmax(0,1fr)] items-center gap-3 rounded-lg border px-3 py-3 ${scoreTone}`}>
            <div>
              <p className="text-[10px] font-bold uppercase tracking-[0.14em] opacity-75">Score</p>
              <p className="mt-1 text-2xl font-bold">{healthScore ?? '—'}</p>
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold">{readinessLabel || 'Đã quét dữ liệu'}</p>
              <p className="mt-1 text-xs leading-relaxed opacity-85">
                {String(result.content?.checks_run ?? 0)} checks · {String(result.content?.issues_found ?? findings.length)} vấn đề
              </p>
              {skippedChecks.length > 0 && (
                <p className="mt-1 text-xs leading-relaxed opacity-80">
                  {skippedChecks.length} kiểm tra chưa chạy được do thiếu bảng/cột.
                </p>
              )}
            </div>
          </div>
          <p className="text-sm text-slate-700">{result.summary || 'Quét hoàn tất.'}</p>

          {skippedChecks.length > 0 && (
            <div className="rounded-lg border border-amber-100 bg-amber-50 p-3">
              <p className="text-xs font-semibold text-amber-900">Coverage gap</p>
              <ul className="mt-2 space-y-1 text-xs text-amber-800">
                {skippedChecks.slice(0, 3).map((item, index) => (
                  <li key={index}>• {String(item.reason_vi || item.reason || '')}</li>
                ))}
              </ul>
            </div>
          )}

          {impactedQuestions.length > 0 && (
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <p className="text-xs font-semibold text-slate-700">KPI/câu hỏi có thể bị ảnh hưởng</p>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {impactedQuestions.map((item, index) => (
                  <li key={index}>• {String(item)}</li>
                ))}
              </ul>
            </div>
          )}

          {findings.length > 0 && (
            <div className="text-xs">
              <button
                onClick={() => setShowDetails((v) => !v)}
                className="text-slate-500 underline hover:text-slate-700"
              >
                {showDetails ? 'Ẩn chi tiết' : `Xem chi tiết (${findings.length} mục)`}
              </button>
              {showDetails && (
                <ul className="mt-2 space-y-2">
                  {(detailedFindings.length > 0 ? detailedFindings : findings).map((f, i) => {
                    const record = f && typeof f === 'object' ? f as Record<string, unknown> : null;
                    return (
                      <li key={i} className="rounded-lg border border-slate-100 bg-slate-50 p-2 text-slate-700">
                        {record ? (
                          <>
                            <p className="font-semibold">{String(record.message_vi || record.message || '')}</p>
                            {record.suggested_fix_vi && <p className="mt-1 text-slate-500">Gợi ý: {String(record.suggested_fix_vi)}</p>}
                          </>
                        ) : String(f)}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}

          {recommendedActions.length > 0 && (
            <div className="rounded-lg border border-cyan-100 bg-cyan-50 p-3">
              <p className="text-xs font-semibold text-cyan-900">Hành động đề xuất</p>
              <ul className="mt-2 space-y-1 text-xs text-cyan-800">
                {recommendedActions.slice(0, 3).map((item, index) => (
                  <li key={index}>• {String(item)}</li>
                ))}
              </ul>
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
