import { cn } from '@/lib/utils';
import { formatINR } from '@/lib/utils';

export { formatINR };

const sizes = { sm: 'text-base', md: 'text-2xl', lg: 'text-4xl', xl: 'text-5xl' };

/** ₹ amount with optional range and suffix ("/month"). Uses en-IN grouping. */
export function PriceTag({ amount, to, plus, suffix, prefix, size = 'md', muted, className }: { amount: number; to?: number; plus?: boolean; suffix?: string; prefix?: string; size?: keyof typeof sizes; muted?: boolean; className?: string }) {
  return (
    <span className={cn('inline-flex flex-wrap items-baseline gap-x-1.5', className)}>
      {prefix && <span className="text-sm font-medium text-slate-500">{prefix}</span>}
      <span className={cn('font-extrabold tracking-tight tabular-nums', sizes[size], muted ? 'text-slate-700' : 'text-ink')}>
        {formatINR(amount)}
        {to !== undefined && <span className="mx-1 font-semibold text-slate-400">–</span>}
        {to !== undefined && formatINR(to)}
        {plus && '+'}
      </span>
      {suffix && <span className="text-sm font-medium text-slate-500">{suffix}</span>}
    </span>
  );
}
