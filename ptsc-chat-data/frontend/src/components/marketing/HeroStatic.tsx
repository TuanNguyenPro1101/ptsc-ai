interface Props {
  lang: 'vi' | 'en';
}

const DEMO_URL_LABEL = 'orca.thegeng.com/dashboard — Q2 review';

export default function HeroStatic({ lang }: Props) {
  return (
    <div className="relative w-full max-w-md overflow-hidden rounded-2xl border border-slate-200 bg-paper shadow-xl">
      <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-4 py-2.5">
        <div className="flex gap-1.5">
          <span className="h-3 w-3 rounded-full bg-red-400" />
          <span className="h-3 w-3 rounded-full bg-yellow-400" />
          <span className="h-3 w-3 rounded-full bg-green-400" />
        </div>
        <span className="flex-1 text-center text-[11px] text-slate-400">{DEMO_URL_LABEL}</span>
        <span className="text-[11px] text-emerald-500">● live</span>
      </div>
      <img
        src="/hero-demo-static.png"
        alt={lang === 'vi' ? 'ORCA phân tích dữ liệu doanh nghiệp' : 'ORCA business data analytics demo'}
        className="w-full object-cover"
        width={448}
        height={280}
        loading="eager"
        decoding="async"
      />
      <div className="border-t border-slate-100 px-4 py-2.5 text-[11px] text-slate-500">
        {lang === 'vi'
          ? '✓ Đã trả lời · 1.6s · SQL có thể xem · 3 trích dẫn'
          : '✓ Answered · 1.6s · SQL inspectable · 3 citations'}
      </div>
    </div>
  );
}
