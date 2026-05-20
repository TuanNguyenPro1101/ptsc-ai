import { Loader2, RefreshCw, WifiOff } from 'lucide-react';

function formatAge(date: Date): string {
  const diffMs = Date.now() - date.getTime();
  const mins = Math.floor(diffMs / 60_000);
  if (mins < 1) return 'vừa xong';
  if (mins < 60) return `${mins} phút trước`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs} giờ trước`;
  return `${Math.floor(hrs / 24)} ngày trước`;
}

interface OfflineBannerProps {
  snapshotAt: Date | null;
  onRetry: () => void;
  isChecking?: boolean;
}

export function OfflineBanner({ snapshotAt, onRetry, isChecking = false }: OfflineBannerProps) {
  return (
    <div className="flex items-center gap-3 border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800 print:hidden">
      <WifiOff className="h-4 w-4 flex-none text-amber-500" />
      <span className="flex-1 min-w-0">
        <span className="font-semibold">Backend tạm thời không khả dụng</span>
        {snapshotAt && (
          <span className="ml-1 text-amber-600 font-normal">
            · Hiển thị dữ liệu đã lưu lúc {formatAge(snapshotAt)}
          </span>
        )}
      </span>
      <button
        type="button"
        onClick={onRetry}
        disabled={isChecking}
        className="flex-none flex items-center gap-1.5 rounded border border-amber-300 bg-white px-2.5 py-1 text-xs font-medium text-amber-700 hover:bg-amber-50 transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
      >
        {isChecking ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
        Thử lại
      </button>
    </div>
  );
}
