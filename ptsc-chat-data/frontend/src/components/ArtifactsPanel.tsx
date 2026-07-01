import { useCallback, useEffect, useRef, useState } from 'react';
import {
  archiveArtifact as archiveArtifactApi,
  createArtifactSeries,
  exportArtifactAsHtml,
  getArtifact,
  getArtifactSeries,
  listArtifacts,
  listArtifactSeries,
  previewArtifactSeries,
  updateArtifactSeries,
} from '../api';
import type {
  ArtifactDetail,
  ArtifactSeries,
  ArtifactSeriesDetailResponse,
  ArtifactSeriesPreviewResponse,
  ArtifactSummary,
  OrgSummaryResponse,
} from '../types';
import { ArtifactDetailView } from './ArtifactDetail';

interface ArtifactsPanelProps {
  org: OrgSummaryResponse;
  mode?: 'reports' | 'series';
}

function artifactTypeLabel(type: string): string {
  if (type === 'data_health') return 'Sức khỏe dữ liệu';
  if (type === 'investigation') return 'Điều tra';
  if (type === 'import_plan') return 'Kế hoạch import';
  if (type === 'web_fusion') return 'Nguồn web';
  if (type === 'board_pack') return 'Board pack';
  if (type === 'monthly_close') return 'Monthly close';
  return type;
}

function artifactTypeTone(type: string): string {
  if (type === 'data_health') return 'bg-emerald-100 text-emerald-800';
  if (type === 'web_fusion') return 'bg-violet-100 text-violet-800';
  if (type === 'import_plan') return 'bg-amber-100 text-amber-800';
  if (type === 'monthly_close') return 'bg-cyan-100 text-cyan-800';
  return 'bg-blue-100 text-blue-800';
}

function statusLabel(status: string): string {
  if (status === 'pending') return 'Đang chạy';
  if (status === 'failed') return 'Lỗi';
  if (status === 'archived') return 'Đã lưu trữ';
  if (status === 'degraded') return 'Đã giữ lại';
  return 'Đã lưu';
}

function statusTone(status: string): string {
  if (status === 'degraded') return 'bg-amber-100 text-amber-800';
  if (status === 'failed') return 'bg-red-100 text-red-800';
  if (status === 'pending') return 'bg-slate-200 text-slate-700';
  return 'bg-slate-200 text-slate-600';
}

