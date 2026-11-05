'use client';
import { useId, useRef } from 'react';
import { cn } from '@/lib/utils';

export interface TabItem { id: string; label: React.ReactNode; badge?: React.ReactNode }

export function Tabs({ tabs, value, onChange, className, ariaLabel }: { tabs: TabItem[]; value: string; onChange: (id: string) => void; className?: string; ariaLabel?: string }) {
  const base = useId();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const onKey = (e: React.KeyboardEvent, i: number) => {
    const dir = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!dir) return;
    e.preventDefault();
    const t = tabs[(i + dir + tabs.length) % tabs.length];
    onChange(t.id);
    refs.current[t.id]?.focus();
  };
  return (
    <div role="tablist" aria-label={ariaLabel} className={cn('flex gap-1 overflow-x-auto rounded-2xl bg-slate-200/60 p-1', className)}>
      {tabs.map((t, i) => {
        const on = t.id === value;
        return (
          <button
            key={t.id}
            ref={(el) => { refs.current[t.id] = el; }}
            role="tab"
            id={`${base}-${t.id}`}
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            onKeyDown={(e) => onKey(e, i)}
            onClick={() => onChange(t.id)}
            className={cn('inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-xl px-4 text-sm font-semibold transition-colors', on ? 'bg-white text-ink shadow-sm' : 'text-slate-600 hover:text-ink')}
          >
            {t.label}
            {t.badge}
          </button>
        );
      })}
    </div>
  );
}
