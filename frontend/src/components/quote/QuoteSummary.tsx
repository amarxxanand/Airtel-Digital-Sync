'use client';
import { Loader2, ShieldCheck, Truck } from 'lucide-react';
import { Card, formatINR } from '@/components/ui';
import { CountUp } from '@/components/ui/CountUp';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/utils';
import type { Quote } from '@/lib/api-quote';

function Row({ label, value, strong, muted }: { label: string; value: string; strong?: boolean; muted?: boolean }) {
  return (
    <div className={cn('flex items-baseline justify-between gap-3 py-1.5 text-sm', strong && 'font-bold text-ink', muted && 'text-slate-500')}>
      <dt className="min-w-0">{label}</dt>
      <dd className="shrink-0 font-semibold tabular-nums text-ink">{value}</dd>
    </div>
  );
}

/** Transparent price card. Used on desktop right column, in the mobile sheet and in the shared view. */
export function QuoteSummary({ quote, updating, empty, className, children }: { quote: Quote; updating?: boolean; empty?: boolean; className?: string; children?: React.ReactNode }) {
  const { t } = useI18n();
  const pct = (n: number) => String(Math.round(n * 1000) / 10);
  const hasDiscount = quote.discount_inr > 0;
  return (
    <Card className={cn('relative', className)} aria-busy={updating || undefined}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-bold uppercase tracking-wide text-slate-500">{t('quote.sum.title')}</h2>
        {updating && <span className="inline-flex items-center gap-1.5 text-xs text-slate-500" role="status"><Loader2 className="h-3.5 w-3.5 animate-spin" />{t('quote.sum.updating')}</span>}
      </div>
      {empty ? (
        <p className="mt-3 rounded-xl bg-slate-50 p-4 text-sm text-slate-600">{t('quote.sum.empty')}</p>
      ) : (
        <div className={cn('transition-opacity', updating && 'opacity-60')}>
          <div className="mt-2">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span data-testid="quote-total" className="bg-gradient-to-br from-white to-[#ff5a5a] bg-clip-text text-4xl font-extrabold tracking-tight tabular-nums text-transparent sm:text-5xl"><CountUp value={quote.monthly_total_inr} format={formatINR} duration={650} /></span>
            </div>
            <p className="mt-1 text-sm text-slate-600">{t('quote.sum.perMonth')}</p>
          </div>
          <dl className="mt-4 divide-y divide-slate-100 border-t border-slate-100 pt-2">
            <Row label={t('quote.sum.subtotal')} value={formatINR(quote.monthly_subtotal_inr)} />
            {hasDiscount && <Row label={t('quote.sum.discount', { pct: pct(quote.discount_pct) })} value={`-${formatINR(quote.discount_inr)}`} />}
            <Row label={t('quote.sum.gst', { pct: pct(quote.gst_rate) })} value={formatINR(quote.monthly_gst_inr)} />
            <Row label={t('quote.sum.monthly')} value={formatINR(quote.monthly_total_inr)} strong />
            <Row label={t('quote.sum.oneTime')} value={formatINR(quote.one_time_subtotal_inr)} />
            <Row label={t('quote.sum.oneTimeGst')} value={formatINR(quote.one_time_gst_inr)} muted />
          </dl>
          <div className="mt-3 rounded-xl bg-brand-soft p-3">
            <Row label={t('quote.sum.firstBill')} value={formatINR(quote.first_bill_inr)} strong />
            <Row label={t('quote.sum.tcv', { n: quote.contract_months })} value={formatINR(quote.total_contract_value_inr)} />
          </div>
          <ul className="mt-4 space-y-2 text-sm text-slate-700">
            <li className="flex items-center gap-2"><Truck className="h-4 w-4 shrink-0 text-slate-500" aria-hidden />{t('quote.sum.eta', { n: quote.install_eta_days })}</li>
            <li className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 shrink-0 text-success" aria-hidden />{t('quote.sum.noHidden')}</li>
          </ul>
        </div>
      )}
      {children && <div className="mt-5">{children}</div>}
    </Card>
  );
}
