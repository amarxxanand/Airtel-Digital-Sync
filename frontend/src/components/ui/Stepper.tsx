import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface StepperStep { key: string; label: string }

/** Presentational stepper. current = index of active step; -1 = none started; steps.length = all done. */
export function Stepper({ steps, current, compact, ariaLabel = 'Progress', className }: { steps: StepperStep[]; current: number; compact?: boolean; ariaLabel?: string; className?: string }) {
  return (
    <ol aria-label={ariaLabel} className={cn('flex items-center', className)}>
      {steps.map((s, i) => {
        const done = i < current;
        const active = i === current;
        return (
          <li key={s.key} className={cn('flex items-center', i < steps.length - 1 && 'flex-1')} aria-current={active ? 'step' : undefined}>
            <span className="flex items-center gap-2">
              <span
                className={cn(
                  'grid shrink-0 place-items-center rounded-full font-bold transition-colors',
                  compact ? 'h-6 w-6 text-xs' : 'h-7 w-7 text-xs',
                  done && 'bg-success text-white',
                  active && 'bg-brand text-white ring-4 ring-brand/15',
                  !done && !active && 'bg-slate-200 text-slate-600',
                )}
              >
                {done ? <Check className="h-4 w-4" strokeWidth={3} /> : i + 1}
              </span>
              <span className={cn('whitespace-nowrap text-sm font-semibold', compact && 'sr-only md:not-sr-only', active ? 'text-ink' : done ? 'text-slate-700' : 'text-slate-500')}>{s.label}</span>
            </span>
            {i < steps.length - 1 && <span className={cn('mx-3 h-0.5 flex-1 rounded-full', done ? 'bg-success' : 'bg-slate-200')} aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}
