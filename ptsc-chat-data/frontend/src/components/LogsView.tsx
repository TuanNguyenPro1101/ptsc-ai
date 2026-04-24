import { useEffect, useMemo, useState } from 'react';
import { getLogs, runEvals } from '../api';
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
              avg_tokens: 0,
              avg_cost_usd: 0,
              cache_hit_ratio: 0,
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

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3">
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Avg Latency</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{logs?.summary.avg_latency_ms ?? 0} ms</p>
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
        </div>
        <div className="rounded border border-slate-200 bg-white p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-500">Queries</p>
          <p className="mt-1 text-lg font-semibold text-slate-800">{logs?.summary.total_queries ?? 0}</p>
        </div>
      </div>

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
