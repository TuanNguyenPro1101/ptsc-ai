import { useState } from 'react';
import { FileText, ChevronDown, ChevronRight, Quote } from 'lucide-react';
import type { RagSearchHit } from '../types';
import { MarkdownLite } from './MarkdownLite';

interface RagAnswerCardProps {
  /** Original question — kept for future highlighting use. */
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

/** Maximum sources shown by default before "Xem thêm" */
const MAX_DEFAULT_SOURCES = 3;

function SourceLabel({ isPrimary }: { isPrimary: boolean }) {
  if (isPrimary) {
    return (
      <span className="text-[10px] font-semibold px-1.5 py-0.5 border rounded text-emerald-700 bg-emerald-50 border-emerald-200">
        Nguồn chính
      </span>
    );
  }
  return (
    <span className="text-[10px] font-semibold px-1.5 py-0.5 border rounded text-slate-600 bg-slate-50 border-slate-200">
      Nguồn tham khảo
    </span>
  );
}

function ProvenanceBadge({ sourceKind }: { sourceKind?: RagSearchHit['source_kind'] }) {
  if (sourceKind !== 'document') return null;
  return (
    <span className="text-[10px] font-semibold px-1.5 py-0.5 border rounded text-amber-700 bg-amber-50 border-amber-200">
      Tham khảo từ tài liệu
    </span>
  );
}

function SourceItem({ hit, index }: { hit: RagSearchHit; index: number }) {
  const [expanded, setExpanded] = useState(false);
  const docTypeLabel = DOC_TYPE_LABEL[hit.doc_type] || 'Tài liệu';
  const locationParts: string[] = [];
  if (hit.page) locationParts.push(`trang ${hit.page}`);
  if (hit.section) locationParts.push(hit.section);
  const location = locationParts.join(' · ');
  const isPrimary = index === 0;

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
        <div className="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
          <ProvenanceBadge sourceKind={hit.source_kind || 'document'} />
          <SourceLabel isPrimary={isPrimary} />
        </div>
      </div>
      {hit.content && (
        <>
          <button
            type="button"
            onClick={() => setExpanded((value) => !value)}
            aria-expanded={expanded}
            className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
          >
            {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
            {expanded ? 'Ẩn đoạn trích' : 'Xem đoạn trích'}
          </button>
          {expanded && (
            <blockquote className="mt-2 pl-3 border-l-2 border-slate-200 text-sm text-slate-700 leading-relaxed">
              <Quote className="inline h-3 w-3 text-slate-400 mr-1 -mt-0.5" />
              {hit.content.length > 380 ? `${hit.content.slice(0, 380)}…` : hit.content}
            </blockquote>
          )}
        </>
      )}
    </li>
  );
}

export function RagAnswerCard({ hits, summary }: RagAnswerCardProps) {
  const [showAllSources, setShowAllSources] = useState(false);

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

  const visibleSources = showAllSources ? hits : hits.slice(0, MAX_DEFAULT_SOURCES);
  const hasMoreSources = hits.length > MAX_DEFAULT_SOURCES;

  return (
    <div className="space-y-4">
      {summary && (
        <div className="border border-slate-200 rounded-lg p-4 bg-white shadow-sm">
          <div className="flex items-center gap-2 text-slate-700 mb-2">
            <FileText className="h-4 w-4 text-blue-500" />
            <span className="text-sm font-semibold">Câu trả lời</span>
          </div>
          <MarkdownLite text={summary} className="text-sm text-slate-700 leading-relaxed" />
        </div>
      )}

      <div className="space-y-2">
        <div className="flex items-center gap-2 text-slate-600">
          <span className="text-xs font-semibold uppercase tracking-wide">
            Nguồn tham khảo ({hits.length})
          </span>
        </div>
        <ul className="space-y-2">
          {visibleSources.map((hit, index) => (
            <SourceItem key={hit.citation || `${hit.title}-${index}`} hit={hit} index={index} />
          ))}
        </ul>
        {hasMoreSources && !showAllSources && (
          <button
            type="button"
            onClick={() => setShowAllSources(true)}
            className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700 font-medium mt-1"
          >
            <ChevronDown className="h-3 w-3" />
            Xem thêm {hits.length - MAX_DEFAULT_SOURCES} nguồn
          </button>
        )}
        {showAllSources && hasMoreSources && (
          <button
            type="button"
            onClick={() => setShowAllSources(false)}
            className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700 font-medium mt-1"
          >
            <ChevronRight className="h-3 w-3" />
            Thu gọn
          </button>
        )}
      </div>
    </div>
  );
}
