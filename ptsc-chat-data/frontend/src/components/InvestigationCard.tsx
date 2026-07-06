import { useState, useEffect } from 'react';
import { runInvestigationAgent, exportArtifactAsHtml } from '../api';
import type { InvestigationResult } from '../types';

interface Props {
  /** Pre-filled metric from the analytics result plan/question. */
  defaultMetric?: string;
  /** Pre-filled period from the analytics result plan/question. */
  defaultPeriod?: string;
  /** Honest-state gate: keep the selector visible but never auto-run. */
  autoRunBlockedMessage?: string | null;
}

function prettifyDimension(value: string): string {
  const normalized = String(value || '').trim();
  if (!normalized) return 'Chiều phân tích';
  if (normalized === 'machine_name') return 'Máy';
  if (normalized === 'production_line') return 'Dây chuyền';
  if (normalized === 'product_name') return 'Sản phẩm';
  if (normalized === 'customer_name') return 'Khách hàng';
  if (normalized === 'channel') return 'Kênh';
  if (normalized === 'shift') return 'Ca';
  return normalized.replace(/_/g, ' ');
}

function formatMetricValue(metric: string, value: unknown): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—';
  const normalized = String(metric || '').toLowerCase();
  if (/(revenue|cost|profit|amount|value|cogs)/i.test(normalized)) {
    return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 0 })} đ`;
  }
  if (/(oee|rate|ratio|margin|pct|occupancy|yield|defect)/i.test(normalized)) {
    const percentValue = Math.abs(value) <= 1.5 ? value * 100 : value;
    return `${percentValue.toLocaleString('vi-VN', { maximumFractionDigits: 2 })}%`;
  }
  if (/(day|days|outstanding)/i.test(normalized)) {
    return `${value.toLocaleString('vi-VN', { maximumFractionDigits: 1 })} ngày`;
  }
  return value.toLocaleString('vi-VN', { maximumFractionDigits: 2 });
}

function formatSignedMetricValue(metric: string, value: unknown): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '—';
  const sign = value > 0 ? '+' : '';
  return `${sign}${formatMetricValue(metric, value)}`;
}

export function InvestigationCard({ defaultMetric, defaultPeriod, autoRunBlockedMessage }: Props) {
  const [metric, setMetric] = useState(defaultMetric || '');
  const [period, setPeriod] = useState(defaultPeriod || '');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<InvestigationResult | null>(null);
  const [error, setError] = useState('');
  const showForm = Boolean(autoRunBlockedMessage) || !defaultMetric || !defaultPeriod;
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
        const detail = msg.replace(/^404[:\s-]*/i, '').trim();
        setError(!detail || /^api 404$/i.test(detail) ? 'Chưa đủ dữ liệu để điều tra kỳ này.' : detail);
      } else {
        setError(msg || 'Không thể chạy điều tra. Vui lòng thử lại.');
      }
    } finally {
      setLoading(false);
    }
  };

  // Auto-run when both metric and period are pre-filled
  useEffect(() => {
    if (!autoRunBlockedMessage && defaultMetric && defaultPeriod) { run(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRunBlockedMessage, defaultMetric, defaultPeriod]);

  // Derive display fields from the artifact to_dict() shape.
  const narrative = result ? String(result.content?.narrative ?? result.summary ?? '') : '';
  const contributors = result && Array.isArray(result.content?.contributors)
    ? (result.content.contributors as Array<Record<string, unknown>>)
    : [];
  const recommendations = result && Array.isArray(result.content?.recommendations)
    ? (result.content.recommendations as string[])
    : [];
  const ragEvidence = result ? (result.evidence ?? []).filter((e) => e.source_type === 'rag') : [];

  return (
    <div className="border border-slate-200 rounded-xl p-4 bg-white space-y-3 relative">
      {toastVisible && (
        <div className="absolute top-2 right-2 px-3 py-1.5 text-xs bg-emerald-600 text-white rounded-lg shadow animate-fade-in">
          Đã lưu vào Báo cáo
        </div>
      )}

      <h3 className="text-sm font-semibold text-slate-800">🔍 Điều tra biến động</h3>
      <p className="text-xs text-slate-500">Phân tích biến động theo kỳ kèm bằng chứng — không phải kết luận nguyên nhân tự động.</p>

      {autoRunBlockedMessage && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
          {autoRunBlockedMessage}
        </div>
      )}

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
          {narrative && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Phát hiện</h4>
              <p className="text-sm text-slate-700 leading-relaxed">{narrative}</p>
            </div>
          )}

          {contributors.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Top nguyên nhân</h4>
              <ul className="space-y-2 text-xs">
                {contributors.map((c, i) => (
                  <li key={i} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-slate-700">
                    <div className="flex items-center justify-between gap-3">
                      <span className="font-medium text-slate-800">
                        {prettifyDimension(String(c.dimension || ''))}
                        {c.value ? ` · ${String(c.value)}` : ''}
                      </span>
                      <span className="font-semibold text-slate-900">
                        {formatSignedMetricValue(metric, c.change)}
                      </span>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
                      <span>Hiện tại: {formatMetricValue(metric, c.current)}</span>
                      <span>Kỳ trước: {formatMetricValue(metric, c.previous)}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {contributors.length === 0 && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              Chưa có phân rã contributor khả dụng cho kỳ điều tra này.
            </div>
          )}

          {recommendations.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Gợi ý tiếp theo</h4>
              <ul className="space-y-1 text-xs text-slate-700">
                {recommendations.map((item, i) => (
                  <li key={`${item}-${i}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
                    {item}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {ragEvidence.length > 0 && (
            <div>
              <h4 className="text-xs font-medium text-slate-600 mb-1">Bằng chứng</h4>
              <ul className="text-xs space-y-1">
                {ragEvidence.map((e, i) => (
                  <li key={i} className="text-slate-600">{String(e.citation || e.source_ref || '')}</li>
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
          </div>
        </div>
      )}
    </div>
  );
}
