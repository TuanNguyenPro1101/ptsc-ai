import { useEffect, useRef } from 'react';

interface Props {
  templateName: string;
  onClose: () => void;
}

export default function ContactSalesModal({ templateName, onClose }: Props) {
  const backdropRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  function handleBackdropClick(e: React.MouseEvent) {
    if (e.target === backdropRef.current) onClose();
  }

  return (
    <div
      ref={backdropRef}
      onClick={handleBackdropClick}
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 px-4 backdrop-blur-sm"
    >
      <div className="w-full max-w-md rounded-2xl bg-paper shadow-xl">
        <div className="border-b border-slate-100 px-6 py-5">
          <div className="mb-1 flex items-center gap-2">
            <span className="rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-700">
              ⚠ Regulated
            </span>
          </div>
          <h2 className="text-base font-bold text-ink">Enterprise deployment required</h2>
        </div>

        <div className="px-6 py-5">
          <p className="text-sm leading-relaxed text-slate-700">
            Template <span className="font-semibold">{templateName}</span> dành cho các tổ chức trong ngành tài chính — tài khoản của bạn cần được cấu hình Enterprise với đầy đủ compliance (NĐ13, encryption at rest, audit log).
          </p>
          <p className="mt-3 text-sm leading-relaxed text-slate-700">
            Vui lòng liên hệ đội ngũ ORCA để được tư vấn và triển khai:
          </p>
          <div className="mt-4 space-y-2.5">
            <a
              href="mailto:brian.nguyen@thegeng.com"
              className="flex items-center gap-3 rounded-xl border border-slate-200 px-4 py-3 text-sm transition hover:border-rail hover:bg-slate-50"
            >
              <span className="text-rail">✉</span>
              <span className="font-medium text-ink">brian.nguyen@thegeng.com</span>
            </a>
            <a
              href="tel:+84347670303"
              className="flex items-center gap-3 rounded-xl border border-slate-200 px-4 py-3 text-sm transition hover:border-rail hover:bg-slate-50"
            >
              <span className="text-rail">☎</span>
              <span className="font-medium text-ink">+84 347 670 303</span>
            </a>
          </div>
        </div>

        <div className="flex justify-end border-t border-slate-100 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl bg-rail px-4 py-2 text-sm font-semibold text-orca-amber transition hover:bg-rail/90"
          >
            Đã hiểu
          </button>
        </div>
      </div>
    </div>
  );
}
