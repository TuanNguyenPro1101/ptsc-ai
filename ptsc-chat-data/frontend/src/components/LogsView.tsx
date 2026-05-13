import { useEffect, useMemo, useState } from 'react';
import { getLogs, runEvals } from '../adminApi';
import { EvalRunResult, LogsResponse, QueryResponse } from '../types';

function formatUsd(value: number): string {
  return `$${value.toFixed(6)}`;
}

function formatPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function formatTs(value?: string): string {
  if (!value) return '-';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString('vi-VN');
}

function renderScopeCard(
  title: string,
  scope?: {
    entity_type?: string;
    entity_set_id?: string;
    key_field?: string;
    value_field?: string;
    count?: number;
    preview?: string[];
  },
) {
  const hasScope = Boolean(scope?.entity_type || scope?.entity_set_id || scope?.key_field || (scope?.count ?? 0) > 0);
  if (!hasScope) {
    return (
      <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
        <p className="font-semibold text-slate-600">{title}</p>
        <p className="mt-2">Không có scope khả dụng cho query hiện tại.</p>
      </div>
    );
  }

  return (
    <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
      <p className="font-semibold text-slate-700">{title}</p>
      <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-2">
        <p><span className="text-slate-500">Entity:</span> {scope?.entity_type || '-'}</p>
        <p><span className="text-slate-500">Count:</span> {scope?.count ?? 0}</p>
        <p><span className="text-slate-500">Key field:</span> {scope?.key_field || '-'}</p>
        <p><span className="text-slate-500">Value field:</span> {scope?.value_field || '-'}</p>
      </div>
      <p className="mt-2"><span className="text-slate-500">Entity set:</span> {scope?.entity_set_id || '-'}</p>
      <div className="mt-2">
        <p className="text-slate-500">Preview values</p>
        {scope?.preview?.length ? (
          <div className="mt-1 flex flex-wrap gap-1.5">
            {scope.preview.map((value, idx) => (
              <span key={`${title}-${idx}`} className="rounded bg-white border border-slate-200 px-2 py-0.5 text-[11px] text-slate-700">
                {value}
              </span>
            ))}
          </div>
        ) : (
          <p className="mt-1 text-slate-500">-</p>
        )}
      </div>
    </div>
  );
}

