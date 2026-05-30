import { useState } from 'react';
import { ChevronDown, ChevronUp, ScanSearch } from 'lucide-react';
import type { QueryResponse } from '../types';

const INTENT_LABELS: Record<string, string> = {
  analytics_query: 'Phân tích dữ liệu',
  document_lookup: 'Tra cứu tài liệu',
  mixed_sql_rag_unsupported: 'Kết hợp dữ liệu + tài liệu',
  greeting_or_help: 'Chào hỏi / trợ giúp',
  out_of_scope: 'Ngoài phạm vi',
};

const MODE_LABELS: Record<string, string> = {
  ranking: 'Xếp hạng',
  comparison: 'So sánh',
  trend: 'Xu hướng',
  risk: 'Rủi ro',
  breakdown: 'Phân rã',
  generic: 'Tổng quát',
};

const STRATEGY_LABELS: Record<string, string> = {
  deterministic: 'Builder xác định (deterministic)',
  llm: 'LLM sinh SQL',
};

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 sm:flex-row sm:gap-3">
      <p className="w-32 flex-none text-[11px] font-bold uppercase tracking-wide text-ink-faint">{label}</p>
      <div className="min-w-0 flex-1 text-xs leading-relaxed text-ink-mid">{children}</div>
    </div>
  );
}

/**
 * "Cách tôi tìm ra kết quả" — the transparency disclosure promised on the
 * landing page. Collapsed by default; surfaces intent → plan → SQL → rows →
 * citations for everyone, and per-stage cost/latency for admins only.
 */
export function ExplainPanel({ data, isAdmin = false }: { data: QueryResponse; isAdmin?: boolean }) {
  const [open, setOpen] = useState(false);

  const intent = data.request_intent?.request_intent;
  const intentLabel = intent ? INTENT_LABELS[intent] || intent : null;
  const confidence = data.request_intent?.confidence;
  const planner = data.planner;
  const sql = (data.sql || '').trim();
  const ragHits = data.rag_hits || [];
  const obs = data.observability;

  // Nothing meaningful to explain (e.g. greeting) → don't render the affordance.
  if (!intentLabel && !planner && !sql && ragHits.length === 0) return null;

  return (
    <div className="rounded-xl border border-line-soft bg-paper shadow-card print:hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left hover:bg-paper-soft transition-colors rounded-xl"
      >
        <span className="inline-flex items-center gap-2 text-sm font-bold text-ink">
          <ScanSearch className="h-4 w-4 text-cyan" aria-hidden="true" />
          Cách tôi tìm ra kết quả
        </span>
        <span className="inline-flex items-center gap-2">
          <span className="hidden rounded-full bg-cyan-soft px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-cyan sm:inline">
            Minh bạch
          </span>
          {open ? <ChevronUp className="h-4 w-4 text-ink-soft" /> : <ChevronDown className="h-4 w-4 text-ink-soft" />}
        </span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-line-soft px-4 py-4">
          {intentLabel && (
            <Row label="Ý định">
              {intentLabel}
              {typeof confidence === 'number' && (
                <span className="ml-1 text-ink-faint">· {Math.round(confidence * 100)}%</span>
              )}
            </Row>
          )}

          {planner && (
            <Row label="Kế hoạch">
              <div className="flex flex-wrap gap-1.5">
                <span className="rounded-md border border-line-soft bg-paper-soft px-2 py-0.5 text-[11px]">
                  {MODE_LABELS[planner.query_mode] || planner.query_mode}
                </span>
                {planner.strategy && (
                  <span className="rounded-md border border-line-soft bg-paper-soft px-2 py-0.5 text-[11px]">
                    {STRATEGY_LABELS[planner.strategy] || planner.strategy}
                  </span>
                )}
                {planner.time_grain && planner.time_grain !== 'none' && (
                  <span className="rounded-md border border-line-soft bg-paper-soft px-2 py-0.5 text-[11px]">
                    Theo {planner.time_grain}
                  </span>
                )}
                {(planner.kpis || []).slice(0, 4).map((kpi) => (
                  <span key={kpi} className="rounded-md border border-cyan-soft bg-cyan-soft/40 px-2 py-0.5 text-[11px] text-cyan">
                    {kpi}
                  </span>
                ))}
              </div>
            </Row>
          )}

          {sql && (
            <Row label="SQL">
              <pre className="max-h-56 overflow-auto rounded-lg border border-line-soft bg-rail/95 p-3 font-mono text-[11px] leading-relaxed text-paper">
                {sql}
              </pre>
            </Row>
          )}

          <Row label="Dữ liệu">
            {(data.rows?.length ?? 0).toLocaleString('vi-VN')} dòng · {(data.columns?.length ?? 0)} cột
            {data.cached && <span className="ml-1.5 text-emerald font-medium">· cache</span>}
          </Row>

          {ragHits.length > 0 && (
            <Row label="Tài liệu">
              <ul className="space-y-1">
                {ragHits.slice(0, 4).map((hit) => (
                  <li key={hit.chunk_id} className="truncate text-ink">
                    {hit.citation || hit.title}
                  </li>
                ))}
              </ul>
            </Row>
          )}

          {isAdmin && obs && (
            <Row label="Chi phí">
              ~${obs.estimated_cost_usd?.toFixed(4)} · {obs.total_tokens?.toLocaleString()} tokens · {Math.round(obs.total_latency_ms)}ms
            </Row>
          )}
        </div>
      )}
    </div>
  );
}
