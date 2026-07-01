import { useState, useEffect, useCallback } from 'react';
import {
  listOrgMemory,
  createOrgMemoryEntry,
  updateOrgMemoryEntry,
  approveOrgMemoryEntry,
  deleteOrgMemoryEntry,
  deprecateOrgMemoryEntry,
  exportOrgMemory,
} from '../api';
import type { OrgMemoryEntry } from '../types';

const CATEGORY_LABELS: Record<string, string> = {
  glossary: 'Thuật ngữ',
  entity_alias: 'Tên gọi (alias)',
  metric_definition: 'Định nghĩa KPI',
};

const STATUS_LABELS: Record<string, string> = {
  proposed: 'Đề xuất',
  approved: 'Đã duyệt',
  deprecated: 'Ngưng',
};

const STATUS_COLORS: Record<string, string> = {
  proposed: 'bg-amber-100 text-amber-800',
  approved: 'bg-emerald-100 text-emerald-800',
  deprecated: 'bg-slate-200 text-slate-500',
};

const SOURCE_LABELS: Record<string, string> = {
  template_seed: 'Mẫu ngành',
  feedback_dislike: 'Từ phản hồi',
};

interface Props {
  isAdmin: boolean;
}

export function OrgGlossaryPanel({ isAdmin }: Props) {
  const [entries, setEntries] = useState<OrgMemoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [catFilter, setCatFilter] = useState<string>('');
  const [showForm, setShowForm] = useState(false);
  const [formCategory, setFormCategory] = useState<string>('glossary');
  const [formKey, setFormKey] = useState('');
  const [formValue, setFormValue] = useState('');
  const [formAliases, setFormAliases] = useState('');
  const [formFormula, setFormFormula] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = await listOrgMemory(catFilter ? { category: catFilter } : undefined);
      setEntries(data.entries || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể tải dữ liệu.');
    } finally {
      setLoading(false);
    }
  }, [catFilter]);

  useEffect(() => { load(); }, [load]);

  const handleCreate = async () => {
    if (!formKey.trim()) return;
    setSubmitting(true);
    try {
      await createOrgMemoryEntry({
        category: formCategory,
        key: formKey.trim(),
        value: formValue.trim(),
        aliases: formAliases ? formAliases.split(',').map((s) => s.trim()).filter(Boolean) : undefined,
        formula_expression: formCategory === 'metric_definition' ? formFormula.trim() : '',
        value_type: 'kpi_key',
      });
      setShowForm(false);
      setFormKey('');
      setFormValue('');
      setFormAliases('');
      setFormFormula('');
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể tạo mục.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleExport = async () => {
    try {
      const data = await exportOrgMemory();
      const blob = new Blob([JSON.stringify(data.entries || [], null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'orca-tu-dien.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể xuất từ điển.');
    }
  };

  const handleApprove = async (id: string) => {
    try {
      await approveOrgMemoryEntry(id);
      load();
    } catch {
      setError('Không thể duyệt.');
    }
  };

  const handleDeprecate = async (id: string) => {
    try {
      await deprecateOrgMemoryEntry(id);
      load();
    } catch {
      setError('Không thể ngưng.');
    }
  };

  const handleUpdate = async (
    id: string,
    payload: { key?: string; value?: string; aliases?: string[] }
  ) => {
    try {
      await updateOrgMemoryEntry(id, payload);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể cập nhật mục.');
      throw e;
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteOrgMemoryEntry(id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Không thể xóa mục.');
      throw e;
    }
  };

  if (!isAdmin) {
    return (
      <div className="p-8 text-center">
        <p className="text-slate-500 text-sm">Chỉ admin mới có quyền quản lý từ điển doanh nghiệp.</p>
      </div>
    );
  }

  const proposedFromFeedback = entries.filter(
    (e) => e.status === 'proposed' && e.source === 'feedback_dislike'
  );
  const otherEntries = entries.filter(
    (e) => !(e.status === 'proposed' && e.source === 'feedback_dislike')
  );

  const approved = entries.filter((e) => e.status === 'approved');
  const approvedCount = approved.length;
  const countByCat = (cat: string) => approved.filter((e) => e.category === cat).length;

  return (
    <div className="p-4 space-y-4 max-w-4xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-800">Từ điển doanh nghiệp</h2>
          {approvedCount > 0 && (
            <p className="text-xs text-slate-500 mt-0.5">
              ORCA đã học {approvedCount} mục · {countByCat('glossary')} thuật ngữ · {countByCat('metric_definition')} định nghĩa KPI · {countByCat('entity_alias')} bí danh
            </p>
          )}
        </div>
        <div className="flex gap-2">
          {approvedCount > 0 && (
            <button
              onClick={handleExport}
              className="px-3 py-1.5 text-xs font-medium border border-slate-300 text-slate-600 rounded-md hover:bg-slate-50 transition-colors"
            >
              Xuất từ điển
            </button>
          )}
          <button
            onClick={() => setShowForm(!showForm)}
            className="px-3 py-1.5 text-xs font-medium bg-slate-800 text-white rounded-md hover:bg-slate-700 transition-colors"
          >
            + Thêm
          </button>
        </div>
      </div>

      {/* Category filter */}
      <div className="flex gap-2 flex-wrap">
        {['', 'glossary', 'entity_alias', 'metric_definition'].map((c) => (
          <button
            key={c}
            onClick={() => setCatFilter(c)}
            className={`px-3 py-1 text-xs rounded-full transition-colors ${
              catFilter === c
                ? 'bg-slate-800 text-white'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            {c === '' ? 'Tất cả' : CATEGORY_LABELS[c] || c}
          </button>
        ))}
      </div>

      {/* Create form */}
      {showForm && (
        <div className="border border-slate-200 rounded-lg p-4 bg-slate-50 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-[11px] text-slate-500 block mb-0.5">Loại</label>
              <select
                value={formCategory}
                onChange={(e) => setFormCategory(e.target.value)}
                className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md"
              >
                <option value="glossary">Thuật ngữ</option>
                <option value="entity_alias">Tên gọi (alias)</option>
                <option value="metric_definition">Định nghĩa KPI</option>
              </select>
            </div>
            <div>
              <label className="text-[11px] text-slate-500 block mb-0.5">Từ khóa</label>
              <input
                value={formKey}
                onChange={(e) => setFormKey(e.target.value)}
                placeholder="vd: tồn đọng"
                className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-cyan-300"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-500 block mb-0.5">Giá trị / Định nghĩa</label>
              <input
                value={formValue}
                onChange={(e) => setFormValue(e.target.value)}
                placeholder="vd: backlog_value"
                className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-cyan-300"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-500 block mb-0.5">Aliases (phân cách bằng dấu phẩy)</label>
              <input
                value={formAliases}
                onChange={(e) => setFormAliases(e.target.value)}
                placeholder="vd: tồn đọng, backlog"
                className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-cyan-300"
              />
            </div>
            {formCategory === 'metric_definition' && (
              <div className="sm:col-span-2">
                <label className="text-[11px] text-slate-500 block mb-0.5">Công thức (SQL, tùy chọn)</label>
                <textarea
                  value={formFormula}
                  onChange={(e) => setFormFormula(e.target.value)}
                  placeholder="vd: SUM(ar) / NULLIF(SUM(revenue), 0) * 30"
                  rows={2}
                  className="w-full px-2 py-1.5 text-sm border border-slate-200 rounded-md font-mono focus:outline-none focus:ring-1 focus:ring-cyan-300"
                />
                <p className="text-[10px] text-slate-400 mt-0.5">
                  Ưu tiên dùng công thức của bạn khi tính KPI này (gợi ý cho AI, không thay thế cứng).
                </p>
              </div>
            )}
          </div>
          <div className="flex gap-2">
            <button
              onClick={handleCreate}
              disabled={submitting || !formKey.trim()}
              className="px-3 py-1.5 text-xs font-medium bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50 transition-colors"
            >
              {submitting ? 'Đang tạo...' : 'Tạo mới'}
            </button>
            <button
              onClick={() => setShowForm(false)}
              className="px-3 py-1.5 text-xs font-medium border border-slate-300 text-slate-600 rounded-md hover:bg-slate-50 transition-colors"
            >
              Hủy
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={load} className="text-xs underline ml-2">Thử lại</button>
        </div>
      )}

      {/* Proposed from feedback section */}
      {proposedFromFeedback.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-xs font-medium text-amber-700 uppercase tracking-wide">
            Đề xuất từ phản hồi ({proposedFromFeedback.length})
          </h3>
          {proposedFromFeedback.map((entry) => (
            <EntryRow
              key={entry.id}
              entry={entry}
              onApprove={handleApprove}
              onUpdate={handleUpdate}
              onDelete={handleDelete}
              onDeprecate={handleDeprecate}
            />
          ))}
        </div>
      )}

      {loading && (
        <div className="space-y-2">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-14 bg-slate-100 rounded-lg animate-pulse" />
          ))}
        </div>
      )}

      {!loading && otherEntries.length === 0 && proposedFromFeedback.length === 0 && (
        <div className="text-center py-8">
          <p className="text-slate-500 text-sm">
            Chưa có thuật ngữ nào — bấm <strong>+ Thêm</strong> để dạy ORCA hiểu thuật ngữ riêng của doanh nghiệp bạn.
          </p>
        </div>
      )}

      {otherEntries.length > 0 && (
        <div className="space-y-2">
          {otherEntries.map((entry) => (
            <EntryRow
              key={entry.id}
              entry={entry}
              onApprove={handleApprove}
              onUpdate={handleUpdate}
              onDelete={handleDelete}
              onDeprecate={handleDeprecate}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function EntryRow({
  entry,
  onApprove,
  onUpdate,
  onDelete,
  onDeprecate,
}: {
  entry: OrgMemoryEntry;
  onApprove: (id: string) => void;
  onUpdate: (id: string, payload: { key?: string; value?: string; aliases?: string[] }) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onDeprecate: (id: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [draftKey, setDraftKey] = useState(entry.key);
  const [draftValue, setDraftValue] = useState(entry.value || '');
  const [draftAliases, setDraftAliases] = useState((entry.aliases || []).join(', '));

  useEffect(() => {
    setDraftKey(entry.key);
    setDraftValue(entry.value || '');
    setDraftAliases((entry.aliases || []).join(', '));
    setEditing(false);
  }, [entry.id, entry.key, entry.value, entry.aliases]);

  const saveEdit = async () => {
    if (!draftKey.trim()) return;
    setSaving(true);
    try {
      await onUpdate(entry.id, {
        key: draftKey.trim(),
        value: draftValue.trim(),
        aliases: draftAliases
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
      });
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  const removeEntry = async () => {
    const confirmed = typeof window === 'undefined'
      || typeof window.confirm !== 'function'
      || window.confirm(`Xóa mục "${entry.key}" khỏi từ điển doanh nghiệp?`);
    if (!confirmed) return;
    setSaving(true);
    try {
      await onDelete(entry.id);
    } finally {
      setSaving(false);
    }
  };

  const sourceLabel = SOURCE_LABELS[entry.source] || '';

  if (editing) {
    return (
      <div className="border border-cyan-200 rounded-lg p-3 bg-cyan-50/60 space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="text-[11px] text-slate-500">
            Từ khóa
            <input
              value={draftKey}
              onChange={(e) => setDraftKey(e.target.value)}
              className="mt-1 w-full rounded-md border border-cyan-200 bg-white px-2 py-1.5 text-sm text-slate-700 focus:outline-none focus:ring-1 focus:ring-cyan-300"
            />
          </label>
          <label className="text-[11px] text-slate-500">
            Aliases
            <input
              value={draftAliases}
              onChange={(e) => setDraftAliases(e.target.value)}
              className="mt-1 w-full rounded-md border border-cyan-200 bg-white px-2 py-1.5 text-sm text-slate-700 focus:outline-none focus:ring-1 focus:ring-cyan-300"
            />
          </label>
        </div>
        <label className="block text-[11px] text-slate-500">
          Giá trị / Định nghĩa
          <input
            value={draftValue}
            onChange={(e) => setDraftValue(e.target.value)}
            className="mt-1 w-full rounded-md border border-cyan-200 bg-white px-2 py-1.5 text-sm text-slate-700 focus:outline-none focus:ring-1 focus:ring-cyan-300"
          />
        </label>
        <div className="flex gap-2">
          <button
            onClick={saveEdit}
            disabled={saving || !draftKey.trim()}
            className="px-3 py-1.5 text-xs font-medium bg-cyan-700 text-white rounded-md hover:bg-cyan-800 disabled:opacity-50 transition-colors"
          >
            {saving ? 'Đang lưu...' : 'Lưu'}
          </button>
          <button
            onClick={() => setEditing(false)}
            disabled={saving}
            className="px-3 py-1.5 text-xs font-medium border border-slate-300 text-slate-600 rounded-md hover:bg-white transition-colors"
          >
            Hủy
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="border border-slate-200 rounded-lg p-3 flex items-center gap-3 hover:bg-slate-50 transition-colors">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
            {CATEGORY_LABELS[entry.category] || entry.category}
          </span>
          <span className={`text-[11px] px-1.5 py-0.5 rounded ${STATUS_COLORS[entry.status] || ''}`}>
            {STATUS_LABELS[entry.status] || entry.status}
          </span>
          {sourceLabel && (
            <span className="text-[11px] px-1.5 py-0.5 rounded bg-cyan-100 text-cyan-800">
              {sourceLabel}
            </span>
          )}
        </div>
        <p className="text-sm font-medium text-slate-800 mt-0.5 truncate">{entry.key}</p>
        {entry.value && <p className="text-xs text-slate-500 truncate">{entry.value}</p>}
        {!!entry.aliases?.length && (
          <p className="text-[11px] text-slate-400 mt-1 truncate">
            Alias: {entry.aliases.join(', ')}
          </p>
        )}
      </div>
      <div className="flex gap-1.5 flex-none">
        {entry.status === 'proposed' && (
          <button
            onClick={() => onApprove(entry.id)}
            className="px-2 py-1 text-[11px] font-medium bg-emerald-600 text-white rounded hover:bg-emerald-700 transition-colors"
          >
            Duyệt
          </button>
        )}
        <button
          onClick={() => setEditing(true)}
          disabled={saving}
          className="px-2 py-1 text-[11px] font-medium border border-cyan-200 text-cyan-700 rounded hover:bg-cyan-50 transition-colors"
        >
          Sửa
        </button>
        <button
          onClick={removeEntry}
          disabled={saving}
          className="px-2 py-1 text-[11px] font-medium border border-rose-200 text-rose-700 rounded hover:bg-rose-50 transition-colors"
        >
          Xóa
        </button>
        {entry.status !== 'deprecated' && (
          <button
            onClick={() => onDeprecate(entry.id)}
            className="px-2 py-1 text-[11px] font-medium border border-slate-300 text-slate-500 rounded hover:bg-slate-100 transition-colors"
          >
            Ngưng
          </button>
        )}
      </div>
    </div>
  );
}