export function ArtifactsPanel({ org, mode = 'reports' }: ArtifactsPanelProps) {
  const mountedRef = useRef(true);
  const [artifacts, setArtifacts] = useState<ArtifactSummary[]>([]);
  const [selected, setSelected] = useState<ArtifactDetail | null>(null);
  const [series, setSeries] = useState<ArtifactSeries[]>([]);
  const [seriesDetail, setSeriesDetail] = useState<ArtifactSeriesDetailResponse | null>(null);
  const [seriesPreview, setSeriesPreview] = useState<ArtifactSeriesPreviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<string>('');
  const [busySeriesId, setBusySeriesId] = useState<string>('');
  const isAdmin = ['admin', 'owner'].includes(String(org.role || '').trim().toLowerCase());

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadArtifacts = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await listArtifacts(filter || undefined);
      if (!mountedRef.current) return;
      setArtifacts(data.artifacts || []);
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể tải danh sách báo cáo.');
    } finally {
      if (!mountedRef.current) return;
      setLoading(false);
    }
  }, [filter]);

  const loadSeries = useCallback(async () => {
    if (!isAdmin) return;
    setSeriesLoading(true);
    setError('');
    try {
      const data = await listArtifactSeries();
      if (!mountedRef.current) return;
      const items = data.series || [];
      setSeries(items);
      if (items.length > 0 && !seriesDetail) {
        const detail = await getArtifactSeries(items[0].id);
        if (!mountedRef.current) return;
        setSeriesDetail(detail);
      }
      if (items.length === 0) {
        setSeriesDetail(null);
      }
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể tải cadence định kỳ.');
    } finally {
      if (!mountedRef.current) return;
      setSeriesLoading(false);
    }
  }, [isAdmin, seriesDetail]);

  useEffect(() => {
    if (mode === 'series') {
      loadSeries();
      return;
    }
    loadArtifacts();
  }, [loadArtifacts, loadSeries, mode]);

  const viewDetail = async (id: string) => {
    try {
      const data = await getArtifact(id);
      if (!mountedRef.current) return;
      setSelected(data);
    } catch {
      if (!mountedRef.current) return;
      setError('Không thể tải chi tiết báo cáo.');
    }
  };

  const handleArchive = async (id: string) => {
    try {
      await archiveArtifactApi(id);
      if (!mountedRef.current) return;
      loadArtifacts();
      if (selected?.id === id) setSelected(null);
    } catch {
      if (!mountedRef.current) return;
      setError('Không thể lưu trữ báo cáo.');
    }
  };

  const handleExport = async (id: string) => {
    try {
      await exportArtifactAsHtml(id);
    } catch {
      setError('Không thể xuất báo cáo. Vui lòng thử lại.');
    }
  };

  const selectSeries = async (seriesId: string) => {
    setSeriesLoading(true);
    setError('');
    try {
      const detail = await getArtifactSeries(seriesId);
      if (!mountedRef.current) return;
      setSeriesDetail(detail);
      setSeriesPreview(null);
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể tải lịch sử cadence.');
    } finally {
      if (!mountedRef.current) return;
      setSeriesLoading(false);
    }
  };

  const handleCreateSeries = async () => {
    setSeriesLoading(true);
    setError('');
    try {
      const created = await createArtifactSeries({
        kind: 'board_pack',
        title: 'Board pack hàng tháng',
        frequency: 'monthly',
        enabled: false,
        config: {},
      });
      if (!mountedRef.current) return;
      await loadSeries();
      await selectSeries(created.id);
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể tạo cadence mới.');
    } finally {
      if (!mountedRef.current) return;
      setSeriesLoading(false);
    }
  };

  const handleToggleSeries = async (item: ArtifactSeries) => {
    setBusySeriesId(item.id);
    setError('');
    try {
      await updateArtifactSeries(item.id, { enabled: !item.enabled });
      if (!mountedRef.current) return;
      await loadSeries();
      if (seriesDetail?.series.id === item.id) {
        await selectSeries(item.id);
      }
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể cập nhật cadence.');
    } finally {
      if (!mountedRef.current) return;
      setBusySeriesId('');
    }
  };

  const handlePreviewSeries = async (seriesId: string) => {
    setBusySeriesId(seriesId);
    setError('');
    try {
      const preview = await previewArtifactSeries(seriesId, {});
      if (!mountedRef.current) return;
      setSeriesPreview(preview);
    } catch (e) {
      if (!mountedRef.current) return;
      setError(e instanceof Error ? e.message : 'Không thể preview cadence.');
    } finally {
      if (!mountedRef.current) return;
      setBusySeriesId('');
    }
  };

  if (selected) {
    return (
      <ArtifactDetailView
        artifact={selected}
        onBack={() => setSelected(null)}
        onExport={() => handleExport(selected.id)}
        onArchive={() => handleArchive(selected.id)}
      />
    );
  }

  if (mode === 'series') {
    if (!isAdmin) {
      return (
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-500">
          Chỉ admin mới cấu hình cadence định kỳ.
        </div>
      );
    }

    return (
      <div className="p-4 space-y-4 max-w-5xl mx-auto">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-800">Định kỳ</h2>
            <p className="text-xs text-slate-500 mt-1">Preview chạy in-memory, không ghi artifact hay ledger.</p>
          </div>
          <button
            type="button"
            onClick={handleCreateSeries}
            className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-medium text-white hover:bg-slate-800"
          >
            Tạo cadence
          </button>
        </div>

        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </div>
        )}

        <div className="grid gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <div className="space-y-2">
            {seriesLoading && series.length === 0 && (
              <div className="h-24 rounded-xl bg-slate-100 animate-pulse" />
            )}
            {!seriesLoading && series.length === 0 && (
              <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-500">
                Chưa có cadence nào. Tạo trước một board pack hàng tháng để pilot preview.
              </div>
            )}
            {series.map((item) => {
              const active = seriesDetail?.series.id === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => selectSeries(item.id)}
                  className={`w-full rounded-xl border p-3 text-left transition-colors ${
                    active ? 'border-slate-900 bg-slate-50' : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <span className={`inline-block px-2 py-0.5 text-[11px] font-medium rounded ${artifactTypeTone(item.kind)}`}>
                      {artifactTypeLabel(item.kind)}
                    </span>
                    <span className="text-sm font-medium text-slate-800">{item.title}</span>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {item.frequency === 'quarterly' ? 'Hàng quý' : 'Hàng tháng'} · {item.enabled ? 'Đang bật' : 'Đang tắt'}
                  </p>
                </button>
              );
            })}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            {!seriesDetail && (
              <div className="text-sm text-slate-500">Chọn một cadence để xem lịch sử và preview.</div>
            )}

            {seriesDetail && (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-base font-semibold text-slate-900">{seriesDetail.series.title}</h3>
                    <p className="text-xs text-slate-500">
                      {seriesDetail.series.frequency === 'quarterly' ? 'Hàng quý' : 'Hàng tháng'} · Chủ sở hữu {seriesDetail.series.owner_user_id || 'ORCA'}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleToggleSeries(seriesDetail.series)}
                      disabled={busySeriesId === seriesDetail.series.id}
                      className={`rounded-lg px-3 py-2 text-xs font-medium ${
                        seriesDetail.series.enabled ? 'bg-amber-100 text-amber-800' : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {seriesDetail.series.enabled ? 'Tắt cadence' : 'Bật cadence'}
                    </button>
                    <button
                      type="button"
                      onClick={() => handlePreviewSeries(seriesDetail.series.id)}
                      disabled={busySeriesId === seriesDetail.series.id}
                      className="rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-700 disabled:opacity-60"
                    >
                      Preview
                    </button>
                  </div>
                </div>

                {seriesPreview && seriesPreview.series.id === seriesDetail.series.id && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3" data-testid="series-preview-card">
                    <div className="flex items-center gap-2">
                      <span className={`px-2 py-0.5 text-[11px] rounded ${statusTone(seriesPreview.status)}`}>
                        {seriesPreview.status === 'degraded' ? 'Held / degraded' : 'Preview sạch'}
                      </span>
                      <span className="text-sm font-medium text-slate-800">{seriesPreview.period_key}</span>
                    </div>
                    <p className="mt-2 text-xs text-slate-600">
                      {seriesPreview.error || 'Preview đạt điều kiện lưu. Chưa có persistence hay auto-send.'}
                    </p>
                  </div>
                )}

                <div>
                  <h4 className="text-sm font-semibold text-slate-800 mb-2">Lịch sử run</h4>
                  {seriesDetail.runs.length === 0 && (
                    <div className="text-sm text-slate-500">Chưa có run đã lưu cho cadence này.</div>
                  )}
                  {seriesDetail.runs.length > 0 && (
                    <div className="space-y-2">
                      {seriesDetail.runs.map((run) => (
                        <div key={run.id} className="rounded-lg border border-slate-200 px-3 py-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-medium text-slate-800">{run.period_key}</span>
                            <span className={`px-2 py-0.5 text-[11px] rounded ${statusTone(run.status)}`}>
                              {statusLabel(run.status)}
                            </span>
                            {run.status === 'degraded' && (
                              <span className="text-[11px] text-amber-700">Held artifact</span>
                            )}
                          </div>
                          <p className="mt-1 text-xs text-slate-500">
                            {run.data_as_of ? `Data as of ${run.data_as_of}` : 'Chưa có data_as_of'}{run.batch_id ? ` · Batch ${run.batch_id}` : ''}
                          </p>
                          {run.error && <p className="mt-1 text-xs text-amber-700">{run.error}</p>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 space-y-4 max-w-4xl mx-auto">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-800">Báo cáo</h2>
      </div>

      <div className="flex gap-2">
        {(['', 'investigation', 'data_health', 'web_fusion', 'import_plan', 'board_pack', 'monthly_close'] as const).map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={`px-3 py-1 text-xs rounded-full transition-colors ${
              filter === f
                ? 'bg-slate-800 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            {f === '' ? 'Tất cả' : artifactTypeLabel(f)}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={loadArtifacts} className="text-xs underline ml-2">Thử lại</button>
        </div>
      )}

      {loading && (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-20 bg-slate-100 rounded-lg animate-pulse" />
          ))}
        </div>
      )}

      {!loading && !error && artifacts.length === 0 && (
        <div className="text-center py-12 px-4">
          <p className="text-slate-500 text-sm leading-relaxed">
            Chưa có báo cáo — hỏi một câu phân tích rồi bấm <strong>Điều tra</strong>, hoặc chạy{' '}
            <strong>Kiểm tra sức khỏe dữ liệu</strong> để bắt đầu.
          </p>
        </div>
      )}

      {!loading && artifacts.length > 0 && (
        <div className="space-y-2">
          {artifacts.map((a) => (
            <button
              key={a.id}
              onClick={() => viewDetail(a.id)}
              className="w-full text-left border border-slate-200 rounded-lg p-3 hover:border-slate-300 hover:bg-slate-50 transition-colors"
            >
              <div className="flex items-center gap-2">
                <span
                  className={`inline-block px-2 py-0.5 text-[11px] font-medium rounded ${artifactTypeTone(a.type)}`}
                >
                  {artifactTypeLabel(a.type)}
                </span>
                <span className="text-sm font-medium text-slate-800 truncate">{a.title}</span>
                {a.status !== 'saved' && (
                  <span className={`px-1.5 py-0.5 text-[10px] rounded ${statusTone(a.status)}`}>
                    {statusLabel(a.status)}
                  </span>
                )}
              </div>
              {a.summary && <p className="text-xs text-slate-500 mt-1 line-clamp-2">{a.summary}</p>}
              <p className="text-[11px] text-slate-400 mt-1">
                {new Date(a.created_at).toLocaleDateString('vi-VN')} · {a.created_by || 'ORCA'}
              </p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
