interface Step {
  name: string;
  sub: string;
}

interface WizardSidebarProps {
  steps: Step[];
  activeIndex: number;
  completedIndices: Set<number>;
}

export default function WizardSidebar({ steps, activeIndex, completedIndices }: WizardSidebarProps) {
  return (
    <aside className="hidden w-56 flex-shrink-0 lg:block">
      {/* Brand mark */}
      <div className="mb-8 flex items-center gap-2">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-[11px] font-black tracking-tight text-amber-400">
          ORCA
        </div>
        <span className="text-sm font-bold text-slate-900">
          orca<sup className="text-[9px]">AI</sup>
        </span>
      </div>

      {/* Step list */}
      <ol className="space-y-1">
        {steps.map((step, i) => {
          const done = completedIndices.has(i);
          const active = i === activeIndex;

          return (
            <li key={i} className="flex items-start gap-3">
              {/* Connector line */}
              <div className="flex flex-col items-center">
                <div
                  className={`flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-full text-[11px] font-bold transition-colors ${
                    active
                      ? 'bg-slate-900 text-white'
                      : done
                      ? 'bg-emerald-500 text-white'
                      : 'border border-slate-200 bg-white text-slate-400'
                  }`}
                >
                  {done ? '✓' : i + 1}
                </div>
                {i < steps.length - 1 && (
                  <div className={`mt-1 h-6 w-px ${done ? 'bg-emerald-300' : 'bg-slate-200'}`} />
                )}
              </div>

              {/* Label */}
              <div className={`pb-6 pt-0.5 ${i === steps.length - 1 ? 'pb-0' : ''}`}>
                <p className={`text-sm font-semibold leading-tight ${active ? 'text-slate-900' : done ? 'text-emerald-700' : 'text-slate-400'}`}>
                  {step.name}
                </p>
                {(active || done) && (
                  <p className={`mt-0.5 text-[11px] leading-snug ${active ? 'text-slate-500' : 'text-emerald-600'}`}>
                    {step.sub}
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}
