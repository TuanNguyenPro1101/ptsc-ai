import { QueryResponse } from '../types';

/**
 * "Pipeline" — the operator view of how one answer was produced.
 *
 * Replaces the admin LogsView removed in 5758e2c (it called /api/logs from the
 * browser with pilot headers; those endpoints are now /api/internal/* behind a
 * cron secret, which must never reach a bundle). Everything here comes from the
 * query response the panel already holds — no new endpoint, no secret, nothing
 * that isn't already on screen in some form.
 *
 * Gated by VITE_SHOW_PIPELINE_TAB and never shown in public demo mode.
 */

const SHAPE_LABELS: Record<string, string> = {
  scalar_count: 'Đếm một con số',
  count_by_dim: 'Đếm theo chiều',
  ratio: 'Tỷ lệ',
  ratio_by_dim: 'Tỷ lệ theo chiều',
  distinct_count: 'Đếm số nhóm',
  detail: 'Danh sách chi tiết',
  entity_summary: 'Tổng hợp một đơn vị',
};

const DIM_LABELS: Record<string, string> = {
  lead_department: 'ban chủ trì',
  task_group_name: 'nhóm công việc',
  task_type_name: 'loại nhiệm vụ',
  unit_type: 'khối đơn vị',
};

const STATUS_LABELS: Record<string, string> = {
  on_track: 'đúng tiến độ',
  behind: 'chậm tiến độ',
  done: 'hoàn thành',
  not_started: 'chưa thực hiện',
  blocked: 'vướng mắc',
  no_status: 'chưa cập nhật trạng thái',
};

/** pmo_* tag → a line a PMO officer can read. Unknown tags render raw on
 *  purpose: this is a pipeline view, so a tag we haven't labelled yet should be
 *  visible rather than silently dropped. */
function describeTag(key: string, value: string): { label: string; value: string } {
  switch (key) {
    case 'pmo_shape': return { label: 'Dạng câu hỏi', value: SHAPE_LABELS[value] || value };
    case 'pmo_dim': return { label: 'Tách theo', value: DIM_LABELS[value] || value };
    case 'pmo_dept': return { label: 'Ban chủ trì', value };
    case 'pmo_depts': return { label: 'Ban chủ trì', value: value.split('~').join(', ') };
    case 'pmo_group': return { label: 'Nhóm công việc', value };
    case 'pmo_code': return { label: 'Mã nhiệm vụ', value };
    case 'pmo_subcode': return { label: 'Mã hạng mục', value };
    case 'pmo_type': return { label: 'Loại nhiệm vụ', value: value === 'TT' ? 'trọng tâm' : 'thường xuyên' };
    case 'pmo_status': return { label: 'Trạng thái', value: STATUS_LABELS[value] || value };
    case 'pmo_overdue': return { label: 'Điều kiện', value: 'chỉ nhiệm vụ quá hạn' };
    case 'pmo_reason': return { label: 'Giải trình', value: value === 'missing' ? 'chưa giải trình lý do' : 'đã có giải trình' };
    case 'pmo_progress': return { label: 'Tiến triển', value: 'chưa có tiến triển so với kỳ trước' };
    case 'pmo_org': return { label: 'Khối', value: value === 'hq' ? 'cơ quan Tổng công ty' : 'đơn vị thành viên' };
    case 'pmo_unit': return { label: 'Đơn vị đếm', value: value === 'subtask' ? 'hạng mục' : 'nhiệm vụ' };
    case 'pmo_origin': return { label: 'Nguồn gốc', value };
    case 'pmo_due_within': return { label: 'Mốc hạn', value: `đến hạn trong ${value} ngày tới` };
    case 'pmo_due_q': return { label: 'Mốc hạn', value: `trong ${value}` };
    case 'pmo_due_m': return { label: 'Mốc hạn', value: `trong tháng ${value}` };
    case 'pmo_overdue_days': return { label: 'Mốc hạn', value: `quá hạn từ ${value} ngày trở lên` };
    case 'pmo_content_filter': return { label: 'Nội dung', value: 'chỉ nhiệm vụ có nội dung được hỏi' };
    case 'pmo_content': return { label: 'Cột nội dung', value: value.split('~').join(', ') };
    case 'pmo_order': return { label: 'Sắp xếp', value: value === 'asc' ? 'thấp → cao' : 'cao → thấp' };
    case 'pmo_mismatch': return { label: 'Điều kiện', value: 'đơn vị tự đánh giá khác Tổ công tác' };
    default: return { label: key, value };
  }
}

function parseTags(rationale: string): { label: string; value: string }[] {
  return String(rationale || '')
    .split('|')
    .filter((part) => part.startsWith('pmo_') && part.includes('='))
    .map((part) => {
      const [key, ...rest] = part.split('=');
      return describeTag(key, rest.join('='));
    });
}

function ms(value: number): string {
  const rounded = Math.round(value);
  // vi-VN groups thousands with a dot, so "2.781 ms" reads as 2,781 ms to a
  // Vietnamese eye. Anything over a second is shown in seconds instead.
  return rounded >= 1000 ? `${(rounded / 1000).toFixed(1)} s` : `${rounded} ms`;
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="relative pl-8 pb-4 last:pb-0">
      <span className="absolute left-0 top-0 flex h-6 w-6 items-center justify-center rounded-full bg-cyan-soft text-[11px] font-bold text-cyan">
        {n}
      </span>
      <span className="absolute left-3 top-6 bottom-0 w-px bg-line-soft last:hidden" aria-hidden="true" />
      <p className="text-xs font-bold uppercase tracking-wide text-ink-faint">{title}</p>
      <div className="mt-1 text-xs leading-relaxed text-ink-mid">{children}</div>
    </li>
  );
}

