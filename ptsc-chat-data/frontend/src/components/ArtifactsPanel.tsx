import { useState, useEffect, useCallback } from 'react';
import { listArtifacts, getArtifact, archiveArtifact as archiveArtifactApi, exportArtifactAsHtml } from '../api';
import type { ArtifactSummary, ArtifactDetail } from '../types';
import { ArtifactDetailView } from './ArtifactDetail';

export function ArtifactsPanel() {
  const [artifacts, setArtifacts] = useState<ArtifactSummary[]>([]);
  const [selected, setSelected] = useState<ArtifactDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<string>('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await listArtifacts(filter || undefined);
      setArtifacts(data.artifacts || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể tải danh sách báo cáo.');
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => { load(); }, [load]);

  const viewDetail = async (id: string) => {
    try {
      const data = await getArtifact(id);
      setSelected(data);
    } catch {
      setError('Không thể tải chi tiết báo cáo.');
    }
  };

  const handleArchive = async (id: string) => {
    try {
      await archiveArtifactApi(id);
      load();
      if (selected?.id === id) setSelected(null);
    } catch {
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

  const typeLabel = (type: string) => {
    if (type === 'data_health') return 'Sức khỏe dữ liệu';
    if (type === 'investigation') return 'Điều tra';
    if (type === 'import_plan') return 'Kế hoạch import';
    if (type === 'web_fusion') return 'Nguồn web';
    if (type === 'pmo_meeting_brief') return 'Báo cáo giao ban';
    return type;
  };

  const typeTone = (type: string) => {
    if (type === 'data_health') return 'bg-emerald-100 text-emerald-800';
    if (type === 'web_fusion') return 'bg-violet-100 text-violet-800';
    if (type === 'import_plan') return 'bg-amber-100 text-amber-800';
    return 'bg-blue-100 text-blue-800';
  };

  return (
    <div className="p-4 space-y-4 max-w-4xl mx-auto">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-slate-800">Báo cáo</h2>
      </div>

      <div className="flex gap-2">
        {(['', 'investigation', 'data_health', 'web_fusion', 'import_plan', 'pmo_meeting_brief'] as const).map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={`px-3 py-1 text-xs rounded-full transition-colors ${
              filter === f
                ? 'bg-slate-800 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            {f === '' ? 'Tất cả' : typeLabel(f)}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={load} className="text-xs underline ml-2">Thử lại</button>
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
                  className={`inline-block px-2 py-0.5 text-[11px] font-medium rounded ${typeTone(a.type)}`}
                >
                  {typeLabel(a.type)}
                </span>
                <span className="text-sm font-medium text-slate-800 truncate">{a.title}</span>
                {a.status !== 'saved' && (
                  <span className="px-1.5 py-0.5 text-[10px] bg-slate-200 text-slate-600 rounded">
                    {a.status === 'pending' ? 'Đang chạy' : a.status === 'failed' ? 'Lỗi' : 'Đã lưu trữ'}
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
