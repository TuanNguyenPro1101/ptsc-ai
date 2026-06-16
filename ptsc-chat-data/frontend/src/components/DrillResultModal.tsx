import { useEffect } from 'react';
import { ChartDrillResponse } from '../types';
import { ChartView } from './ChartView';
import { TableView } from './TableView';

const DRILL_DIMENSION_LABELS: Record<string, string> = {
  customer_name: 'khách hàng',
  customer_id: 'khách hàng',
  project_name: 'dự án',
  project_id: 'dự án',
  contract_name: 'hợp đồng',
  contract_id: 'hợp đồng',
  machine_name: 'máy',
  machine_code: 'máy',
  product_name: 'sản phẩm',
  sku: 'SKU',
  production_line: 'dây chuyền',
  business_unit: 'đơn vị kinh doanh',
  period: 'thời gian',
  month: 'tháng',
  run_day: 'ngày',
};

function drillDimensionLabel(response: ChartDrillResponse): string {
  const raw = String(response.lineage?.drill_dimension || '').trim();
  if (!raw) return 'đối tượng';
  return response.column_labels?.[raw] || DRILL_DIMENSION_LABELS[raw] || raw.replaceAll('_', ' ');
}

/** Infer cell format from the column name. Mirrors ChartView's inferMetricKind. */
function _inferKind(col: string): 'currency' | 'ratio' | 'count' | 'other' {
  const n = col.toLowerCase();
  if (/(revenue|profit|cost|value|billing|gap|billed|cogs|amount|commission|salary)/i.test(n)) return 'currency';
  if (/(oee|_rate|_pct|margin|utilization|yield_rate|availability|performance|quality_rate)/i.test(n)) return 'ratio';
  if (/(count|qty|quantity|units|orders|incident)/i.test(n)) return 'count';
  return 'other';
}

/** Format a drill table cell value for display. */
function formatDrillCell(col: string, value: unknown): string {
  if (value == null || value === '') return '—';
  const str = String(value);
  const num = Number(str.replace(/,/g, ''));
  if (isNaN(num)) return str;
  const kind = _inferKind(col);
  if (kind === 'currency') {
    const abs = Math.abs(num);
    if (abs >= 1e9) return `${(num / 1e9).toFixed(1)} tỷ`;
    if (abs >= 1e6) return `${(num / 1e6).toFixed(1)} tr`;
    return new Intl.NumberFormat('vi-VN').format(Math.round(num));
  }
  if (kind === 'ratio') {
    const pct = Math.abs(num) <= 1.5 ? num * 100 : num;
    return `${pct.toFixed(1)}%`;
  }
  if (kind === 'count') return new Intl.NumberFormat('vi-VN').format(Math.round(num));
  if (Number.isInteger(num)) return str;
  return num.toFixed(2);
}

function canRenderChart(response: ChartDrillResponse | null): boolean {
  const config = response?.charts?.[0];
  const yKeys = config?.y_keys || [];
  return yKeys.length > 0 && yKeys.every((key) => !!response?.unit_metadata?.[key]);
}

/**
 * C2 (Phase 2): renders the result of a pipeline-backed chart drill.
 * The number, SQL and lineage are all from a real guarded query — never a
 * client-side slice — so the drill stays inside the Trust Layer.
 */
export function DrillResultModal({
  response,
  loading = false,
  onClose,
}: {
  response: ChartDrillResponse | null;
  loading?: boolean;
  onClose: () => void;
}) {
  const primaryChart = response?.charts?.[0];
  const renderableChart = canRenderChart(response);
  const showRawTable = !!response?.rows?.length && (!primaryChart || renderableChart);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  if (!loading && !response) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="bg-white rounded-2xl shadow-xl max-w-3xl w-full max-h-[85vh] overflow-auto p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 mb-4">
          <h2 className="text-lg font-semibold text-ink">
            {loading ? 'Đang phân tích chi tiết…' : response?.drill_question}
          </h2>
          <button
            onClick={onClose}
            className="text-ink-soft hover:text-ink text-2xl leading-none"
            aria-label="Đóng"
          >
            ×
          </button>
        </div>

        {loading ? (
          <div className="py-12 text-center text-ink-soft text-sm">Đang truy vấn chi tiết…</div>
        ) : response?.abstained ? (
          <div className="py-8 text-center text-ink-soft text-sm">
            {response.abstain_message || 'Không đủ dữ liệu để trả lời chắc chắn ở mức chi tiết này.'}
          </div>
        ) : response ? (
          <>
            {primaryChart && renderableChart && (
              <div className="mb-4 h-72">
                <ChartView config={primaryChart} data={response.rows} columnLabels={response.column_labels} unitMetadata={response.unit_metadata} />
              </div>
            )}

            {primaryChart && !renderableChart && (
              <div className="mb-4 space-y-3">
                <p className="text-xs text-ink-soft">Không đủ thông tin định dạng — hiển thị bảng.</p>
                <div className="h-72 overflow-hidden rounded-xl border border-slate-100">
                  <TableView columns={response.columns} rows={response.rows} columnLabels={response.column_labels} unitMetadata={response.unit_metadata} />
                </div>
              </div>
            )}

            {showRawTable && (
              <div className="overflow-auto max-h-60 mb-4 border border-slate-100 rounded-xl">
                <table className="w-full text-sm">
                  <thead className="bg-slate-50 text-ink-soft">
                    <tr>
                      {response.columns.map((c) => (
                        <th key={c} className="px-3 py-2 text-left font-medium">
                          {response.column_labels?.[c] || c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {response.rows.slice(0, 50).map((row, i) => (
                      <tr key={i} className="border-t border-slate-50">
                        {response.columns.map((c) => (
                          <td key={c} className="px-3 py-2 text-ink">
                            {formatDrillCell(c, row[c])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="flex flex-wrap gap-2 mb-3 text-xs">
              <span className="px-2 py-1 rounded-lg bg-slate-100 text-ink-soft">
                {response.lineage?.date_from && response.lineage?.date_to
                  ? `${response.parent_metric_label || drillDimensionLabel(response)} · ${response.lineage.date_from} → ${response.lineage.date_to}`
                  : `Chi tiết theo ${drillDimensionLabel(response)}: ${response.lineage?.drill_value ?? '—'}`}
              </span>
              {response.ast_enforced && (
                <span className="px-2 py-1 rounded-lg bg-emerald-50 text-emerald-700">AST enforced</span>
              )}
              {response.self_verify_passed != null && (
                <span className="px-2 py-1 rounded-lg bg-slate-100 text-ink-soft">
                  Self-verify: {response.self_verify_passed ? 'đạt' : 'cảnh báo'}
                </span>
              )}
              {response.lineage?.artifact_id && (
                <span className="px-2 py-1 rounded-lg bg-slate-100 text-ink-faint">
                  Lineage: {response.lineage.artifact_id}
                </span>
              )}
            </div>

            {response.sql && (
              <details className="text-xs">
                <summary className="cursor-pointer text-ink-soft">SQL truy vấn</summary>
                <pre className="mt-2 p-3 bg-slate-900 text-slate-100 rounded-xl overflow-auto">{response.sql}</pre>
              </details>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
