import { cn } from '@/lib/utils';

export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  padded?: boolean;
  interactive?: boolean;
  tone?: 'white' | 'soft' | 'brand';
}

export function Card({ padded = true, interactive, tone = 'white', className, ...rest }: CardProps) {
  return (
    <div
      className={cn(
        'rounded-2xl shadow-card',
        tone === 'white' && 'bg-white',
        tone === 'soft' && 'bg-slate-50 ring-1 ring-slate-200/70 shadow-none',
        tone === 'brand' && 'bg-brand-soft ring-1 ring-brand-ring/60 shadow-none',
        padded && 'p-5 sm:p-6',
        interactive && 'transition hover:-translate-y-0.5 hover:shadow-pop',
        className,
      )}
      {...rest}
    />
  );
}

export function CardTitle({ className, ...rest }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn('text-lg font-bold leading-snug text-ink', className)} {...rest} />;
}
