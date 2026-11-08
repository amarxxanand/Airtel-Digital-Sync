'use client';
import { ArrowRight, HelpCircle, Info, Lock, MapPin, Plus, Sparkles, TrendingDown, Users, Wallet } from 'lucide-react';
import { useI18n } from '@/i18n';
import { Badge, Button, formatINR } from '@/components/ui';
import type { RecommendedLine } from '@/lib/types';
import { CountUp } from '@/components/ui/CountUp';
import type { RecX } from './types';

/** Fibre broadband and leased lines (backend app/catalogue/feasibility.py FIBRE_PRODUCTS). */
const FIBRE_PRODUCTS = new Set(['P01', 'P02', 'P03', 'P05', 'P06']);

interface Props {
  rec: RecX;
  reasons: Record<string, string>;
  /** Only the latest card is interactive. */
  interactive: boolean;
  assisted: boolean;
  busy: boolean;
  creating: boolean;
  onAdd: (pid: string, name: string) => void;
  onWhy: (pid: string, name: string) => void;
  onCheaper: () => void;
  onQuote: () => void;
}

export function RecommendationCard({ rec, reasons, interactive, assisted, busy, creating, onAdd, onWhy, onCheaper, onQuote }: Props) {
  const { t } = useI18n();
  const reasonOf = (l: RecommendedLine) => reasons[l.product_id] || l.reason;
  const needsReg = (rec.blocked ?? []).some((b) => b.code === 'REQUIRES_GSTIN');
  const showAssistReg = assisted && needsReg && !(rec.nudges && rec.nudges.length);
  const onPlan = rec.monthly_contract_inr ?? rec.monthly_total_inr;
  const spend = rec.spend;
  const feas = rec.feasibility;
  const hasFibre = rec.lines.some((l) => FIBRE_PRODUCTS.has(l.product_id));

  return (
    <div className="mt-2 w-full animate-msg-in overflow-hidden rounded-2xl bg-white shadow-glow ring-1 ring-brand/40">
      <div className="flex items-center gap-2 bg-gradient-to-r from-brand via-[#b80000] to-[#5c0000] px-4 py-3 text-white">
        <Sparkles className="h-4 w-4 text-amber-300" aria-hidden />
        <p className="flex-1 text-sm font-bold">{t('advisor.rec.title')}</p>
        <Badge variant="neutral" className="bg-white/15 text-white">{rec.segment_label}</Badge>
      </div>

      <ul className="divide-y divide-slate-100">
        {rec.lines.map((l) => (
          <li key={l.product_id} className="px-4 py-3">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-semibold leading-snug text-ink">
                  {l.product_name}
                  {l.quantity > 1 && <span className="ml-2 inline-block rounded-md bg-slate-100 px-1.5 py-0.5 align-middle text-xs font-bold text-slate-700">{t('advisor.rec.qty', { n: l.quantity })}</span>}
                </p>
                <p className="mt-1 text-sm leading-relaxed text-slate-600">{reasonOf(l)}</p>
              </div>
              <div className="shrink-0 text-right">
                <p className="font-extrabold tabular-nums text-ink">{formatINR(l.monthly_inr)}</p>
                <p className="text-xs text-slate-500">{t('advisor.rec.mo')}</p>
              </div>
            </div>
            {interactive && (
              <button
                type="button"
                disabled={busy}
                onClick={() => onWhy(l.product_id, l.product_name)}
                className="mt-1 inline-flex min-h-[44px] items-center gap-1.5 rounded-lg pr-2 text-sm font-semibold text-brand-hover hover:underline disabled:opacity-50"
              >
                <HelpCircle className="h-4 w-4" aria-hidden />
                {t('advisor.rec.why')}
              </button>
            )}
          </li>
        ))}
      </ul>

      <div className="space-y-1.5 border-t border-slate-200 bg-slate-50 px-4 py-3">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-sm font-semibold text-slate-700">{t('advisor.rec.monthly')}</span>
          {/* What the owner pays on the recommended plan (= the quote), with the list price struck through when lower. */}
          <span className="flex items-baseline gap-2">
            {onPlan < rec.monthly_total_inr && <s className="text-sm font-medium tabular-nums text-slate-400">{formatINR(rec.monthly_total_inr)}</s>}
            <span className="text-xl font-extrabold tabular-nums text-ink"><CountUp value={onPlan} format={formatINR} /></span>
          </span>
        </div>
        {rec.one_time_total_inr > 0 && (
          <div className="flex items-baseline justify-between gap-3 text-sm text-slate-600">
            <span>{t('advisor.rec.oneTime')}</span>
            <span className="font-bold tabular-nums text-ink">{formatINR(rec.one_time_total_inr)}</span>
          </div>
        )}
        <p className="text-xs text-slate-500">{t('advisor.rec.contract', { n: rec.contract_months })}</p>
        {spend && (
          <div data-testid="rec-spend" className="rounded-xl bg-white px-3 py-2 text-sm ring-1 ring-slate-200">
            <div className="flex items-baseline justify-between gap-3 text-slate-600">
              <span>{t('advisor.rec.spend.today')}</span>
              <span className="font-semibold tabular-nums text-ink">{formatINR(spend.current_monthly_inr)}</span>
            </div>
            <div className="flex items-baseline justify-between gap-3 text-slate-600">
              <span>{t('advisor.rec.spend.bundle')}</span>
              <span className="font-semibold tabular-nums text-ink">{formatINR(spend.bundle_monthly_inr)}</span>
            </div>
            <p className={`mt-1 flex items-start gap-1.5 ${spend.delta_inr <= 0 ? 'font-semibold text-success' : 'text-slate-600'}`}>
              <Wallet className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              {spend.delta_inr <= 0
                ? t('advisor.rec.spend.save', { amt: formatINR(-spend.delta_inr) })
                : t('advisor.rec.spend.more', { amt: formatINR(spend.delta_inr), day: formatINR(spend.per_day_inr), n: spend.services })}
            </p>
          </div>
        )}
        {feas ? (feas.fibre_available ? hasFibre : true) && (
          <p data-testid="rec-feasibility" className={`flex items-start gap-1.5 text-sm font-medium ${feas.fibre_available ? 'text-success' : 'text-amber-700'}`}>
            <MapPin className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            {feas.fibre_available
              ? t('advisor.rec.feas.ok', { pin: feas.pincode })
              : t('advisor.rec.feas.no', { pin: feas.pincode, days: feas.airfiber_install_days })}
          </p>
        ) : interactive && hasFibre && (
          // fibre not checked yet: the advisor understands a bare 6-digit reply as the pincode
          <p data-testid="rec-feas-ask" className="flex items-start gap-1.5 text-sm text-slate-600">
            <MapPin className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{t('advisor.rec.feas.ask')}
          </p>
        )}
        {rec.budget_note && (
          <p className={`flex items-start gap-1.5 text-sm font-medium ${rec.within_budget === false ? 'text-amber-700' : 'text-success'}`}>
            <TrendingDown className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{rec.budget_note}
          </p>
        )}
      </div>

      {rec.peer_insight && (
        <div className="flex items-start gap-2 border-t border-slate-100 px-4 py-3 text-sm text-slate-700">
          <Users className="mt-0.5 h-4 w-4 shrink-0 text-info" aria-hidden />
          <p><span className="font-semibold">{t('advisor.rec.peer')}: </span>{rec.peer_insight}</p>
        </div>
      )}

      {(rec.addons ?? []).length > 0 && (
        <div className="border-t border-slate-100 px-4 py-3">
          <p className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">{t('advisor.rec.addons')}</p>
          <ul className="space-y-2">
            {(rec.addons ?? []).map((a) => (
              <li key={a.product_id} className="flex items-center gap-3">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-ink">{a.product_name}</p>
                  <p className="text-xs text-slate-500">{formatINR(a.monthly_inr)}{t('advisor.rec.mo')}</p>
                </div>
                {interactive && (
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => onAdd(a.product_id, a.product_name)} iconLeft={<Plus className="h-4 w-4" aria-hidden />} aria-label={`${t('advisor.rec.add')} ${a.product_name}`}>
                    {t('advisor.rec.add').replace('+', '').trim()}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {((rec.blocked ?? []).length > 0 || (rec.nudges ?? []).length > 0 || showAssistReg) && (
        <div className="space-y-2 border-t border-slate-100 bg-amber-50/60 px-4 py-3 text-sm">
          {(rec.blocked ?? []).length > 0 && (
            <div>
              <p className="mb-1 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-amber-800"><Lock className="h-3.5 w-3.5" aria-hidden />{t('advisor.rec.blocked')}</p>
              <ul className="space-y-1 text-slate-700">
                {(rec.blocked ?? []).map((b, i) => <li key={`${b.product_id}-${i}`}>{b.message}</li>)}
              </ul>
            </div>
          )}
          {(rec.nudges ?? []).map((n, i) => (
            <p key={i} className="flex items-start gap-1.5 text-slate-700"><Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden />{n}</p>
          ))}
          {showAssistReg && <p className="flex items-start gap-1.5 font-medium text-slate-800"><Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden />{t('advisor.rec.assistReg')}</p>}
        </div>
      )}

      {interactive && (
        <div className="space-y-2 border-t border-slate-200 p-3">
          <Button data-testid="rec-quote" block size="lg" loading={creating} disabled={busy} onClick={onQuote} iconRight={<ArrowRight className="h-5 w-5" aria-hidden />}>
            {creating ? t('advisor.rec.creating') : t('advisor.rec.cta')}
          </Button>
          <Button block variant="secondary" disabled={busy || creating} onClick={onCheaper} iconLeft={<TrendingDown className="h-4 w-4" aria-hidden />}>
            {t('advisor.rec.cheaper')}
          </Button>
        </div>
      )}
    </div>
  );
}
