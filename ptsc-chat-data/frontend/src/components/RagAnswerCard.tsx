import { FileText, Quote } from 'lucide-react';
import type { RagSearchHit } from '../types';

interface RagAnswerCardProps {
  /** Original question — currently unused in render but kept on the props
   * surface so future iterations (e.g., highlighting query terms inside
   * snippets) don't have to thread it again. */
  question?: string;
  hits: RagSearchHit[];
  summary?: string;
}

const DOC_TYPE_LABEL: Record<string, string> = {
  contract: 'Hợp đồng',
  policy: 'Quy chế',
  regulation: 'Quy định',
  official_letter: 'Công văn',
  audit: 'Kiểm toán',
  document: 'Tài liệu',
};

function ScoreBadge({ score }: { score: number }) {
  const pct = Math.round(Math.max(0, Math.min(1, score)) * 100);
  const color =
    pct >= 80
      ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
      : pct >= 50
        ? 'text-slate-700 bg-slate-100 border-slate-200'
        : 'text-amber-700 bg-amber-50 border-amber-200';
  return (
    <span className={`text-[10px] font-semibold px-1.5 py-0.5 border rounded ${color}`}>
      {pct}% khớp
    </span>
  );
}

function HitItem({ hit, index }: { hit: RagSearchHit; index: number }) {
  const docTypeLabel = DOC_TYPE_LABEL[hit.doc_type] || 'Tài liệu';
  const locationParts: string[] = [];
  if (hit.page) locationParts.push(`trang ${hit.page}`);
  if (hit.section) locationParts.push(hit.section);
  const location = locationParts.join(' · ');

  return (
    <li className="border border-slate-200 rounded-lg p-3 bg-white shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2 min-w-0">
          <span className="text-xs font-bold text-slate-500 mt-0.5 select-none">
            [{index + 1}]
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs uppercase tracking-wide text-slate-500 font-medium">
                {docTypeLabel}
              </span>
              <span className="text-sm font-semibold text-slate-900 truncate">
                {hit.title}
              </span>
            </div>
            {location && (
              <div className="text-[11px] text-slate-500 mt-0.5">{location}</div>
            )}
          </div>
        </div>
        <ScoreBadge score={hit.score} />
      </div>
      <blockquote className="mt-2 pl-3 border-l-2 border-slate-200 text-sm text-slate-700 leading-relaxed">
        <Quote className="inline h-3 w-3 text-slate-400 mr-1 -mt-0.5" />
        {hit.content.length > 380 ? `${hit.content.slice(0, 380)}…` : hit.content}
      </blockquote>
      {hit.source_path && (
        <div className="mt-2 text-[11px] text-slate-400 truncate" title={hit.source_path}>
          {hit.source_path}
        </div>
      )}
    </li>
  );
}

export function RagAnswerCard({ hits, summary }: RagAnswerCardProps) {
  if (!hits || hits.length === 0) {
    return (
      <div className="border border-slate-200 rounded-lg p-4 bg-slate-50">
        <div className="flex items-center gap-2 text-slate-700">
          <FileText className="h-4 w-4" />
          <span className="font-medium">Không tìm thấy đoạn tài liệu nào khớp.</span>
        </div>
        {summary && <p className="text-sm text-slate-600 mt-2">{summary}</p>}
        <p className="text-xs text-slate-500 mt-2">
          Bạn có thể thử lại với từ khóa cụ thể hơn (số hợp đồng, tên quy chế, mã công văn).
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-slate-700">
        <FileText className="h-4 w-4" />
        <span className="text-sm font-semibold">
          Tìm thấy {hits.length} đoạn tài liệu liên quan
        </span>
      </div>
      {summary && (
        <p className="text-sm text-slate-600 leading-relaxed">{summary}</p>
      )}
      <ul className="space-y-2">
        {hits.map((hit, index) => (
          <HitItem key={hit.chunk_id || `${hit.doc_id}-${index}`} hit={hit} index={index} />
        ))}
      </ul>
      <p className="text-[11px] text-slate-400 italic">
        Phase 2: Hệ thống chỉ truy xuất đoạn liên quan, chưa tổng hợp câu trả lời tự động.
        Hybrid SQL + tài liệu sẽ có ở Phase 3.
      </p>
    </div>
  );
}
