import { Check, X } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface TimelineItem {
  id: string;
  title: React.ReactNode;
  description?: React.ReactNode;
  time?: React.ReactNode;
  status: 'done' | 'current' | 'upcoming' | 'failed';
}

export function Timeline({ items, className }: { items: TimelineItem[]; className?: string }) {
  return (
    <ol className={cn('relative', className)}>
      {items.map((it, i) => {
        const last = i === items.length - 1;
        return (
          <li key={it.id} className="relative flex gap-4 pb-6 last:pb-0" aria-current={it.status === 'current' ? 'step' : undefined}>
            {!last && <span aria-hidden className={cn('absolute left-[15px] top-8 h-[calc(100%-2rem)] w-0.5', it.status === 'done' ? 'bg-success' : 'bg-slate-200')} />}
            <span
              className={cn(
                'relative z-10 grid h-8 w-8 shrink-0 place-items-center rounded-full text-xs font-bold',
                it.status === 'done' && 'bg-success text-white',
                it.status === 'current' && 'bg-brand text-white ring-4 ring-brand/15',
                it.status === 'upcoming' && 'bg-slate-200 text-slate-500',
                it.status === 'failed' && 'bg-danger text-white',
              )}
            >
              {it.status === 'done' ? <Check className="h-4 w-4" strokeWidth={3} /> : it.status === 'failed' ? <X className="h-4 w-4" strokeWidth={3} /> : i + 1}
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <p className={cn('font-semibold', it.status === 'upcoming' ? 'text-slate-500' : 'text-ink')}>{it.title}</p>
                {it.time && <p className="text-sm text-slate-500">{it.time}</p>}
              </div>
              {it.description && <p className="mt-0.5 text-sm text-slate-600">{it.description}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