export function PipelinePanel({ data }: { data: QueryResponse }) {
  const planner = data.planner;
  const tags = parseTags(planner?.rationale || '');
  const stages = (data.observability?.stage_metrics || []).filter((s) => s.latency_ms > 0 || s.total_tokens > 0);
  const rows = data.rows?.length ?? 0;
  const insight = data.insight;
  const aiLines = (insight?.trends?.length || 0) + (insight?.causes?.length || 0) + (insight?.actions?.length || 0);
  const derivedChart = (data.charts || []).find((chart) => (chart.data?.length ?? 0) > 0);

  return (
    <div className="space-y-4">
      <ol className="rounded-xl border border-line-soft bg-paper p-4 shadow-card">
        <Step n={1} title="Câu hỏi được hiểu là">
          {data.request_intent?.request_intent === 'analytics_query' ? 'Phân tích dữ liệu' : (data.request_intent?.request_intent || '—')}
          {typeof data.request_intent?.confidence === 'number' && (
            <span className="text-ink-faint"> · độ chắc chắn {Math.round(data.request_intent.confidence * 100)}%</span>
          )}
        </Step>

        <Step n={2} title="Kế hoạch truy vấn">
          {planner?.strategy === 'deterministic'
            ? 'Builder cố định của template PMO (không để LLM tự viết SQL)'
            : 'LLM sinh SQL, có validator schema chặn trước khi chạy'}
          {tags.length > 0 && (
            <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
              {tags.map((tag, index) => (
                <div key={`${tag.label}-${index}`} className="flex gap-2">
                  <dt className="min-w-[92px] flex-none text-ink-faint">{tag.label}</dt>
                  <dd className="min-w-0 flex-1 break-words font-medium text-ink">{tag.value}</dd>
                </div>
              ))}
            </dl>
          )}
        </Step>

        <Step n={3} title="SQL đã chạy">
          {data.sql ? (
            <pre className="max-h-48 overflow-auto rounded-lg border border-line-soft bg-rail/95 p-3 font-mono text-[11px] leading-relaxed text-paper">
              {data.sql.trim()}
            </pre>
          ) : (
            'Không có truy vấn SQL cho câu này.'
          )}
        </Step>

        <Step n={4} title="Dữ liệu trả về">
          {rows.toLocaleString('vi-VN')} dòng · {(data.columns?.length ?? 0)} cột
          {data.cached && <span className="ml-1 font-medium text-emerald">· lấy từ cache</span>}
          {data.dataset_version && (
            // The ingest version, not the report's own snapshot date (21/08/2026
            // for PMO) — labelled so the two are never read as the same thing.
            <span className="text-ink-faint"> · phiên bản dữ liệu {new Date(data.dataset_version).toLocaleString('vi-VN')}</span>
          )}
        </Step>

        <Step n={5} title="Diễn giải">
          Câu kết luận do hệ thống tính, không qua LLM.
          {aiLines > 0
            ? ` ${aiLines} ý phân tích do AI viết trên các số đã tính, đã qua cổng kiểm số và cổng từ vựng.`
            : ' Câu này không đủ dữ liệu để AI viết thêm phân tích — giữ nguyên câu kết luận.'}
        </Step>

        <Step n={6} title="Biểu đồ">
          {(data.charts?.length ?? 0) === 0
            ? 'Không có biểu đồ phù hợp.'
            : derivedChart
              ? `${derivedChart.title} — dữ liệu riêng của biểu đồ, ${derivedChart.data?.length} nhóm. ${derivedChart.description}`
              : 'Vẽ thẳng từ bảng kết quả.'}
        </Step>
      </ol>

      {stages.length > 0 && (
        <section className="rounded-xl border border-line-soft bg-paper p-4 shadow-card">
          <h3 className="text-xs font-bold uppercase tracking-wide text-ink-faint">Thời gian &amp; chi phí từng chặng</h3>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[420px] text-xs">
              <thead>
                <tr className="text-left text-[11px] uppercase tracking-wide text-ink-faint">
                  <th className="pb-1 font-semibold">Chặng</th>
                  <th className="pb-1 text-right font-semibold">Thời gian</th>
                  <th className="pb-1 text-right font-semibold">Token</th>
                  <th className="pb-1 text-right font-semibold">Chi phí</th>
                </tr>
              </thead>
              <tbody className="text-ink-mid">
                {stages.map((stage) => (
                  <tr key={stage.stage} className="border-t border-line-soft">
                    <td className="py-1 font-medium text-ink">{stage.stage}</td>
                    <td className="py-1 text-right">{ms(stage.latency_ms)}</td>
                    <td className="py-1 text-right">{stage.total_tokens.toLocaleString('vi-VN')}</td>
                    <td className="py-1 text-right">${stage.estimated_cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
                <tr className="border-t border-line-soft font-semibold text-ink">
                  <td className="py-1">Tổng</td>
                  <td className="py-1 text-right">{ms(data.observability?.total_latency_ms ?? data.latency_ms)}</td>
                  <td className="py-1 text-right">{(data.observability?.total_tokens ?? 0).toLocaleString('vi-VN')}</td>
                  <td className="py-1 text-right">${(data.observability?.estimated_cost_usd ?? 0).toFixed(4)}</td>
                </tr>
              </tbody>
            </table>
          </div>
          {data.observability?.trace_id && (
            <p className="mt-2 font-mono text-[10px] text-ink-faint">trace {data.observability.trace_id}</p>
          )}
        </section>
      )}
    </div>
  );
}
