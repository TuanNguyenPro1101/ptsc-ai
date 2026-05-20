import { useState } from 'react';
import { KeyRound, Loader2, X, CheckCircle2 } from 'lucide-react';
import { activateOrg } from '../api';
import type { OrgActivationResponse } from '../types';

const KEY_REGEX = /^ORCA-(STARTER|GROWTH|BUSINESS)-[A-HJ-NP-Z2-9]{8}$/;

interface Props {
  onSuccess: (result: OrgActivationResponse) => void;
  onDismiss?: () => void;
  /** When true, the modal cannot be dismissed (trial expired) */
  required?: boolean;
}

export function ActivateKeyModal({ onSuccess, onDismiss, required = false }: Props) {
  const [key, setKey] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<OrgActivationResponse | null>(null);

  const normalizedKey = key.trim().toUpperCase();
  const isValidFormat = KEY_REGEX.test(normalizedKey);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!isValidFormat) return;
    setLoading(true);
    setError(null);
    try {
      const result = await activateOrg(normalizedKey);
      setSuccess(result);
      // Brief success display, then call parent
      setTimeout(() => onSuccess(result), 1200);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes('already_redeemed') || msg.includes('already redeemed')) {
        setError('Key này đã được sử dụng bởi một tổ chức khác.');
      } else if (msg.includes('email_mismatch') || msg.includes('email mismatch')) {
        setError('Key này được cấp cho một email khác. Vui lòng liên hệ team ORCA.');
      } else if (msg.includes('key_not_found') || msg.includes('not found') || msg.includes('404')) {
        setError('Không tìm thấy key. Vui lòng kiểm tra lại.');
      } else {
        setError(msg || 'Có lỗi xảy ra. Vui lòng thử lại.');
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="w-full max-w-md rounded-2xl bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-slate-100 px-6 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-blue-100">
            <KeyRound className="h-4 w-4 text-blue-600" />
          </div>
          <div className="flex-1">
            <h2 className="text-base font-bold text-slate-900">Nhập key kích hoạt</h2>
            <p className="text-xs text-slate-500">Kích hoạt workspace ORCA Analytics của bạn</p>
          </div>
          {!required && onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              aria-label="Đóng"
              className="rounded-full p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Body */}
        <div className="px-6 py-5">
          {success ? (
            <div className="flex flex-col items-center gap-3 py-4 text-center">
              <CheckCircle2 className="h-10 w-10 text-emerald-500" />
              <p className="font-semibold text-slate-800">Kích hoạt thành công!</p>
              <p className="text-sm text-slate-500">
                Gói <span className="font-semibold capitalize">{success.tier}</span> — {success.seat_limit} thành viên
              </p>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="flex flex-col gap-4">
              <div>
                <label htmlFor="activation-key" className="mb-1.5 block text-sm font-medium text-slate-700">
                  Activation Key
                </label>
                <input
                  id="activation-key"
                  type="text"
                  value={key}
                  onChange={(e) => { setKey(e.target.value); setError(null); }}
                  placeholder="ORCA-GROWTH-XXXXXXXX"
                  autoCapitalize="characters"
                  autoComplete="off"
                  spellCheck={false}
                  className={`w-full rounded-xl border px-3.5 py-2.5 font-mono text-sm tracking-wider transition focus:outline-none focus:ring-2 focus:ring-blue-400 ${
                    key && !isValidFormat
                      ? 'border-red-300 bg-red-50'
                      : 'border-slate-200 bg-slate-50'
                  }`}
                />
                {key && !isValidFormat && (
                  <p className="mt-1 text-xs text-red-500">
                    Key phải có định dạng ORCA-TIER-XXXXXXXX (ví dụ: ORCA-GROWTH-7K3M9P2A)
                  </p>
                )}
              </div>

              {error && (
                <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={!isValidFormat || loading}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Đang kích hoạt…
                  </>
                ) : (
                  <>
                    <KeyRound className="h-4 w-4" />
                    Kích hoạt
                  </>
                )}
              </button>
            </form>
          )}
        </div>

        {/* Footer hint */}
        {!success && (
          <div className="rounded-b-2xl border-t border-slate-100 bg-slate-50 px-6 py-3">
            <p className="text-xs text-slate-400">
              Chưa có key? Liên hệ{' '}
              <a href="mailto:brian.nguyen@thegeng.com" className="font-medium text-slate-600 hover:text-blue-600">
                brian.nguyen@thegeng.com
              </a>{' '}
              ·{' '}
              <a href="tel:+84347670303" className="font-medium text-slate-600 hover:text-blue-600">
                (+84) 034.767.0303
              </a>
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
