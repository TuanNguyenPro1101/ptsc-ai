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
    link.download = 'ptsc-data.csv';
    link.click();
  };

  if (rows.length === 0) {
    return <div className="p-8 text-center text-gray-500">Không có dữ liệu để hiển thị.</div>;
  }

  return (
    <div className="flex flex-col h-full bg-white relative">
      <div className="flex-none p-3 border-b border-gray-200 flex flex-col gap-2 bg-gray-50 sm:flex-row sm:justify-between sm:items-center">
        <div className="space-y-1">
          <span className="block text-xs font-medium text-gray-500 uppercase tracking-wider">Tổng cộng {rows.length} dòng</span>
          <span className="block text-[11px] text-gray-400 sm:hidden">Vuốt ngang để xem thêm cột</span>
        </div>
        <button
          onClick={exportCsv}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-gray-600 hover:text-gray-900 transition-colors"
        >
          <Download className="w-3.5 h-3.5" /> CSV
        </button>
      </div>
      <div className="flex-1 overflow-auto">
        <table className="w-full text-left text-sm text-gray-600 min-w-max">
          <thead className="text-xs text-gray-700 bg-gray-50 sticky top-0 border-b border-gray-200 z-10 shadow-sm">
            <tr>
              {columns.map((col) => (
                <th
                  key={col}
                  className={`px-3 py-3 sm:px-4 font-semibold whitespace-nowrap ${col === firstColumn ? 'sm:sticky sm:left-0 sm:bg-gray-50 sm:z-20 sm:border-r sm:border-gray-200' : ''} ${isNumericColumn(col) ? 'text-right' : ''}`}
                >
                  {columnLabels?.[col] || col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {currentRows.map((row, i) => (
              <tr key={i} className="hover:bg-blue-50/50 transition-colors">
                {columns.map((col) => {
                  const val = row[col];
                  const numeric = typeof val === 'number';
                  const semantic = numeric
                    ? (Number(val) < 0 ? 'text-rose-600' : (/(profit|revenue|margin)/i.test(col) ? 'text-emerald-700' : 'text-slate-700'))
                    : 'text-slate-700';
                  return (
                    <td
                      key={col}
                      className={`px-3 py-2 sm:px-4 sm:py-2.5 whitespace-nowrap ${col === firstColumn ? 'sm:sticky sm:left-0 sm:bg-white sm:border-r sm:border-gray-100 sm:z-10' : ''} ${numeric ? 'text-right orca-tabular' : 'text-left'} ${semantic}`}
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
        <div className="flex-none p-3 border-t border-gray-200 flex justify-between items-center gap-3 bg-gray-50">
          <span className="text-xs text-gray-500">Trang {page + 1} / {totalPages}</span>
          <div className="flex gap-2">
            <button disabled={page === 0} onClick={() => setPage(p => p - 1)} className="p-1 rounded bg-white border border-gray-200 disabled:opacity-50 hover:bg-gray-50"><ChevronLeft className="w-4 h-4 text-gray-600"/></button>
            <button disabled={page === totalPages - 1} onClick={() => setPage(p => p + 1)} className="p-1 rounded bg-white border border-gray-200 disabled:opacity-50 hover:bg-gray-50"><ChevronRight className="w-4 h-4 text-gray-600"/></button>
          </div>
        </div>
      )}
    </div>
  );
}
