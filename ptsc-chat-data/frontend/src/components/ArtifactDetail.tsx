import { useState } from 'react';
import type { ArtifactDetail } from '../types';

interface Props {
  artifact: ArtifactDetail;
  onBack: () => void;
  onExport: () => void;
  onArchive: () => void;
}

export function ArtifactDetailView({ artifact, onBack, onExport, onArchive }: Props) {
  const [showLineage, setShowLineage] = useState(false);
  const content = artifact.content || {};
  const detailedFindings = Array.isArray(content.detailed_findings)
    ? (content.detailed_findings as Array<Record<string, any>>)
    : [];
  const recommendedActions = Array.isArray(content.recommended_actions)
    ? (content.recommended_actions as unknown[])
    : [];
  const impactedQuestions = Array.isArray(content.impacted_questions)
    ? (content.impacted_questions as unknown[])
    : [];
  const skippedChecks = Array.isArray(content.skipped_checks)
    ? (content.skipped_checks as Array<Record<string, any>>)
    : [];

  const typeLabel =
    artifact.type === 'data_health'
      ? 'Sức khỏe dữ liệu'
      : artifact.type === 'web_fusion'
        ? 'Nguồn web'
      : artifact.type === 'import_plan'
        ? 'Kế hoạch import'
        : artifact.type === 'pmo_meeting_brief'
          ? 'Báo cáo giao ban'
          : 'Điều tra';

  const typeTone =
    artifact.type === 'data_health'
      ? 'bg-emerald-100 text-emerald-800'
      : artifact.type === 'web_fusion'
        ? 'bg-violet-100 text-violet-800'
      : artifact.type === 'import_plan'
        ? 'bg-amber-100 text-amber-800'
        : artifact.type === 'pmo_meeting_brief'
          ? 'bg-sky-100 text-sky-800'
          : 'bg-blue-100 text-blue-800';

  return (
    <div className="p-4 max-w-4xl mx-auto space-y-4">
      <div className="flex items-center gap-3">
        <button
          onClick={onBack}
          className="text-sm text-slate-500 hover:text-slate-700 transition-colors"
          aria-label="Quay lại danh sách"
        >
          ← Quay lại
        </button>
      </div>

      <div className="border border-slate-200 rounded-xl p-5 bg-white space-y-4">
        <div className="flex items-start justify-between">
          <div>
            <span
              className={`inline-block px-2 py-0.5 text-[11px] font-medium rounded ${typeTone}`}
            >
              {typeLabel}
            </span>
            <h2 className="mt-2 text-lg font-semibold text-slate-900">{artifact.title}</h2>
            {artifact.summary && (
              <p className="mt-1 text-sm text-slate-600">{artifact.summary}</p>
            )}
            <p className="mt-1 text-[11px] text-slate-400">
              {new Date(artifact.created_at).toLocaleDateString('vi-VN')} · {artifact.created_by || 'ORCA'}
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={onExport}
              className="px-3 py-1.5 text-xs font-medium bg-slate-800 text-white rounded-md hover:bg-slate-700 transition-colors"
            >
              Xuất PDF
            </button>
            {artifact.status !== 'archived' && (
              <button
                onClick={onArchive}
                className="px-3 py-1.5 text-xs font-medium border border-slate-300 text-slate-600 rounded-md hover:bg-slate-50 transition-colors"
              >
                Lưu trữ
              </button>
            )}
          </div>
        </div>

        {/* Content */}
        {artifact.type === 'data_health' && Object.keys(content).length > 0 ? (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Score</p>
                <p className="mt-1 text-2xl font-bold text-slate-900">{String(content.health_score ?? '—')}</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 sm:col-span-2">
                <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Readiness</p>
                <p className="mt-1 text-sm font-semibold text-slate-900">{String(content.readiness_label || 'Đã quét dữ liệu')}</p>
                <p className="mt-1 text-xs text-slate-500">
                  {String(content.checks_run ?? 0)} checks · {String(content.issues_found ?? 0)} vấn đề
                </p>
                {skippedChecks.length > 0 && (
                  <p className="mt-1 text-xs text-slate-500">
                    {skippedChecks.length} kiểm tra chưa chạy được do thiếu bảng/cột.
                  </p>
                )}
              </div>
            </div>

            {skippedChecks.length > 0 && (
              <div className="rounded-xl border border-amber-100 bg-amber-50 p-4">
                <h3 className="text-sm font-semibold text-amber-900">Coverage gap</h3>
                <ul className="mt-2 space-y-1 text-sm text-amber-800">
                  {skippedChecks.map((item, index) => <li key={index}>• {String(item.reason_vi || item.reason || '')}</li>)}
                </ul>
              </div>
            )}

            {impactedQuestions.length > 0 && (
              <div className="rounded-xl border border-amber-100 bg-amber-50 p-4">
                <h3 className="text-sm font-semibold text-amber-900">KPI/câu hỏi có thể bị ảnh hưởng</h3>
                <ul className="mt-2 space-y-1 text-sm text-amber-800">
                  {impactedQuestions.map((item, index) => <li key={index}>• {String(item)}</li>)}
                </ul>
              </div>
            )}

            {detailedFindings.length > 0 && (
              <div>
                <h3 className="text-sm font-medium text-slate-700 mb-2">Vấn đề phát hiện</h3>
                <div className="space-y-2">
                  {detailedFindings.map((finding, index) => (
                    <div key={index} className="rounded-xl border border-slate-100 bg-slate-50 p-3">
                      <div className="flex items-start justify-between gap-3">
                        <p className="text-sm font-semibold text-slate-800">{String(finding.message_vi || finding.message || '')}</p>
                        <span className={`shrink-0 rounded-full px-2 py-1 text-[11px] font-semibold ${
                          finding.severity === 'critical' ? 'bg-rose-100 text-rose-800' : 'bg-amber-100 text-amber-800'
                        }`}>
                          {String(finding.severity_label_vi || finding.severity || '')}
                        </span>
                      </div>
                      {finding.suggested_fix_vi && (
                        <p className="mt-2 text-xs text-slate-600">Gợi ý: {String(finding.suggested_fix_vi)}</p>
                      )}
                      {finding.impact_vi && (
                        <p className="mt-1 text-xs text-slate-500">Ảnh hưởng: {String(finding.impact_vi)}</p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {recommendedActions.length > 0 && (
              <div className="rounded-xl border border-cyan-100 bg-cyan-50 p-4">
                <h3 className="text-sm font-semibold text-cyan-900">Hành động đề xuất</h3>
                <ul className="mt-2 space-y-1 text-sm text-cyan-800">
                  {recommendedActions.map((item, index) => <li key={index}>• {String(item)}</li>)}
                </ul>
              </div>
            )}
          </div>
        ) : artifact.content && Object.keys(artifact.content).length > 0 && (
          <div>
            <h3 className="text-sm font-medium text-slate-700 mb-2">Nội dung</h3>
            <pre className="text-xs bg-slate-50 border border-slate-100 p-3 rounded-lg overflow-x-auto whitespace-pre-wrap">
              {JSON.stringify(artifact.content, null, 2)}
            </pre>
          </div>
        )}

        {/* Evidence */}
        {artifact.evidence && artifact.evidence.length > 0 && (
          <div>
            <h3 className="text-sm font-medium text-slate-700 mb-2">Bằng chứng</h3>
            <ul className="space-y-2">
              {artifact.evidence.map((e, i) => (
                <li key={i} className="flex items-start gap-2 text-xs border border-slate-100 rounded-lg p-2 bg-slate-50">
                  <span
                    className={`inline-block px-1.5 py-0.5 rounded font-mono text-[10px] ${
                      e.source_type === 'sql'
                        ? 'bg-amber-100 text-amber-800'
                        : e.source_type === 'rag'
                        ? 'bg-purple-100 text-purple-800'
                        : 'bg-slate-200 text-slate-700'
                    }`}
                  >
                    {e.source_type}
                  </span>
                  <span className="flex-1 text-slate-700">{e.citation || e.source_ref}</span>
                  {e.confidence != null && (
                    <span className="text-slate-400">{Math.round(e.confidence * 100)}%</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Lineage (collapsible) */}
        {artifact.lineage && (
          <div>
            <button
              onClick={() => setShowLineage(!showLineage)}
              className="text-xs text-slate-500 hover:text-slate-700 transition-colors flex items-center gap-1"
            >
              <span>{showLineage ? '▾' : '▸'}</span>
              Chi tiết kỹ thuật (lineage)
            </button>
            {showLineage && (
              <div className="mt-2 text-xs bg-slate-50 border border-slate-100 p-3 rounded-lg grid grid-cols-2 gap-2">
                {Object.entries(artifact.lineage).map(([k, v]) => (
                  <div key={k}>
                    <span className="font-medium text-slate-600">{k}:</span>{' '}
                    <span className="text-slate-500">{v || '—'}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
