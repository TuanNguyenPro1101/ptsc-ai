import { useEffect, useState } from 'react';
import { FileText, Loader2 } from 'lucide-react';
import { exportArtifactAsHtml, listPmoDepartments, runPmoMeetingBrief } from '../api';

export function PmoMeetingBriefButton() {
  const [open, setOpen] = useState(false);
  const [departments, setDepartments] = useState<string[]>([]);
  const [department, setDepartment] = useState('');
  const [loadingDepartments, setLoadingDepartments] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState<{ id: string; title: string } | null>(null);

  useEffect(() => {
    if (!open) { setCreated(null); return; }
    if (departments.length > 0) return;
    setLoadingDepartments(true);
    setError('');
    listPmoDepartments()
      .then((result) => {
        setDepartments(result.departments || []);
        setDepartment(result.departments?.[0] || '');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Không tải được danh sách Ban.'))
      .finally(() => setLoadingDepartments(false));
  }, [open, departments.length]);

  const run = async () => {
    if (!department) return;
    setRunning(true);
    setError('');
    try {
      const result = await runPmoMeetingBrief(department);
      setCreated({ id: result.artifact_id, title: result.title });
      // The export opens a blob in a new tab, which a pop-up blocker can swallow
      // without a trace. Keep the panel open with a confirmation and a retry link
      // so the report is never silently "nothing happened".
      await exportArtifactAsHtml(result.artifact_id).catch(() => undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không tạo được báo cáo giao ban.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="relative flex-none">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
      >
        <FileText className="h-3.5 w-3.5" /> Báo cáo giao ban
      </button>
      {open && (
        <div className="absolute right-0 top-full z-30 mt-2 w-80 rounded-xl border border-slate-200 bg-white p-3 shadow-xl">
          <p className="text-xs font-semibold text-slate-800">Chọn Ban/đơn vị chủ trì</p>
          {loadingDepartments ? (
            <div className="mt-3 flex items-center gap-2 text-xs text-slate-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Đang tải danh sách...
            </div>
          ) : (
            <>
              <select
                aria-label="Ban/đơn vị chủ trì"
                value={department}
                onChange={(event) => setDepartment(event.target.value)}
                className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-700"
              >
                {departments.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
              <button
                type="button"
                onClick={run}
                disabled={!department || running}
                className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
              >
                {running && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {running ? 'Đang tạo báo cáo...' : 'Tạo báo cáo'}
              </button>
            </>
          )}
          {created && !error && (
            <div className="mt-3 rounded-lg bg-emerald-50 px-2.5 py-2 text-xs text-emerald-900">
              <p className="font-semibold">Đã tạo báo cáo</p>
              <p className="mt-0.5 leading-relaxed">{created.title}</p>
              <p className="mt-1 leading-relaxed text-emerald-800">
                Báo cáo đã lưu trong Workspace → Báo cáo.{' '}
                <button
                  type="button"
                  onClick={() => exportArtifactAsHtml(created.id).catch(() => undefined)}
                  className="font-semibold underline underline-offset-2"
                >
                  Mở lại bản in
                </button>
                {' '}nếu trình duyệt đã chặn tab mới.
              </p>
            </div>
          )}
          {error && <p className="mt-2 text-xs leading-relaxed text-red-600">{error}</p>}
        </div>
      )}
    </div>
  );
}
