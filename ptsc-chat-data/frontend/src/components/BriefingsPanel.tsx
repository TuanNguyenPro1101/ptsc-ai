import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import {
  createBriefing,
  listBriefings,
  listCurrentOrgMembers,
  sendTestBriefing,
  updateBriefing,
} from '../api';
import type {
  BriefingHistoryItem,
  BriefingListResponse,
  OrgMemberRecord,
  OrgSummaryResponse,
} from '../types';

const SECTION_OPTIONS: Array<{ key: string; label: string }> = [
  { key: 'headline', label: 'Executive summary' },
  { key: 'kpi_table', label: 'KPI table' },
  { key: 'anomalies', label: 'Anomaly highlights' },
  { key: 'data_quality', label: 'Data quality' },
  { key: 'evidence_link', label: 'Open in ORCA link' },
  { key: 'cta', label: 'Manage briefing CTA' },
];

const KPI_OPTIONS: Record<string, Array<{ name: string; label: string }>> = {
  heavy_industry: [
    { name: 'revenue_recognized', label: 'Doanh thu ghi nhận' },
    { name: 'margin', label: 'Biên lợi nhuận gộp' },
    { name: 'billing_realization_rate', label: 'Tỷ lệ thu tiền / doanh thu' },
    { name: 'cpi', label: 'Cost Performance Index (CPI)' },
    { name: 'projects_high_risk', label: 'Dự án rủi ro cao' },
  ],
  commerce_logistics: [
    { name: 'revenue_net', label: 'Doanh thu thuần' },
    { name: 'gross_margin_pct', label: 'Biên gộp' },
    { name: 'stockout_rate', label: 'Tỷ lệ hết hàng' },
    { name: 'on_time_delivery_pct', label: 'Tỷ lệ giao đúng hạn' },
    { name: 'aov', label: 'Giá trị đơn trung bình' },
  ],
  real_estate_services: [
    { name: 'units_sold', label: 'Số căn / hợp đồng đã bán' },
    { name: 'sell_through_rate', label: 'Tỷ lệ hấp thụ' },
    { name: 'revpar', label: 'RevPAR' },
    { name: 'sss_growth', label: 'SSS Growth' },
    { name: 'conversion_rate', label: 'Tỷ lệ chuyển đổi' },
  ],
  mechanical_manufacturing: [
    { name: 'oee', label: 'OEE' },
    { name: 'defect_rate', label: 'Tỷ lệ lỗi' },
    { name: 'production_yield', label: 'Sản lượng thực xuất' },
    { name: 'sales_revenue', label: 'Doanh thu bán hàng' },
    { name: 'ar_days_outstanding', label: 'AR days outstanding' },
  ],
};

function normalize(value: string | null | undefined): string {
  return String(value || '').trim().toLowerCase();
}

function isMobileViewport(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia('(max-width: 639px)').matches;
}

