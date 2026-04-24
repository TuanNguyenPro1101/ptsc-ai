import { QueryResponse } from '../types';
import { Zap, Clock } from 'lucide-react';

export function ExplainBadge({ data }: { data: QueryResponse }) {
  return (
    <div className="flex items-center gap-3 mt-1 ml-2 text-xs text-gray-400">
      <div className="flex items-center gap-1" title="Thời gian phản hồi">
        <Clock className="w-3 h-3" />
        <span>{data.latency_ms}ms</span>
      </div>
      {data.cached && (
        <div className="flex items-center gap-1 text-green-600" title="Được phục vụ từ Cache">
          <Zap className="w-3 h-3" />
          <span>Cached</span>
        </div>
      )}
    </div>
  );
}
