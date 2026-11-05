import Link from 'next/link';
import { cn } from '@/lib/utils';

/** Geometric mark: a signal arc rising out of a rounded square, with a connected node. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 36 36" className={cn('h-9 w-9 shrink-0', className)} aria-hidden>
      <rect width="36" height="36" rx="10" fill="#E40000" />
      <path d="M9 25.5 18 9l9 16.5" fill="none" stroke="#fff" strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M12.8 21.5h10.4" stroke="#fff" strokeWidth="3.4" strokeLinecap="round" />
      <circle cx="18" cy="9" r="2.6" fill="#fff" />
    </svg>
  );
}

export function Logo({ href = '/', className, showProduct = true, light }: { href?: string | null; className?: string; showProduct?: boolean; light?: boolean }) {
  const inner = (
    <>
      <LogoMark />
      <span className="flex flex-col leading-none">
        <span className={cn('text-[17px] font-extrabold tracking-tight', light ? 'text-white' : 'text-ink')}>
          Accel <span className="text-brand">Business</span>
        </span>
        {showProduct && <span className={cn('mt-1 text-[11px] font-semibold uppercase tracking-[0.14em]', light ? 'text-white/70' : 'text-slate-500')}>Udyam Digital</span>}
      </span>
    </>
  );
  const cls = cn('inline-flex items-center gap-2.5', className);
  return href ? <Link href={href} className={cls} aria-label="Accel Business, Udyam Digital home">{inner}</Link> : <div className={cls}>{inner}</div>;
}
