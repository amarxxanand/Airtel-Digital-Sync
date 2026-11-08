'use client';
import { Lock } from 'lucide-react';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/utils';
import { CONTRACT_OPTIONS } from '@/lib/api-quote';

/** savings: contract months -> saving vs list price for this cart (0.08 = 8%), from QuoteOut.term_options. */
export function ContractPicker({ value, minRequired, driverName, onChange, disabled, savings = {} }: { value: number; minRequired: number; driverName?: string; onChange: (m: number) => void; disabled?: boolean; savings?: Record<number, number> }) {
  const { t } = useI18n();
  const offPct = (m: number) => Math.round((savings[m] ?? 0) * 100);
  const locked = CONTRACT_OPTIONS.some((m) => m < minRequired);
  return (
    <div>
      <div role="radiogroup" aria-label={t('quote.contract.title')} className="grid grid-cols-5 gap-1.5 sm:gap-2">
        {CONTRACT_OPTIONS.map((m) => {
          const off = m < minRequired;
          const sel = m === value;
          return (
            <button key={m} data-testid={`contract-${m}`} type="button" role="radio" aria-checked={sel} disabled={off || disabled} onClick={() => onChange(m)}
              className={cn('relative flex min-h-[64px] flex-col items-center justify-center rounded-xl px-1 py-2 text-center ring-1 ring-inset transition',
                sel ? 'bg-brand-soft ring-2 ring-brand text-ink' : 'bg-white ring-slate-300 text-ink hover:bg-slate-50',
                off && 'cursor-not-allowed bg-slate-50 text-slate-400 ring-slate-200 hover:bg-slate-50')}>
              <span className="text-xl font-extrabold leading-none tabular-nums">{m}</span>
              <span className="mt-1 text-[11px] font-medium leading-tight text-slate-500">{m === 1 ? t('quote.contract.m1').replace(/^1\s*/, '') : t('quote.contract.m', { n: '' }).trim()}</span>
              {offPct(m) > 0 && !off && <span className="mt-1 rounded-full px-1.5 py-0.5 text-[10px] font-bold leading-none text-success-strong ring-1 ring-success/45">{t('quote.contract.off', { pct: offPct(m) })}</span>}
              {off && <Lock className="mt-1 h-3 w-3" aria-hidden />}
            </button>
          );
        })}
      </div>
      {locked && driverName && <p className="mt-2 flex items-start gap-1.5 text-sm text-slate-600"><Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />{t('quote.contract.locked', { n: minRequired, name: driverName })}</p>}
    </div>
  );
}
