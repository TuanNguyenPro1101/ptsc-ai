import { useEffect, useState } from 'react';

const STORAGE_KEY = 'orca_cookie_consent';

type ConsentChoice = 'all' | 'necessary' | null;

function getStoredConsent(): ConsentChoice {
  try {
    const val = localStorage.getItem(STORAGE_KEY);
    if (val === 'all' || val === 'necessary') return val;
  } catch {
    // localStorage unavailable
  }
  return null;
}

function storeConsent(choice: 'all' | 'necessary') {
  try {
    localStorage.setItem(STORAGE_KEY, choice);
  } catch {
    // ignore
  }
}

export function useCookieConsent() {
  const [consent, setConsent] = useState<ConsentChoice>(getStoredConsent);

  const accept = (choice: 'all' | 'necessary') => {
    storeConsent(choice);
    setConsent(choice);
  };

  const revoke = () => {
    try { localStorage.removeItem(STORAGE_KEY); } catch { /* ignore */ }
    setConsent(null);
  };

  return { consent, accept, revoke };
}

interface CookieConsentBannerProps {
  onAccept: (choice: 'all' | 'necessary') => void;
}

export function CookieConsentBanner({ onAccept }: CookieConsentBannerProps) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setVisible(true), 400);
    return () => clearTimeout(timer);
  }, []);

  if (!visible) return null;

  return (
    <div
      role="dialog"
      aria-label="Cookie consent"
      className="fixed bottom-0 left-0 right-0 z-50 border-t border-slate-200 bg-white px-4 py-3 shadow-lg sm:flex sm:items-center sm:justify-between sm:gap-6 print:hidden"
    >
      <p className="text-xs text-slate-600 leading-relaxed mb-3 sm:mb-0 max-w-2xl">
        ORCA dùng cookie phiên làm việc để duy trì đăng nhập (bắt buộc). Bằng cách nhấn{' '}
        <strong>Chấp nhận tất cả</strong>, bạn đồng ý cho phép cookie phân tích ẩn danh giúp cải
        thiện sản phẩm. Bạn có thể thay đổi lựa chọn bất kỳ lúc nào.
      </p>
      <div className="flex shrink-0 gap-2">
        <button
          type="button"
          onClick={() => onAccept('necessary')}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
        >
          Chỉ cần thiết
        </button>
        <button
          type="button"
          onClick={() => onAccept('all')}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-700"
        >
          Chấp nhận tất cả
        </button>
      </div>
    </div>
  );
}
