import { useEffect, useState } from 'react';

interface Props {
  lang: 'vi' | 'en';
}

const BARS = [62, 48, 88, 71, 95, 54, 78];
const DEMO_URL_LABEL = 'orca.thegeng.com/dashboard — Q2 review';

export default function HeroAnimation({ lang }: Props) {
  const [phase, setPhase] = useState(0);

  useEffect(() => {
    const id = setInterval(() => {
      setPhase((p) => (p + 1) % 6);
    }, 2200);
    return () => clearInterval(id);
  }, []);

  return (
    <div className="relative w-full max-w-md overflow-hidden rounded-2xl border border-slate-200 bg-paper shadow-xl min-h-[380px]">
      {/* Title bar */}
      <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50 px-4 py-2.5">
        <div className="flex gap-1.5">
          <span className="h-3 w-3 rounded-full bg-red-400" />
          <span className="h-3 w-3 rounded-full bg-yellow-400" />
          <span className="h-3 w-3 rounded-full bg-green-400" />
        </div>
        <span className="flex-1 text-center text-[11px] text-slate-400">{DEMO_URL_LABEL}</span>
        <span className="text-[11px] text-emerald-500">● live</span>
      </div>

      {/* Chat body */}
      <div className="flex flex-col gap-3 p-4 text-sm">
        {/* User question */}
        <div>
          <div className="mb-1 text-[10px] font-bold uppercase tracking-widest text-slate-400">
            {lang === 'vi' ? 'BẠN' : 'YOU'} · 10:42
          </div>
          <div className="rounded-xl rounded-tl-sm bg-slate-100 px-3 py-2 text-slate-800">
            {lang === 'vi'
              ? 'So sánh doanh thu Q1 theo region và cho mình biết region nào dưới kế hoạch.'
              : 'Compare Q1 revenue by region and tell me which regions are below plan.'}
          </div>
        </div>

        {/* ORCA processing */}
        {phase >= 1 && (
          <div>
            <div className="mb-1 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-400">
              <span className="h-1.5 w-1.5 rounded-full bg-orca-amber" />
              ORCA
            </div>
            <div className="font-mono text-[11px] text-slate-500">
              {phase === 1 && (
                <span className="flex items-center gap-1">
                  {lang === 'vi' ? 'Đang lên kế hoạch truy vấn' : 'Planning query'}
                  <span className="animate-pulse">▌</span>
                </span>
              )}
              {phase === 2 && (
                <span className="flex items-center gap-1">
                  {lang === 'vi' ? 'Đang chạy SQL · 4 bảng · 12 dòng' : 'Running SQL · 4 tables · 12 rows'}
                  <span className="animate-pulse">▌</span>
                </span>
              )}
              {phase >= 3 && (
                <span className="text-emerald-600">
                  ✓ {lang === 'vi' ? 'Đã trả lời · 1.6s · 1,840 tok · $0.003' : 'Answered · 1.6s · 1,840 tok · $0.003'}
                </span>
              )}
            </div>
          </div>
        )}

        {/* Answer */}
        {phase >= 3 && (
          <div className="rounded-xl border border-slate-100 bg-canvas px-3 py-3">
            <div className="mb-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-400">
              {lang === 'vi' ? 'Doanh thu Q1 theo region' : 'Q1 revenue by region'}
            </div>
            <p className="text-[13px] leading-relaxed text-ink">
              {lang === 'vi' ? (
                <><strong>3 / 6 region đạt kế hoạch</strong>. <mark className="bg-amber-100">HCMC dẫn đầu</mark> ở 118% plan; <strong>Cần Thơ tụt</strong> còn 81% do 2 lô hàng F&B trễ tuần 11.</>
              ) : (
                <><strong>3 of 6 regions on plan</strong>. <mark className="bg-amber-100">HCMC leads</mark> at 118%; <strong>Cần Thơ trails</strong> at 81% from 2 F&B shipments missed in week 11.</>
              )}
            </p>

            {/* Mini bar chart */}
            <div className="mt-3 flex items-end gap-1" style={{ height: 56 }}>
              {BARS.map((h, i) => (
                <div
                  key={i}
                  className="flex-1 rounded-sm transition-all duration-500"
                  style={{
                    height: phase >= 4 ? `${h * 0.58}px` : '4px',
                    background: i === 5 ? '#f87171' : i === 0 ? '#34d399' : 'var(--color-orca-amber, #f2c14e)',
                    opacity: phase >= 5 ? 0.9 : 0.55,
                    transitionDelay: `${i * 60}ms`,
                  }}
                />
              ))}
            </div>

            <div className="mt-2 flex justify-between text-[10px] text-slate-400">
              <span>{lang === 'vi' ? '› 3 trích dẫn · SQL có thể xem' : '› 3 citations · SQL inspectable'}</span>
              <span>1.6s · cache miss</span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
