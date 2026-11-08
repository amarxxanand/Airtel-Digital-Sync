'use client';
import { useEffect, useState } from 'react';
import { Bar, BarChart, Cell, LabelList, ReferenceLine, Tooltip, XAxis, YAxis } from 'recharts';
import { BrainCircuit } from 'lucide-react';
import { Card, CardTitle, ErrorBanner, Skeleton } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { partnerApi, type OddsModelCard } from '@/lib/api-partner';
import { ChartBox, pct, RiskBadge, WrapTick } from './shared';

const SIGNALS = [
  { id: 'gstin', key: 'has_gstin' },
  { id: 'referral', key: 'lead_source_Referral' },
  { id: 'existing', key: 'existing_accel' },
  { id: 'tier2', key: 'city_tier2' },
  { id: 'lang', key: 'regional_language' },
  { id: 'micro', key: 'segment_Micro retail & services' },
  { id: 'wa', key: 'lead_source_WhatsApp campaign' },
] as const;

export function ModelCard() {
  const { t, tx } = useI18n();
  const [mc, setMc] = useState<OddsModelCard | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { partnerApi.modelCard().then(setMc).catch((e) => setErr(t(errorKey(e)))); }, [t]);

  const rows = mc ? SIGNALS.map((s) => ({ id: s.id, label: tx(`partner.sig.${s.id}`), or: Math.round((mc.odds_ratios[s.key] ?? 1) * 100) / 100 })) : [];
  const m = mc?.metrics;
  return (
    <Card>
      <CardTitle className="flex items-center gap-2"><BrainCircuit className="h-5 w-5 text-brand" />{t('partner.model.title')}</CardTitle>
      <p className="mt-1 max-w-3xl text-sm text-slate-600">{t('partner.model.sub')}</p>
      {err && <ErrorBanner className="mt-3" message={err} />}
      {!mc && !err && <Skeleton className="mt-4 h-72 w-full" />}
      {mc && m && (
        <>
          <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-2xl bg-slate-50 p-3"><dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.model.auc')}</dt><dd className="text-2xl font-extrabold tabular-nums text-ink">{m.roc_auc_mean.toFixed(2)}</dd><p className="text-xs text-slate-500">{t('partner.model.auc.h')}</p></div>
            <div className="rounded-2xl bg-slate-50 p-3"><dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.model.lift')}</dt><dd className="text-2xl font-extrabold tabular-nums text-ink">{m.lift_top10.toFixed(1)}x</dd><p className="text-xs text-slate-500">{t('partner.model.lift.h', { a: pct(m.act_rate_top10), b: pct(m.base_rate) })}</p></div>
            <div className="rounded-2xl bg-slate-50 p-3"><dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.model.capture')}</dt><dd className="text-2xl font-extrabold tabular-nums text-ink">{Math.round(m.capture_top10 * 100)}%</dd><p className="text-xs text-slate-500">{t('partner.model.capture.h')}</p></div>
            <div className="rounded-2xl bg-slate-50 p-3"><dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.model.base')}</dt><dd className="text-2xl font-extrabold tabular-nums text-ink">{(m.base_rate * 100).toFixed(2)}%</dd><p className="text-xs text-slate-500">{t('partner.model.base.h')}</p></div>
          </dl>

          <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="min-w-0">
              <h3 className="font-bold text-ink">{t('partner.or.title')}</h3>
              <p className="text-sm text-slate-600">{t('partner.or.sub')}</p>
              <div className="mt-2">
                <ChartBox height={320} label={t('partner.or.title')}>
                  {(w) => (
                  <BarChart width={w} height={320} data={rows} layout="vertical" margin={{ left: 0, right: 36, top: 4, bottom: 0 }}>
                    <XAxis type="number" domain={[0, 4]} ticks={[0, 1, 2, 3, 4]} tickFormatter={(v) => `x${v}`} fontSize={11} stroke="#9a9aa6" />
                    <YAxis type="category" dataKey="label" width={132} tick={<WrapTick width={126} />} interval={0} axisLine={false} tickLine={false} />
                    <ReferenceLine x={1} stroke="currentColor" strokeDasharray="4 3" />
                    <Tooltip formatter={(v) => [`x${v}`, t('partner.or.axis')] as [string, string]} />
                    <Bar isAnimationActive={false} dataKey="or" barSize={16} radius={[0, 4, 4, 0]}>
                      {rows.map((r) => <Cell key={r.id} fill={r.or >= 1 ? '#0F9D58' : '#DC2626'} />)}
                      <LabelList dataKey="or" position="right" formatter={(v: unknown) => `x${v}`} fontSize={12} fontWeight={700} fill="currentColor" />
                    </Bar>
                  </BarChart>
                  )}
                </ChartBox>
              </div>
            </div>
            <div>
              <h3 className="font-bold text-ink">{t('partner.sig.title')}</h3>
              <ul className="mt-2 space-y-2.5">
                {SIGNALS.map((s) => {
                  const v = mc.odds_ratios[s.key] ?? 1;
                  return (
                    <li key={s.id} className="flex gap-3 text-sm">
                      <span className={`mt-0.5 h-fit shrink-0 rounded-md px-1.5 py-0.5 text-xs font-bold tabular-nums ${v >= 1 ? 'text-success ring-1 ring-success/45' : 'text-danger-strong ring-1 ring-danger/45'}`}>x{(Math.round(v * 100) / 100).toString()}</span>
                      <span><b className="text-ink">{tx(`partner.sig.${s.id}`)}.</b> <span className="text-slate-600">{tx(`partner.sig.${s.id}.i`)}</span></span>
                    </li>
                  );
                })}
              </ul>
              <div className="mt-4 flex flex-wrap gap-2">
                {(['High Propensity', 'Medium Risk', 'High Risk'] as const).map((tier) => (
                  <span key={tier} className="inline-flex items-center gap-2 rounded-full bg-slate-50 py-1 pl-1 pr-3 text-sm"><RiskBadge tier={tier} /><b className="tabular-nums">{pct(mc.tiers_oof[tier]?.activation_rate ?? 0)}</b><span className="text-slate-500">{t('partner.model.tierAct')}</span></span>
                ))}
              </div>
              <p className="mt-3 text-xs text-slate-500">{t('partner.model.foot')} · {mc.model_version}</p>
            </div>
          </div>
        </>
      )}
    </Card>
  );
}
