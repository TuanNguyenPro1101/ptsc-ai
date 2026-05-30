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
    <div className="mx-3 my-2 flex items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2 text-sm text-amber-800 print:hidden">
      <WifiOff className="h-4 w-4 flex-none text-amber-500" />
      <span className="flex-1 min-w-0 text-xs">
        <span className="font-semibold">Backend không khả dụng</span>
        {snapshotAt && (
          <span className="ml-1 text-amber-600">
            · Cache lúc {formatAge(snapshotAt)}
          </span>
        )}
      </span>
      <button
        type="button"
        onClick={onRetry}
        disabled={isChecking}
        className="flex-none flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-amber-700 hover:bg-amber-50 active:scale-95 transition-all disabled:opacity-60 disabled:cursor-not-allowed"
      >
        {isChecking ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
        Thử lại
      </button>
    </div>
  );
}
