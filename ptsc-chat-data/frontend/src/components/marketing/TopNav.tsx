import { useState } from 'react';

interface TopNavProps {
  lang: 'vi' | 'en';
  setLang: (lang: 'vi' | 'en') => void;
  onCta: () => void;
  onSignIn: () => void;
  transparent?: boolean;
}

export default function TopNav({ lang, setLang, onCta, onSignIn, transparent }: TopNavProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  const navBg = transparent
    ? 'bg-transparent border-transparent'
    : 'bg-paper/95 border-b border-slate-100 backdrop-blur-sm';

  return (
    <nav className={`sticky top-0 z-40 ${navBg}`}>
      <div className="mx-auto flex max-w-7xl items-center gap-6 px-5 py-3.5">
        {/* Brand */}
        <a href="/" className="flex items-center gap-2 flex-shrink-0">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rail text-[11px] font-black tracking-tight text-orca-amber">
            ORCA
          </div>
          <span className="text-sm font-bold text-ink">
            orca<sup className="text-[9px]">AI</sup>
          </span>
        </a>

        {/* Desktop links */}
        <div className="hidden items-center gap-5 md:flex">
          <a href="#product" className="text-sm text-slate-600 transition hover:text-ink">
            {lang === 'vi' ? 'Sản phẩm' : 'Product'}
          </a>
          <a href="#industries" className="text-sm text-slate-600 transition hover:text-ink">
            {lang === 'vi' ? 'Ngành' : 'Industries'}
          </a>
          <a href="#trust" className="text-sm text-slate-600 transition hover:text-ink">
            {lang === 'vi' ? 'Minh bạch' : 'Trust'}
          </a>
          <a href="#pricing" className="text-sm text-slate-600 transition hover:text-ink">
            {lang === 'vi' ? 'Giá' : 'Pricing'}
          </a>
          <a href="#" className="text-sm text-slate-600 transition hover:text-ink">
            Docs
          </a>
        </div>

        <div className="flex-1" />

        {/* Lang toggle */}
        <div className="hidden items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 md:flex">
          <button
            onClick={() => setLang('vi')}
            aria-current={lang === 'vi' ? 'true' : undefined}
            className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${lang === 'vi' ? 'bg-white text-ink shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
          >
            VI
          </button>
          <button
            onClick={() => setLang('en')}
            aria-current={lang === 'en' ? 'true' : undefined}
            className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${lang === 'en' ? 'bg-white text-ink shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
          >
            EN
          </button>
        </div>

        <button
          onClick={onSignIn}
          className="hidden text-sm font-semibold text-slate-600 transition hover:text-ink md:block"
        >
          {lang === 'vi' ? 'Đăng nhập' : 'Sign in'}
        </button>

        <button
          onClick={onCta}
          className="hidden rounded-xl bg-rail px-4 py-2 text-sm font-semibold text-orca-amber transition hover:bg-rail/90 md:block"
        >
          {lang === 'vi' ? 'Dùng thử 14 ngày' : 'Start 14-day trial'} →
        </button>

        {/* Mobile hamburger */}
        <button
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 md:hidden"
          onClick={() => setMenuOpen(!menuOpen)}
          aria-label="Menu"
        >
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
            {menuOpen
              ? <path d="M14 4L4 14M4 4l10 10" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>
              : <path d="M3 5h12M3 9h12M3 13h12" stroke="currentColor" strokeWidth="2" strokeLinecap="round"/>}
          </svg>
        </button>
      </div>

      {/* Mobile menu */}
      {menuOpen && (
        <div className="border-t border-slate-100 bg-paper px-5 pb-4 md:hidden">
          <div className="flex flex-col gap-3 pt-3">
            {['#product', '#industries', '#trust', '#pricing'].map((href, i) => (
              <a
                key={href}
                href={href}
                onClick={() => setMenuOpen(false)}
                className="text-sm font-medium text-slate-700"
              >
                {['Product', 'Industries', 'Trust', 'Pricing'][i]}
              </a>
            ))}
            <div className="flex gap-2 pt-2">
              <button
                onClick={onSignIn}
                className="flex-1 rounded-xl border border-slate-200 py-2 text-sm font-semibold text-slate-700"
              >
                {lang === 'vi' ? 'Đăng nhập' : 'Sign in'}
              </button>
              <button
                onClick={onCta}
                className="flex-1 rounded-xl bg-rail py-2 text-sm font-semibold text-orca-amber"
              >
                {lang === 'vi' ? 'Dùng thử' : 'Try free'}
              </button>
            </div>
          </div>
        </div>
      )}
    </nav>
  );
}