function formatTimestamp(value?: string | null): string {
  if (!value) return 'Chưa có';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString('vi-VN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function statusTone(status: string): string {
  const normalized = normalize(status);
  if (normalized === 'sent') return 'bg-emerald-50 text-emerald-700 border-emerald-200';
  if (normalized === 'partial') return 'bg-amber-50 text-amber-700 border-amber-200';
  if (normalized === 'failed') return 'bg-rose-50 text-rose-700 border-rose-200';
  return 'bg-slate-50 text-slate-600 border-slate-200';
}

interface BriefingsPanelProps {
  org: OrgSummaryResponse;
  userEmail?: string | null;
}

export function BriefingsPanel({ org, userEmail }: BriefingsPanelProps) {
  const searchParams = useMemo(() => new URLSearchParams(window.location.search), []);
  const [payload, setPayload] = useState<BriefingListResponse | null>(null);
  const [members, setMembers] = useState<OrgMemberRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [selectedScheduleId, setSelectedScheduleId] = useState<number | null>(null);

  const tier = normalize(org.tier);
  const role = normalize(org.role);
  const isPaid = Boolean(tier) && role !== 'trial';
  const isAdminRole = role === 'admin' || role === 'owner';
  const supportsRecipients = tier === 'growth' || tier === 'business';
  const supportsMultiple = tier === 'business';
  const metricOptions = KPI_OPTIONS[String(org.industry || '').trim()] || [];
  const highlightedRunId = useMemo(() => {
    const raw = searchParams.get('run_id');
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }, [searchParams]);
  const requestedTab = normalize(searchParams.get('tab'));
  const [collapsed, setCollapsed] = useState(() => requestedTab !== 'briefings' && isMobileViewport());

  async function refreshData() {
    setLoading(true);
    setError('');
    try {
      const result = await listBriefings();
      if (!result) {
        setHidden(true);
        setPayload(null);
        return;
      }
      setHidden(false);
      setPayload(result);
      if (isAdminRole && supportsRecipients) {
        setMembers(await listCurrentOrgMembers());
      }
    } catch (fetchError) {
      setError(fetchError instanceof Error ? fetchError.message : 'Không thể tải briefing.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!isPaid) {
      setHidden(true);
      setLoading(false);
      return;
    }
    refreshData().catch(() => undefined);
  }, [isPaid, isAdminRole, supportsRecipients, org.org_id]);

  const visibleSchedules = useMemo(() => {
    const items = payload?.items || [];
    return items;
  }, [payload?.items]);
  const actorUserId = normalize(payload?.actor_user_id || userEmail);
  const ownedSchedules = useMemo(() => {
    if (!actorUserId) return visibleSchedules;
    const mine = visibleSchedules.filter((item) => normalize(item.owner_user_id) === actorUserId);
    return mine.length > 0 ? mine : visibleSchedules;
  }, [actorUserId, visibleSchedules]);

  useEffect(() => {
    if (!visibleSchedules.length) {
      setSelectedScheduleId(null);
      return;
    }
    const requestedBriefingId = Number(searchParams.get('briefing_id') || '');
    if (Number.isFinite(requestedBriefingId) && visibleSchedules.some((item) => item.id === requestedBriefingId)) {
      setSelectedScheduleId(requestedBriefingId);
      return;
    }
    if (!visibleSchedules.some((item) => item.id === selectedScheduleId)) {
      setSelectedScheduleId(ownedSchedules[0]?.id || visibleSchedules[0].id);
    }
  }, [ownedSchedules, selectedScheduleId, searchParams, visibleSchedules]);

  useEffect(() => {
    if (requestedTab !== 'briefings') return;
    setCollapsed(false);
    const panel = document.getElementById('briefings-panel');
    if (!panel || typeof panel.scrollIntoView !== 'function') return;
    panel.scrollIntoView({ behavior: 'auto', block: 'start' });
  }, [requestedTab, loading]);

  const selectedSchedule =
    visibleSchedules.find((item) => item.id === selectedScheduleId) ||
    ownedSchedules[0] ||
    visibleSchedules[0] ||
    null;
  const selectedScheduleOwned = selectedSchedule ? (!actorUserId || normalize(selectedSchedule.owner_user_id) === actorUserId) : true;
  const relevantHistory = isAdminRole
    ? payload?.history || []
    : (payload?.history || []).filter((item) => (selectedSchedule ? item.briefing_id === selectedSchedule.id : true));

  if (!isPaid || hidden) return null;

  async function createSchedule() {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const created = await createBriefing({
        name: supportsMultiple ? `ORCA Daily Brief ${ownedSchedules.length + 1}` : undefined,
      });
      setNotice('Đã tạo briefing mới.');
      await refreshData();
      setSelectedScheduleId(created.id);
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : 'Không thể tạo briefing.');
    } finally {
      setBusy(false);
    }
  }

  async function patchSchedule(updates: {
    enabled?: boolean;
    kpiSet?: string[];
    sections?: Record<string, boolean>;
    recipients?: string[];
  }) {
    if (!selectedSchedule || !selectedScheduleOwned) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await updateBriefing(selectedSchedule.id, updates);
      setNotice('Đã lưu cấu hình briefing.');
      await refreshData();
    } catch (updateError) {
      setError(updateError instanceof Error ? updateError.message : 'Không thể cập nhật briefing.');
    } finally {
      setBusy(false);
    }
  }

  async function handleSendTest() {
    if (!selectedSchedule || !selectedScheduleOwned) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await sendTestBriefing(selectedSchedule.id);
      if (result.status === 'provider_not_configured') {
        setNotice('Đã tạo bản xem trước test nhưng chưa gửi email vì nhà cung cấp email chưa được cấu hình.');
      } else {
        setNotice(`Đã gửi test tới chính bạn. Trạng thái: ${result.status}.`);
      }
      await refreshData();
    } catch (sendError) {
      setError(sendError instanceof Error ? sendError.message : 'Không thể gửi test email.');
    } finally {
      setBusy(false);
    }
  }

  function toggleKpi(metricName: string) {
    if (!selectedSchedule) return;
    const current = new Set(selectedSchedule.kpi_set || []);
    if (current.has(metricName)) {
      current.delete(metricName);
    } else {
      current.add(metricName);
    }
    const next = metricOptions
      .map((item) => item.name)
      .filter((name) => current.has(name));
    patchSchedule({ kpiSet: next }).catch(() => undefined);
  }

  function toggleSection(sectionKey: string) {
    if (!selectedSchedule) return;
    patchSchedule({
      sections: {
        ...(selectedSchedule.sections || {}),
        [sectionKey]: !Boolean(selectedSchedule.sections?.[sectionKey]),
      },
    }).catch(() => undefined);
  }

  function toggleRecipient(userId: string) {
    if (!selectedSchedule) return;
    const current = new Set(selectedSchedule.recipients || []);
    if (current.has(userId)) {
      current.delete(userId);
    } else {
      current.add(userId);
    }
    patchSchedule({ recipients: Array.from(current) }).catch(() => undefined);
  }

  const emptyState = !loading && !selectedSchedule;
  const activeMineCount = ownedSchedules.filter((item) => item.enabled).length;
  const collapsedSummary = loading
    ? 'Đang tải…'
    : visibleSchedules.length === 0
    ? 'Chưa bật briefing nào'
    : `${activeMineCount}/${visibleSchedules.length} đang bật · 07:30 ICT`;

  return (
    <section
      id="briefings-panel"
      className={`rounded-2xl border border-slate-200 bg-white px-4 py-4 shadow-sm print:hidden ${
        requestedTab === 'briefings' ? 'ring-2 ring-cyan-200' : ''
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <button
          type="button"
          onClick={() => setCollapsed((v) => !v)}
          aria-expanded={!collapsed}
          className="flex min-w-0 flex-1 flex-col text-left"
        >
          <span className="text-[11px] font-bold uppercase tracking-[0.18em] text-cyan-700">Briefings</span>
          <span className="mt-1 text-lg font-bold text-slate-900">Executive daily briefing</span>
          {collapsed ? (
            <span className="mt-1 text-xs text-slate-500">{collapsedSummary}</span>
          ) : (
            <span className="mt-1 text-sm leading-relaxed text-slate-600">
              Gửi lúc <span className="font-semibold text-slate-800">07:30 Asia/Ho_Chi_Minh</span>. Member chỉ gửi cho chính mình; admin tier growth+ có thể thêm recipient nội bộ.
            </span>
          )}
        </button>
        <div className="flex flex-none items-center gap-2">
          {!collapsed && (
            <span className="hidden rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-700 sm:inline-flex">
              {tier || 'paid'}
            </span>
          )}
          {!collapsed && (supportsMultiple || emptyState) && (
            <button
              type="button"
              onClick={() => createSchedule().catch(() => undefined)}
              disabled={busy || loading}
              className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {emptyState ? 'Bật briefing' : 'Tạo briefing mới'}
            </button>
          )}
          {!collapsed && (
            <button
              type="button"
              onClick={() => refreshData().catch(() => undefined)}
              disabled={busy || loading}
              className="rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-2 text-sm font-semibold text-cyan-800 transition-colors hover:bg-cyan-100 disabled:cursor-not-allowed disabled:opacity-60"
            >
              Làm mới
            </button>
          )}
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? 'Mở rộng briefings' : 'Thu gọn briefings'}
            aria-expanded={!collapsed}
            className="flex-none rounded-md p-1 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
          >
            {collapsed ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {!collapsed && (
        <>
      {loading && (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-sm text-slate-500">
          Đang tải cấu hình briefing...
        </div>
      )}

      {!loading && error && (
        <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {!loading && notice && (
        <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">
          {notice}
        </div>
      )}

      {emptyState && !error && (
        <div className="mt-4 rounded-2xl border border-dashed border-slate-200 bg-[linear-gradient(180deg,#fbfdff_0%,#f5f9fc_100%)] px-4 py-5">
          <p className="text-sm font-semibold text-slate-900">Chưa có briefing nào cho tài khoản này.</p>
          <p className="mt-1 text-sm leading-relaxed text-slate-600">
            Bật một daily briefing để nhận email executive summary và test ngay từ ORCA.
          </p>
        </div>
      )}

      {selectedSchedule && (
        <div className="mt-4 space-y-4">
          {visibleSchedules.length > 1 && (
            <div className="flex flex-wrap gap-2">
              {visibleSchedules.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedScheduleId(item.id)}
                  className={`rounded-full px-3 py-1.5 text-xs font-semibold transition-colors ${
                    item.id === selectedSchedule.id
                      ? 'bg-slate-900 text-white'
                      : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                  }`}
                >
                  {item.name}
                </button>
              ))}
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
            <div className="rounded-2xl border border-slate-200 bg-slate-50/60 px-4 py-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-900">{selectedSchedule.name}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Daily only · {selectedSchedule.send_time} · {selectedSchedule.timezone}
                  </p>
                  {!selectedScheduleOwned && (
                    <p className="mt-2 text-xs font-medium text-amber-700">
                      Đang xem briefing của user khác ở chế độ chỉ đọc.
                    </p>
                  )}
                </div>
                <label className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1.5 text-sm font-semibold text-slate-700">
                  <input
                    type="checkbox"
                    checked={selectedSchedule.enabled}
                    onChange={(event) => patchSchedule({ enabled: event.target.checked }).catch(() => undefined)}
                    disabled={busy || !selectedScheduleOwned}
                    className="h-4 w-4 rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
                  />
                  Enabled
                </label>
              </div>

              <div className="mt-4">
                <p className="text-xs font-bold uppercase tracking-[0.14em] text-slate-500">KPI preset</p>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {metricOptions.map((item) => (
                    <label key={item.name} className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700">
                      <input
                        type="checkbox"
                        checked={selectedSchedule.kpi_set.includes(item.name)}
                        onChange={() => toggleKpi(item.name)}
                        disabled={busy || !selectedScheduleOwned}
                        className="mt-0.5 h-4 w-4 rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
                      />
                      <span>{item.label}</span>
                    </label>
                  ))}
                </div>
              </div>

              <div className="mt-4">
                <p className="text-xs font-bold uppercase tracking-[0.14em] text-slate-500">Sections</p>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {SECTION_OPTIONS.map((item) => (
                    <label key={item.key} className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700">
                      <input
                        type="checkbox"
                        checked={Boolean(selectedSchedule.sections?.[item.key])}
                        onChange={() => toggleSection(item.key)}
                        disabled={busy || !selectedScheduleOwned}
                        className="mt-0.5 h-4 w-4 rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
                      />
                      <span>{item.label}</span>
                    </label>
                  ))}
                </div>
              </div>
            </div>

            <div className="space-y-4">
              <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-xs font-bold uppercase tracking-[0.14em] text-slate-500">Recipients</p>
                    <p className="mt-1 text-sm text-slate-600">
                      {supportsRecipients && isAdminRole
                        ? 'Chỉ chọn members nội bộ trong cùng org.'
                        : 'Tier hiện tại hoặc role hiện tại chỉ cho phép gửi cho chính bạn.'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSendTest().catch(() => undefined)}
                    disabled={busy || !selectedScheduleOwned}
                    className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-semibold text-white transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    Send test
                  </button>
                </div>

                <div className="mt-3 space-y-2">
                  {supportsRecipients && isAdminRole ? (
                    members.map((member) => {
                      const userId = String(member.user_id || '').trim();
                      const label = member.user_email || userId;
                      return (
                        <label key={userId} className="flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700">
                          <input
                            type="checkbox"
                            checked={selectedSchedule.recipients.includes(userId)}
                            onChange={() => toggleRecipient(userId)}
                            disabled={busy || !selectedScheduleOwned}
                            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
                          />
                          <span>
                            {label}
                            <span className="ml-2 text-xs uppercase tracking-[0.12em] text-slate-400">{member.role}</span>
                          </span>
                        </label>
                      );
                    })
                  ) : (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-sm text-slate-700">
                      {userEmail || selectedSchedule.owner_user_id}
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4">
                <p className="text-xs font-bold uppercase tracking-[0.14em] text-slate-500">
                  {isAdminRole ? 'Org delivery history' : 'Delivery history'}
                </p>
                <div className="mt-3 space-y-2">
                  {relevantHistory.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-sm text-slate-500">
                      {isAdminRole ? 'Chưa có lần gửi nào trong org.' : 'Chưa có lần gửi nào cho briefing này.'}
                    </div>
                  ) : (
                    relevantHistory.slice(0, 6).map((item: BriefingHistoryItem) => (
                      <div
                        key={`${item.run_id}-${item.recipient_email || 'none'}`}
                        className={`rounded-xl border px-3 py-3 ${
                          highlightedRunId === item.run_id ? 'border-cyan-300 bg-cyan-50/60' : 'border-slate-200 bg-slate-50/50'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-sm font-semibold text-slate-800">
                            {item.recipient_email || item.owner_user_id}
                          </p>
                          <span className={`inline-flex rounded-full border px-2 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] ${statusTone(item.delivery_status || item.status)}`}>
                            {item.delivery_status || item.status}
                          </span>
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          Run #{item.run_id} · {formatTimestamp(item.generated_at || item.scheduled_at)}
                        </p>
                        {item.error && <p className="mt-1 text-xs text-rose-600">{item.error}</p>}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
        </>
      )}
    </section>
  );
}
