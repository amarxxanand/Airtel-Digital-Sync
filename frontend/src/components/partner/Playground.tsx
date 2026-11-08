'use client';
import { useState } from 'react';
import { FlaskConical } from 'lucide-react';
import { Button, Card, CardTitle, ErrorBanner, Toggle } from '@/components/ui';
import { useI18n } from '@/i18n';
import { LANGS } from '@/i18n/types';
import { errorKey } from '@/lib/api';
import { partnerApi, type LeadScoreFull, type ScoreInput } from '@/lib/api-partner';
import { FactorBars, LEAD_SOURCES, pct, RiskBadge, SEGMENTS } from './shared';

/** Semicircle gauge on a 0-30% scale with the model's tier thresholds (4%, 12%). */
export function ScoreGauge({ value }: { value: number }) {
  const MAX = 0.3;
  const R = 80, C = 100;
  const pt = (f: number, r = R) => { const a = Math.PI * (1 - f); return [C + r * Math.cos(a), C - r * Math.sin(a)]; };
  const arc = (f0: number, f1: number) => { const [x0, y0] = pt(f0), [x1, y1] = pt(f1); return `M${x0} ${y0} A${R} ${R} 0 0 1 ${x1} ${y1}`; };
  const f = Math.min(1, value / MAX);
  const [nx, ny] = pt(f, 62);
  return (
    <svg viewBox="0 0 200 136" className="mx-auto w-full max-w-[260px] text-ink" role="img" aria-label={pct(value)}>
      <path d={arc(0, 0.04 / MAX)} stroke="#DC2626" strokeWidth="14" fill="none" opacity=".35" />
      <path d={arc(0.04 / MAX, 0.12 / MAX)} stroke="#F59E0B" strokeWidth="14" fill="none" opacity=".35" />
      <path d={arc(0.12 / MAX, 1)} stroke="#0F9D58" strokeWidth="14" fill="none" opacity=".35" />
      <path d={arc(0, f)} stroke={value >= 0.12 ? '#0F9D58' : value >= 0.04 ? '#F59E0B' : '#DC2626'} strokeWidth="14" fill="none" strokeLinecap="round" />
      <line x1={C} y1={C} x2={nx} y2={ny} stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      <circle cx={C} cy={C} r="6" fill="currentColor" />
      <text x={C} y="132" textAnchor="middle" fontSize="22" fontWeight="800" fill="currentColor">{pct(value)}</text>
    </svg>
  );
}

const DEFAULTS = { lead_source: 'Field sales', segment: 'micro', has_gstin: false, has_udyam: false, city_tier: 2, preferred_language: 'hi', current_provider: 'Competitor A' };
const PROVIDERS = [{ v: 'Accel', k: '' }, { v: 'Competitor A', k: 'A' }, { v: 'Competitor B', k: 'B' }, { v: 'None', k: '' }];

const sel = 'mt-1 min-h-[44px] w-full rounded-xl border border-slate-300 bg-white px-3 text-[15px] text-ink';

export function Playground() {
  const { t, tx } = useI18n();
  const [f, setF] = useState<Required<ScoreInput>>(DEFAULTS as Required<ScoreInput>);
  const [res, setRes] = useState<LeadScoreFull | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = <K extends keyof ScoreInput>(k: K, v: Required<ScoreInput>[K]) => setF((p) => ({ ...p, [k]: v }));

  const run = async () => {
    setBusy(true); setErr(null);
    try { setRes(await partnerApi.score(f)); } catch (e) { setErr(t(errorKey(e))); } finally { setBusy(false); }
  };

  return (
    <Card>
      <CardTitle className="flex items-center gap-2"><FlaskConical className="h-5 w-5 text-brand" />{t('partner.pg.title')}</CardTitle>
      <p className="mt-1 text-sm text-slate-600">{t('partner.pg.sub')}</p>
      <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <form onSubmit={(e) => { e.preventDefault(); void run(); }} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="text-sm font-semibold text-ink">{t('partner.pg.source')}
            <select className={sel} value={f.lead_source} onChange={(e) => set('lead_source', e.target.value)}>{LEAD_SOURCES.map((s) => <option key={s.value} value={s.value}>{tx(`partner.src.${s.key}`)}</option>)}</select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.pg.segment')}
            <select className={sel} value={f.segment} onChange={(e) => set('segment', e.target.value)}>{SEGMENTS.map((s) => <option key={s} value={s}>{tx(`partner.seg.${s}`)}</option>)}</select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.pg.tier')}
            <select className={sel} value={f.city_tier} onChange={(e) => set('city_tier', Number(e.target.value))}>{[1, 2].map((n) => <option key={n} value={n}>{t('partner.tierN', { n })}</option>)}</select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.pg.lang')}
            <select className={sel} value={f.preferred_language} onChange={(e) => set('preferred_language', e.target.value)}>{LANGS.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}</select>
          </label>
          <label className="text-sm font-semibold text-ink sm:col-span-2">{t('partner.pg.provider')}
            <select className={sel} value={f.current_provider} onChange={(e) => set('current_provider', e.target.value)}>{PROVIDERS.map((p) => <option key={p.v} value={p.v}>{p.v === 'None' ? t('partner.prov.none') : p.k ? t('partner.prov.comp', { x: p.k }) : p.v}</option>)}</select>
          </label>
          <Toggle className="min-h-[44px] rounded-xl bg-slate-50 px-3" checked={f.has_gstin} onChange={(v) => set('has_gstin', v)} label="GSTIN" />
          <Toggle className="min-h-[44px] rounded-xl bg-slate-50 px-3" checked={f.has_udyam} onChange={(v) => set('has_udyam', v)} label="Udyam" />
          <Button type="submit" loading={busy} block className="sm:col-span-2">{t('partner.pg.run')}</Button>
        </form>

        <div aria-live="polite" className="min-h-[200px] rounded-2xl bg-slate-50 p-4">
          {err && <ErrorBanner message={err} />}
          {!res && !err && <p className="grid h-full min-h-[180px] place-items-center text-center text-sm text-slate-500">{t('partner.pg.hint')}</p>}
          {res && (
            <div className="space-y-4">
              <div className="text-center">
                <ScoreGauge value={res.propensity_score} />
                <div className="mt-2 flex flex-wrap items-center justify-center gap-2"><RiskBadge tier={res.risk_tier} />{res.expected_vs_base != null && <span className="text-sm text-slate-600">{t('partner.pg.vs', { x: res.expected_vs_base.toFixed(1) })}</span>}</div>
              </div>
              <FactorBars positives={res.top_positive_factors} risks={res.top_risk_factors} />
              <div className="rounded-xl bg-white p-3 text-sm"><b className="text-ink">{t('partner.pg.action')}:</b> <span className="text-slate-700">{res.recommended_action}</span></div>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}
