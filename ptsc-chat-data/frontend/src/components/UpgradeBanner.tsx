import { useState } from 'react';
import { TrendingUp, X } from 'lucide-react';
import type { OrgUsageResponse } from '../types';

const DIMENSION_COPY: Record<string, { title: string; detail: (u: OrgUsageResponse) => string }> = {
  queries: {
    title: 'Bạn sắp đạt giới hạn queries tháng này',
    detail: u =>
      `Đã dùng ${u.usage.queries_this_month} / ${u.limits.monthly_query_limit} queries. Nâng cấp để không bị gián đoạn phân tích.`,
  },
  rag_docs: {
    title: 'Kho tài liệu RAG gần đầy',
    detail: u =>
      `Đã tải lên ${u.usage.rag_docs_uploaded} / ${u.limits.rag_doc_limit} tài liệu. Nâng cấp để tải thêm.`,
  },
  seats: {
    title: 'Số lượng thành viên gần đạt giới hạn',
    detail: u =>
      `Đang dùng ${u.usage.seats_used} / ${u.limits.seat_limit} seats. Nâng cấp để mời thêm thành viên.`,
  },
};

interface Props {
  usage: OrgUsageResponse;
  /** Opens the activation-key modal (upgrade path in the activation-key model). */
  onUpgrade?: () => void;
}

export function UpgradeBanner({ usage, onUpgrade }: Props) {
  const [dismissed, setDismissed] = useState(false);

  const dims = usage.near_limit_dimensions;
  if (dismissed || dims.length === 0) return null;

  // Show copy for the most critical dimension (first one that's near limit)
  const dim = dims[0];
  const copy = DIMENSION_COPY[dim] ?? {
    title: 'Bạn sắp đạt giới hạn gói hiện tại',
    detail: () => 'Nâng cấp gói để tiếp tục sử dụng đầy đủ tính năng.',
  };

  return (
    <div className="mx-4 my-1.5 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 flex items-start gap-3 print:hidden">
      <TrendingUp className="h-4 w-4 flex-none text-amber-600 mt-0.5" />
      <div className="flex-1 min-w-0">
        <p className="text-sm font-semibold text-amber-800">{copy.title}</p>
        <p className="text-xs text-amber-700 mt-0.5">{copy.detail(usage)}</p>
      </div>
      <div className="flex-none flex items-center gap-2">
        {onUpgrade && (
          <button
            type="button"
            onClick={onUpgrade}
            className="rounded-md bg-amber-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-amber-700 transition-colors whitespace-nowrap"
          >
            Nâng cấp ngay
          </button>
        )}
        <button
          type="button"
          onClick={() => setDismissed(true)}
          aria-label="Ẩn thông báo"
          className="opacity-50 hover:opacity-90 transition-opacity"
        >
          <X className="h-3.5 w-3.5 text-amber-700" />
        </button>
      </div>
    </div>
  );
}
