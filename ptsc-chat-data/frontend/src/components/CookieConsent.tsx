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
      className="fixed inset-x-0 bottom-0 z-50 border-t border-slate-200 bg-white/95 px-4 py-3 shadow-lg backdrop-blur sm:flex sm:items-center sm:justify-between sm:gap-6 print:hidden"
    >
      <p className="mb-3 max-w-2xl text-[11px] leading-relaxed text-slate-600 sm:mb-0 sm:text-xs">
        ORCA dùng cookie phiên bắt buộc để duy trì đăng nhập. Chọn{' '}
        <strong>Chấp nhận tất cả</strong> để cho phép analytics ẩn danh giúp cải thiện sản phẩm.
      </p>
      <div className="flex shrink-0 gap-2">
        <button
          type="button"
          onClick={() => onAccept('necessary')}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 transition hover:bg-slate-50 sm:text-xs"
        >
          Chỉ cần thiết
        </button>
        <button
          type="button"
          onClick={() => onAccept('all')}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-semibold text-white transition hover:bg-slate-700 sm:text-xs"
        >
          Chấp nhận tất cả
        </button>
      </div>
    </div>
  );
}