export function LogsView({ currentData }: { currentData?: QueryResponse }) {
  const [logs, setLogs] = useState<LogsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [runningEval, setRunningEval] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await getLogs(30);
      setLogs(payload);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể tải logs.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadLogs().catch(() => undefined);
  }, []);

  const latestEval: EvalRunResult | undefined = useMemo(() => logs?.latest_eval, [logs]);
  const stageMetrics = currentData?.observability?.stage_metrics || [];
  const debugMetadata = currentData?.debug_metadata;

  const onRunEvals = async () => {
    setRunningEval(true);
    setError(null);
    try {
      const result = await runEvals();
      setLogs((prev) => {
        if (!prev) {
          return {
            items: [],
            summary: {
              total_queries: 0,
              avg_latency_ms: 0,
              p50_latency_ms: 0,
              p95_latency_ms: 0,
              avg_tokens: 0,
              avg_cost_usd: 0,
              cache_hit_ratio: 0,
              llm_query_ratio: 0,
              top_failure_patterns: [],
              feedback_total: 0,
              feedback_positive: 0,
              feedback_negative: 0,
              feedback_positive_rate: 0,
            },
            latest_eval: result,
          };
        }
        return { ...prev, latest_eval: result };
      });
      await loadLogs();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể chạy eval suites.');
    } finally {
      setRunningEval(false);
    }
  };

  const copySql = async () => {
    if (!currentData?.sql) return;
    try {
      await navigator.clipboard.writeText(currentData.sql);
    } catch {
      // Ignore clipboard errors in restricted environments.
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-bold text-slate-700">Observability & Evals</h2>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => loadLogs().catch(() => undefined)}
            className="rounded border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Làm mới Logs
          </button>
          <button
            type="button"
            onClick={onRunEvals}
            disabled={runningEval}
            className="rounded border border-indigo-300 bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {runningEval ? 'Đang chạy Evals...' : 'Run Evals'}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-6 gap-3">
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Avg Latency</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{logs?.summary.avg_latency_ms ?? 0} ms</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            p50 {logs?.summary.p50_latency_ms ?? 0} / p95 {logs?.summary.p95_latency_ms ?? 0}
          </p>
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Avg Tokens</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{logs?.summary.avg_tokens ?? 0}</p>
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Avg Cost</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{formatUsd(logs?.summary.avg_cost_usd ?? 0)}</p>
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Cache Hit</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{formatPct(logs?.summary.cache_hit_ratio ?? 0)}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">LLM {formatPct(logs?.summary.llm_query_ratio ?? 0)}</p>
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Queries</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{logs?.summary.total_queries ?? 0}</p>
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Feedback +</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{formatPct(logs?.summary.feedback_positive_rate ?? 0)}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {logs?.summary.feedback_positive ?? 0}/{logs?.summary.feedback_total ?? 0}
          </p>
        </div>
      </div>

      {!!logs?.summary.top_failure_patterns?.length && (
        <section className="rounded border border-slate-200 bg-white p-4">
          <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Top Failure Patterns</h3>
          <div className="mt-3 flex flex-wrap gap-2">
            {logs.summary.top_failure_patterns.map((item) => (
              <span key={item.pattern} className="rounded border border-red-100 bg-red-50 px-2 py-1 text-xs text-red-700">
                {item.pattern}: {item.count}
              </span>
            ))}
          </div>
        </section>
      )}

      {/* P1/D2: LLM cost panel (sourced from audit_log) */}
      <section className="rounded border border-slate-200 bg-white p-4" data-testid="llm-cost-panel">
        <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Chi phí LLM</h3>
        <div className="mt-3 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
          <div>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">Hôm nay</p>
            <p className="mt-1 text-lg font-semibold text-slate-800">
              {formatUsd(logs?.summary.cost_total_usd_today ?? 0)}
            </p>
          </div>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">7 ngày qua</p>
            <p className="mt-1 text-lg font-semibold text-slate-800">
              {formatUsd(logs?.summary.cost_total_usd_7d ?? 0)}
            </p>
          </div>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">Mỗi truy vấn (hôm nay)</p>
            <p className="mt-1 text-lg font-semibold text-slate-800">
              {formatUsd(logs?.summary.cost_per_query_today ?? 0)}
            </p>
          </div>
          <div>
            <p className="text-[11px] uppercase tracking-wide text-slate-500">Cache layer phổ biến</p>
            <p className="mt-1 text-sm font-semibold text-slate-800">
              {(() => {
                const counts = logs?.summary.cache_layer_counts ?? {};
                const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
                return top ? `${top[0]} (${top[1]})` : '—';
              })()}
            </p>
          </div>
        </div>
        {logs?.summary.cost_by_tier_7d && Object.keys(logs.summary.cost_by_tier_7d).length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
            {Object.entries(logs.summary.cost_by_tier_7d).map(([tier, cost]) => (
              <span
                key={tier}
                className="rounded border border-slate-200 bg-slate-50 px-2 py-1 text-slate-700"
                title={`Tổng chi phí 7 ngày của tier ${tier}`}
              >
                {tier}: {formatUsd(cost)}
              </span>
            ))}
          </div>
        )}
      </section>

      <section className="rounded border border-slate-200 bg-white p-4">
        <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Current Query Stage Metrics</h3>
        {stageMetrics.length > 0 ? (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500">
                  <th className="py-2 pr-3">Stage</th>
                  <th className="py-2 pr-3">Latency</th>
                  <th className="py-2 pr-3">Tokens</th>
                  <th className="py-2 pr-3">Cost</th>
                  <th className="py-2">Models</th>
                </tr>
              </thead>
              <tbody>
                {stageMetrics.map((stage) => (
                  <tr key={stage.stage} className="border-b border-slate-100 last:border-none text-slate-700">
                    <td className="py-2 pr-3 font-medium">{stage.stage}</td>
                    <td className="py-2 pr-3">{stage.latency_ms} ms</td>
                    <td className="py-2 pr-3">{stage.total_tokens}</td>
                    <td className="py-2 pr-3">{formatUsd(stage.estimated_cost_usd)}</td>
                    <td className="py-2">{stage.models.join(', ') || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-500">Chưa có stage metrics cho query hiện tại.</p>
        )}
      </section>

      <section className="rounded border border-slate-200 bg-white p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">SQL & Planner Metadata</h3>
          <button
            type="button"
            onClick={copySql}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50"
          >
            Copy SQL
          </button>
        </div>
        <pre className="rounded border border-slate-200 bg-slate-950 text-slate-100 text-xs p-3 overflow-auto max-h-48">
          <code>{currentData?.sql || '-- Chưa có SQL cho query hiện tại --'}</code>
        </pre>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div className="rounded border border-slate-200 bg-slate-50 p-3">
            <p><span className="text-slate-500">Intent:</span> {currentData?.planner?.intent || '-'}</p>
            <p><span className="text-slate-500">Strategy:</span> {currentData?.planner?.strategy || '-'}</p>
            <p><span className="text-slate-500">Query mode:</span> {currentData?.query_mode || currentData?.planner?.query_mode || '-'}</p>
            <p><span className="text-slate-500">Cache:</span> {currentData?.cached ? 'yes' : 'no'}</p>
          </div>
          <div className="rounded border border-slate-200 bg-slate-50 p-3">
            <p><span className="text-slate-500">Metrics:</span> {(currentData?.planner?.kpis || []).join(', ') || '-'}</p>
            <p><span className="text-slate-500">Dimensions:</span> {(currentData?.planner?.dimensions || []).join(', ') || '-'}</p>
            <p><span className="text-slate-500">Correction attempts:</span> {(currentData as any)?.correction_attempts ?? 0}</p>
            <p><span className="text-slate-500">Latency:</span> {currentData?.latency_ms ?? 0} ms</p>
            <p><span className="text-slate-500">Decision:</span> {currentData?.decision?.mode || '-'}</p>
            <p><span className="text-slate-500">RBAC filters:</span> {currentData?.rbac_filters_applied?.length ?? 0}</p>
          </div>
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-4">
        <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Current Follow-up Scope Debug</h3>
        {debugMetadata ? (
          <div className="mt-3 space-y-3">
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              {renderScopeCard('Source Scope', debugMetadata.source_scope)}
              {renderScopeCard('Anchor Scope', debugMetadata.anchor_scope)}
            </div>

            <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
              <p className="font-semibold text-slate-700">Resolved Reference</p>
              <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-2">
                <p><span className="text-slate-500">Source entity:</span> {debugMetadata.answer_scope?.source_entity_type || '-'}</p>
                <p><span className="text-slate-500">Target entity:</span> {debugMetadata.answer_scope?.target_entity_type || '-'}</p>
                <p><span className="text-slate-500">Operation:</span> {debugMetadata.answer_scope?.operation || '-'}</p>
                <p><span className="text-slate-500">Source key:</span> {debugMetadata.answer_scope?.source_key_field || '-'}</p>
              </div>
            </div>

            <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
              <p className="font-semibold text-slate-700">Filters Applied</p>
              {debugMetadata.filters_applied?.length ? (
                <div className="mt-2 overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-left text-slate-500">
                        <th className="py-1.5 pr-3">Scope</th>
                        <th className="py-1.5 pr-3">Field</th>
                        <th className="py-1.5 pr-3">Values</th>
                        <th className="py-1.5">Applied</th>
                      </tr>
                    </thead>
                    <tbody>
                      {debugMetadata.filters_applied.map((filter, idx) => (
                        <tr key={`filter-${idx}`} className="border-b border-slate-100 last:border-none">
                          <td className="py-1.5 pr-3">{filter.scope_role || '-'}</td>
                          <td className="py-1.5 pr-3">{filter.filter_field || '-'}</td>
                          <td className="py-1.5 pr-3">{filter.value_count ?? 0}</td>
                          <td className="py-1.5">{filter.applied ? 'yes' : 'no'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="mt-2 text-slate-500">Không có filter scope cho query hiện tại.</p>
              )}
            </div>
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-500">Chưa có debug metadata cho query hiện tại.</p>
        )}
      </section>

      <section className="rounded border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Latest Eval Run</h3>
          <span className="text-xs text-slate-500">{formatTs(latestEval?.ts)}</span>
        </div>

        {latestEval ? (
          <div className="mt-3 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
              <p className="text-slate-500">Overall Pass Rate</p>
              <p className="mt-1 text-base font-semibold text-slate-800">{formatPct(latestEval.overall_pass_rate)}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
              <p className="text-slate-500">Golden</p>
              <p className="mt-1 text-base font-semibold text-slate-800">{latestEval.golden.passed}/{latestEval.golden.total}</p>
            </div>
            <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2">
              <p className="text-slate-500">SQL Correctness</p>
              <p className="mt-1 text-base font-semibold text-slate-800">{latestEval.sql_correctness.passed}/{latestEval.sql_correctness.total}</p>
            </div>
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-500">Chưa có kết quả eval. Bấm Run Evals để tạo baseline.</p>
        )}
      </section>

      <section className="rounded border border-slate-200 bg-white p-4">
        <h3 className="text-xs font-bold uppercase tracking-wide text-slate-600">Recent Query Logs</h3>
        {loading ? (
          <p className="mt-2 text-xs text-slate-500">Đang tải logs...</p>
        ) : logs?.items?.length ? (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-slate-500">
                  <th className="py-2 pr-3">Time</th>
                  <th className="py-2 pr-3">Question</th>
                  <th className="py-2 pr-3">Mode</th>
                  <th className="py-2 pr-3">Latency</th>
                  <th className="py-2 pr-3">Tokens</th>
                  <th className="py-2">Cost</th>
                </tr>
              </thead>
              <tbody>
                {logs.items.map((entry, idx) => (
                  <tr key={`${entry.ts}-${idx}`} className="border-b border-slate-100 last:border-none text-slate-700">
                    <td className="py-2 pr-3 whitespace-nowrap">{formatTs(entry.ts)}</td>
                    <td className="py-2 pr-3 max-w-[420px] truncate" title={entry.question}>{entry.question || '(hashed only)'}</td>
                    <td className="py-2 pr-3">{entry.query_mode || 'generic'}</td>
                    <td className="py-2 pr-3">{entry.latency_ms} ms</td>
                    <td className="py-2 pr-3">{entry.observability?.total_tokens ?? 0}</td>
                    <td className="py-2">{formatUsd(entry.observability?.estimated_cost_usd ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-500">Chưa có log query để hiển thị.</p>
        )}
      </section>
    </div>
  );
}
