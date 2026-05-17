import { useState } from 'react';
import { Download, ChevronLeft, ChevronRight } from 'lucide-react';
import { MetricUnit } from '../types';

export function TableView({
  columns,
  rows,
  columnLabels,
  unitMetadata,
}: {
  columns: string[];
  rows: any[];
  columnLabels?: Record<string, string>;
  unitMetadata?: Record<string, MetricUnit>;
}) {
  const [page, setPage] = useState(0);
  const rowsPerPage = 20;
  const totalPages = Math.ceil(rows.length / rowsPerPage);
  const firstColumn = columns[0];

  const currentRows = rows.slice(page * rowsPerPage, (page + 1) * rowsPerPage);

  const isNumericColumn = (col: string) => rows.some((row) => typeof row[col] === 'number');

  const formatNumber = (value: number, maximumFractionDigits: number) =>
    value.toLocaleString('vi-VN', { maximumFractionDigits, minimumFractionDigits: value % 1 === 0 ? 0 : Math.min(2, maximumFractionDigits) });

  const formatValue = (col: string, val: any) => {
    if (val === null || val === undefined) return '-';
    const unit = unitMetadata?.[col];
    if (typeof val === 'number') {
      if (unit?.family === 'currency_vnd') {
        const scale = unit.scale || 1;
        const suffix = unit.unit || 'đồng';
        return `${formatNumber(val / scale, unit.precision ?? 2)} ${suffix}`;
      }
      if (unit?.family === 'ratio' || unit?.family === 'percentage') {
        const percentValue = unit.family === 'percentage' || unit.already_scaled ? val : (Math.abs(val) <= 1.5 ? val * 100 : val);
        return `${formatNumber(percentValue, unit.precision ?? 2)}%`;
      }
      if (val % 1 !== 0) return val.toLocaleString('vi-VN', { minimumFractionDigits: 2, maximumFractionDigits: 4 });
      return val.toLocaleString('vi-VN');
    }
    return String(val);
  };

  const exportCsv = () => {
    const header = columns.join(',');
    const csv = rows.map(r => columns.map(c => `"${String(r[c] || '').replace(/"/g, '""')}"`).join(',')).join('\n');
    const blob = new Blob([header + '\n' + csv], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'orca-data.csv';
    link.click();
  };

  if (rows.length === 0) {
    return <div className="p-8 text-center text-ink-soft">Không có dữ liệu để hiển thị.</div>;
  }

  return (
    <div className="flex flex-col h-full bg-paper relative">
      <div className="flex-none p-3 border-b border-line-soft flex flex-col gap-2 bg-paper-soft sm:flex-row sm:justify-between sm:items-center">
        <div className="space-y-1">
          <span className="block text-xs font-medium text-ink-soft uppercase tracking-wider">Tổng cộng {rows.length} dòng</span>
          <span className="block text-[11px] text-ink-faint sm:hidden">Vuốt ngang để xem thêm cột</span>
        </div>
        <button
          onClick={exportCsv}
          className="inline-flex items-center gap-1.5 rounded-md border border-line-soft bg-paper px-2.5 py-1 text-xs font-semibold text-ink-soft hover:text-ink transition-colors"
        >
          <Download className="w-3.5 h-3.5" /> CSV
        </button>
      </div>
      <div className="flex-1 overflow-auto">
        <table className="w-full text-left text-sm text-ink-mid min-w-max">
          <thead className="text-xs text-ink-mid bg-paper-soft sticky top-0 border-b border-line-soft z-10 shadow-sm">
            <tr>
              {columns.map((col) => (
                <th
                  key={col}
                  className={`px-3 py-3 sm:px-4 font-semibold whitespace-nowrap ${col === firstColumn ? 'sm:sticky sm:left-0 sm:bg-paper-soft sm:z-20 sm:border-r sm:border-line-soft' : ''} ${isNumericColumn(col) ? 'text-right' : ''}`}
                >
                  {columnLabels?.[col] || col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line-soft">
            {currentRows.map((row, i) => (
              <tr key={i} className="hover:bg-cyan-soft/25 transition-colors">
                {columns.map((col) => {
                  const val = row[col];
                  const numeric = typeof val === 'number';
                  const semantic = numeric
                    ? (Number(val) < 0 ? 'text-rose-600' : (/(profit|revenue|margin)/i.test(col) ? 'text-emerald' : 'text-ink-mid'))
                    : 'text-ink-mid';
                  return (
                    <td
                      key={col}
                      className={`px-3 py-2 sm:px-4 sm:py-2.5 whitespace-nowrap ${col === firstColumn ? 'sm:sticky sm:left-0 sm:bg-paper sm:border-r sm:border-line-soft sm:z-10' : ''} ${numeric ? 'text-right orca-tabular' : 'text-left'} ${semantic}`}
                    >
                      {formatValue(col, val)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {totalPages > 1 && (
        <div className="flex-none p-3 border-t border-line-soft flex justify-between items-center gap-3 bg-paper-soft">
          <span className="text-xs text-ink-soft">Trang {page + 1} / {totalPages}</span>
          <div className="flex gap-2">
            <button disabled={page === 0} onClick={() => setPage(p => p - 1)} className="p-1 rounded bg-paper border border-line-soft disabled:opacity-50 hover:bg-paper-soft"><ChevronLeft className="w-4 h-4 text-ink-soft"/></button>
            <button disabled={page === totalPages - 1} onClick={() => setPage(p => p + 1)} className="p-1 rounded bg-paper border border-line-soft disabled:opacity-50 hover:bg-paper-soft"><ChevronRight className="w-4 h-4 text-ink-soft"/></button>
          </div>
        </div>
      )}
    </div>
  );
}
