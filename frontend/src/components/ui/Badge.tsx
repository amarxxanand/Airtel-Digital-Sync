import { cn } from '@/lib/utils';

export type BadgeVariant = 'neutral' | 'success' | 'warning' | 'danger' | 'info' | 'brand';
const styles: Record<BadgeVariant, string> = {
  neutral: 'bg-slate-100 text-slate-700',
  success: 'ring-1 ring-inset ring-success/45 text-success-strong',
  warning: 'ring-1 ring-inset ring-warning/50 text-warning-strong',
  danger: 'ring-1 ring-inset ring-danger/50 text-danger-strong',
  info: 'ring-1 ring-inset ring-info/45 text-info-strong',
  brand: 'ring-1 ring-inset ring-brand/55 text-brand-hover',
};

export function Badge({ variant = 'neutral', icon, className, children, ...rest }: React.HTMLAttributes<HTMLSpanElement> & { variant?: BadgeVariant; icon?: React.ReactNode }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold leading-none', styles[variant], className)} {...rest}>
      {icon}
      {children}
    </span>
  );
}

/** Map KYC / order / quote statuses to a badge colour. */
export function statusVariant(status: string | null | undefined): BadgeVariant {
  switch ((status ?? '').toLowerCase()) {
    case 'approved': case 'activated': case 'accepted': case 'done': case 'verified': case 'kyc_verified': case 'won': return 'success';
    case 'rejected': case 'cancelled': case 'failed': case 'lost': case 'high risk': return 'danger';
    case 'needs_reupload': case 'manual_review': case 'pending': case 'draft': case 'expired': case 'medium risk': return 'warning';
    case 'placed': case 'feasibility': case 'dispatch': case 'installation': case 'ordered': case 'in_progress': return 'info';
    case 'high propensity': return 'success';
    default: return 'neutral';
  }
}
