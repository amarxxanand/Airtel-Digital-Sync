'use client';
import { AlertTriangle, Minus, Plus, Info } from 'lucide-react';
import { Badge, Button, Toggle, formatINR } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/utils';
import { isCountable, unitWord, type LineMeta } from '@/lib/api-quote';
import type { EligibilityIssue, QuoteLineOut } from '@/lib/types';

export function useUnitLabel() {
  const { tx } = useI18n();
  return (unit: string) => { const k = `quote.unit.${unitWord(unit)}`; const v = tx(k); return v === k ? unit : v; };
}

/** Gentle banner used for per-line issues and the GSTIN gate. */
export function SoftNote({ children, tone = 'warning', className }: { children: React.ReactNode; tone?: 'warning' | 'info'; className?: string }) {
  const Icon = tone === 'warning' ? AlertTriangle : Info;
  return (
    <div className={cn('flex items-start gap-2 rounded-xl p-3 text-sm', tone === 'warning' ? 'text-warning-strong ring-1 ring-warning/50' : 'text-info-strong ring-1 ring-info/45', className)}>
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export function QtyStepper({ value, onChange, name, max = 500 }: { value: number; onChange: (n: number) => void; name: string; max?: number }) {
  const { t } = useI18n();
  return (
    <div role="group" aria-label={t('quote.line.qty', { name })} className="inline-flex items-center rounded-xl bg-slate-100 p-1">
      <button type="button" aria-label={t('quote.line.less')} disabled={value <= 1} onClick={() => onChange(value - 1)} className="grid h-10 w-10 place-items-center rounded-lg text-ink transition hover:bg-white disabled:opacity-40"><Minus className="h-4 w-4" /></button>
      <output aria-live="polite" className="min-w-[2.5rem] text-center text-base font-bold tabular-nums text-ink">{value}</output>
      <button type="button" aria-label={t('quote.line.more')} disabled={value >= max} onClick={() => onChange(value + 1)} className="grid h-10 w-10 place-items-center rounded-lg text-ink transition hover:bg-white disabled:opacity-40"><Plus className="h-4 w-4" /></button>
    </div>
  );
}

/** One line of the recommended bundle: toggle, quantity, price, inline issues. */
export function LineCard({ meta, quantity, on, priced, issues, onToggle, onQty }: {
  meta: LineMeta; quantity: number; on: boolean; priced?: QuoteLineOut; issues: EligibilityIssue[];
  onToggle: (v: boolean) => void; onQty: (n: number) => void;
}) {
  const { t } = useI18n();
  const unitLabel = useUnitLabel();
  const monthly = priced?.monthly_inr ?? meta.unit_price_inr * quantity;
  const oneTime = priced?.one_time_inr ?? meta.one_time_inr * quantity;
  return (
    <li className={cn('rounded-2xl bg-white p-4 shadow-card ring-1 ring-transparent transition sm:p-5', !on && 'bg-slate-50 shadow-none ring-slate-200')}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h4 className={cn('break-words text-base font-bold leading-snug', on ? 'text-ink' : 'text-slate-500')}>{meta.product_name}</h4>
          <p className="mt-0.5 text-sm text-slate-500">{formatINR(meta.unit_price_inr)} {unitLabel(meta.unit)}</p>
        </div>
        <Toggle checked={on} onChange={onToggle} aria-label={t('quote.line.include', { name: meta.product_name })} />
      </div>
      {meta.reason && <p className={cn('mt-2 text-sm leading-relaxed', on ? 'text-slate-700' : 'text-slate-500')}>{meta.reason}</p>}
      {on ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          {isCountable(meta.unit) ? <QtyStepper value={quantity} onChange={onQty} name={meta.product_name} /> : <span />}
          <div className="text-right">
            <p className="text-lg font-extrabold tabular-nums text-ink">{formatINR(monthly)} <span className="text-sm font-medium text-slate-500">{t('quote.line.perMonth')}</span></p>
            {oneTime > 0 && <p className="text-xs text-slate-500">{t('quote.line.setup', { price: formatINR(oneTime) })}</p>}
          </div>
        </div>
      ) : (
        <div className="mt-3"><Badge variant="neutral">{t('quote.line.off')}</Badge></div>
      )}
      {on && issues.map((i, k) => (
        <SoftNote key={k} className="mt-3">
          <p>{i.code === 'REQUIRES_GSTIN' ? t('quote.gate.gst') : i.message}</p>
          <Button variant="ghost" size="sm" className="-ml-3 mt-1 !min-h-[40px] text-warning-strong underline" onClick={() => onToggle(false)}>{t('quote.line.remove')}</Button>
        </SoftNote>
      ))}
    </li>
  );
}

/** Read-only line (shared quote / accepted quote). */
export function ReadOnlyLine({ line }: { line: QuoteLineOut }) {
  const { t } = useI18n();
  const unitLabel = useUnitLabel();
  return (
    <li className="rounded-2xl bg-white p-4 shadow-card sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="break-words text-base font-bold leading-snug text-ink">{line.product_name}</h4>
          <p className="mt-0.5 text-sm text-slate-500">
            {formatINR(line.unit_price_inr)} {unitLabel(line.unit)}{isCountable(line.unit) || line.quantity > 1 ? ` × ${line.quantity}` : ''}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className="text-lg font-extrabold tabular-nums text-ink">{formatINR(line.monthly_inr)}</p>
          <p className="text-xs text-slate-500">{t('quote.line.perMonth')}</p>
        </div>
      </div>
      {line.reason && <p className="mt-2 text-sm leading-relaxed text-slate-700">{line.reason}</p>}
    </li>
  );
}

/** Catalogue extra: Add button, or the gentle GSTIN gate. */
export function AddonCard({ meta, description, gated, onAdd }: { meta: LineMeta; description?: string; gated: boolean; onAdd: () => void }) {
  const { t } = useI18n();
  const unitLabel = useUnitLabel();
  return (
    <li className="rounded-2xl bg-white p-4 shadow-card sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="break-words text-base font-bold leading-snug text-ink">{meta.product_name}</h4>
          <p className="mt-0.5 text-sm text-slate-500">{formatINR(meta.unit_price_inr)} {unitLabel(meta.unit)}</p>
        </div>
        {!gated && <Button data-testid="addon-add" size="sm" variant="secondary" iconLeft={<Plus className="h-4 w-4" aria-hidden />} onClick={onAdd} aria-label={`${t('quote.add.btn')}: ${meta.product_name}`}>{t('quote.add.btn')}</Button>}
      </div>
      {description && <p className="mt-2 line-clamp-2 text-sm leading-relaxed text-slate-600">{description}</p>}
      {gated && <SoftNote tone="info" className="mt-3">{t('quote.gate.gst')}</SoftNote>}
    </li>
  );
}
