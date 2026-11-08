import { ArrowDownRight, ArrowUpRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Card } from './Card';

export function StatCard({ label, value, hint, delta, icon, className }: { label: string; value: React.ReactNode; hint?: string; delta?: { value: string; positive?: boolean }; icon?: React.ReactNode; className?: string }) {
  return (
    <Card className={cn('card-hover flex flex-col gap-2', className)}>
      <div className="flex items-center justify-between gap-2 text-sm font-medium text-slate-600">
        <span>{label}</span>
        {icon && <span className="grid h-9 w-9 place-items-center rounded-xl text-brand ring-1 ring-brand/40">{icon}</span>}
      </div>
      <div className="text-3xl font-extrabold tracking-tight text-ink tabular-nums">{value}</div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {delta && (
          <span className={cn('inline-flex items-center gap-0.5 font-semibold', delta.positive ? 'text-success' : 'text-danger')}>
            {delta.positive ? <ArrowUpRight className="h-4 w-4" /> : <ArrowDownRight className="h-4 w-4" />}
            {delta.value}
          </span>
        )}
        {hint && <span className="text-slate-500">{hint}</span>}
      </div>
    </Card>
  );
}
