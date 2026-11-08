'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { AnimatePresence, motion } from 'framer-motion';
import { AlarmClock, CheckCircle2, ChevronLeft, ChevronRight, Handshake, ListChecks, MapPin, MessageCircle, Phone, Radio, Sparkles, XCircle } from 'lucide-react';
import { Badge, Button, Card, EmptyState, ErrorBanner, Skeleton, Tabs, useToast } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { partnerApi, type PartnerInfo, type QueueItem, type QueueResponse } from '@/lib/api-partner';
import { formatINR } from '@/lib/utils';
import { PropensityBar, RiskBadge, SEGMENTS, useLabels } from './shared';

const PAGE = 10;
type Src = 'all' | 'live' | 'historical';
type Act = 'whatsapp' | 'call' | 'assist' | 'snooze' | 'won' | 'lost';
const RESOLVING: Act[] = ['snooze', 'won', 'lost'];
const sel = 'min-h-[44px] w-full rounded-xl border border-slate-300 bg-white px-3 text-[15px] text-ink';

function lastActionName(i: QueueItem): string | null {
  const a = i.last_action;
  return !a ? null : typeof a === 'string' ? a : a.action;
}

function QueueCard({ item, partner, sent, onAct }: { item: QueueItem; partner: PartnerInfo; sent: string[]; onAct: (i: QueueItem, a: Act) => void }) {
  const { t, tx } = useI18n();
  const L = useLabels();
  const detail = item.drop_point.includes(': ') ? item.drop_point.slice(item.drop_point.indexOf(': ') + 2) : item.drop_point;
  const live = item.source === 'live';
  const btn = 'inline-flex min-h-[44px] items-center justify-center gap-1.5 rounded-xl px-3 text-sm font-semibold transition-colors';
  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <Link href={`/partner/lead/?id=${encodeURIComponent(item.id)}`} className="block truncate text-lg font-bold text-ink hover:text-brand">{item.business_name}</Link>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600">
            <span>{L.segment(item.segment_code, item.segment)}</span>
            <span className="inline-flex items-center gap-1"><MapPin className="h-3.5 w-3.5" />{item.city}</span>
            {item.lead_source && <span>{L.source(item.lead_source)}</span>}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant={live ? 'info' : 'neutral'} icon={live ? <Radio className="h-3 w-3" /> : undefined}>{live ? t('partner.card.live') : t('partner.card.hist')}</Badge>
          <RiskBadge tier={item.risk_tier} />
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.card.dropped')}</p>
          <p className="mt-1 font-semibold text-ink">{L.stage(item.stage)}</p>
          <p className="text-sm text-slate-600">{detail}{live && item.idle_minutes != null && !detail.includes('idle') ? ` · ${t('partner.card.idle', { m: Math.round(item.idle_minutes) })}` : ''}</p>
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.card.chance')}</p>
          <PropensityBar className="mt-2" value={item.stage_adjusted_propensity} tier={item.risk_tier} />
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('partner.card.value')}</p>
          <p className="mt-1 text-xl font-extrabold tabular-nums text-ink">{formatINR(item.expected_value_inr)}</p>
        </div>
      </div>

      {(item.top_positive_factors.length > 0 || item.top_risk_factors.length > 0) && (
        <ul className="flex flex-wrap gap-1.5" aria-label={t('partner.card.factors')}>
          {item.top_positive_factors.slice(0, 2).map((f) => <li key={f} className="rounded-full px-2.5 py-1 text-xs font-medium text-success ring-1 ring-success/40">+ {f}</li>)}
          {item.top_risk_factors.slice(0, 2).map((f) => <li key={f} className="rounded-full px-2.5 py-1 text-xs font-medium text-danger-strong ring-1 ring-danger/45">- {f}</li>)}
        </ul>
      )}

      <p className="flex gap-2 rounded-xl bg-brand-soft px-3 py-2 text-sm text-ink"><Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-brand" /><span><b>{t('partner.card.reco')}:</b> {item.recommended_action}</span></p>

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => onAct(item, 'whatsapp')} className={`${btn} bg-[#128C4A] text-white hover:bg-[#0e7a3f]`}><MessageCircle className="h-4 w-4" />{t('partner.act.whatsapp')}</button>
        <button type="button" onClick={() => onAct(item, 'call')} className={`${btn} border border-slate-300 bg-white text-ink hover:bg-slate-50`}><Phone className="h-4 w-4" />{t('partner.act.call')}</button>
        <button type="button" onClick={() => onAct(item, 'assist')} className={`${btn} border border-slate-300 bg-white text-ink hover:bg-slate-50`}><Handshake className="h-4 w-4" />{t('partner.act.assist')}</button>
        <span className="mx-1 hidden h-6 w-px bg-slate-200 sm:block" />
        <button type="button" onClick={() => onAct(item, 'snooze')} className={`${btn} text-slate-600 hover:bg-slate-100`}><AlarmClock className="h-4 w-4" />{t('partner.act.snooze')}</button>
        <button type="button" onClick={() => onAct(item, 'won')} className={`${btn} text-success hover:ring-1 hover:ring-success/50`}><CheckCircle2 className="h-4 w-4" />{t('partner.act.won')}</button>
        <button type="button" onClick={() => onAct(item, 'lost')} className={`${btn} text-danger-strong hover:ring-1 hover:ring-danger/50`}><XCircle className="h-4 w-4" />{t('partner.act.lost')}</button>
        {sent.map((a) => <Badge key={a} variant="success">{tx(`partner.sent.${a}`)}</Badge>)}
      </div>
    </Card>
  );
}

export function TriageView({ partner }: { partner: PartnerInfo }) {
  const { t } = useI18n();
  const L = useLabels();
  const toast = useToast();
  const router = useRouter();
  const [source, setSource] = useState<Src>('all');
  const [risk, setRisk] = useState('');
  const [segment, setSegment] = useState('');
  const [tier, setTier] = useState('');
  const [cityInput, setCityInput] = useState('');
  const [city, setCity] = useState('');
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<QueueResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [gone, setGone] = useState<Set<string>>(new Set());
  const [sent, setSent] = useState<Record<string, string[]>>({});
  const [nonce, setNonce] = useState(0);
  const ctl = useRef<AbortController | null>(null);
  const touched = useRef(false);

  useEffect(() => { const h = setTimeout(() => { setCity(cityInput.trim()); setOffset(0); }, 400); return () => clearTimeout(h); }, [cityInput]);

  useEffect(() => {
    ctl.current?.abort();
    const c = new AbortController();
    ctl.current = c;
    setErr(null);
    setData(null);
    partnerApi.queue({ partner_code: partner.code, source, risk_tier: risk || undefined, segment: segment || undefined, tier: tier || undefined, city: city || undefined, limit: PAGE, offset }, c.signal)
      .then((d) => {
        // Demo-friendly default: if live journeys exist, open on them first.
        if (!touched.current && source === 'all' && d.summary.live > 0) { touched.current = true; setSource('live'); return; }
        touched.current = true;
        setData(d); setGone(new Set());
      })
      .catch((e) => { if (e?.status !== -2) setErr(t(errorKey(e))); });
    return () => c.abort();
  }, [partner.code, source, risk, segment, tier, city, offset, nonce, t]);

  const onAct = useCallback((item: QueueItem, action: Act) => {
    const log = (rollback?: () => void) =>
      partnerApi.action(item.id, { action, partner_code: partner.code }).catch(() => {
        rollback?.();
        toast.push({ title: t('partner.toast.fail'), variant: 'error' });
      });
    if (action === 'whatsapp') {
      const url = item.actions.whatsapp?.url;
      if (url) window.open(url, '_blank', 'noopener,noreferrer');
    }
    if (action === 'call') toast.push({ title: t('partner.toast.call'), variant: 'info' });
    if (action === 'assist') {
      const p = new URLSearchParams({ assisted: '1', ref: partner.code });
      if (item.journey_id) p.set('journey', item.journey_id); else if (item.lead_id) p.set('lead', item.lead_id);
      void log();
      router.push(`/advisor/?${p.toString()}`);
      return;
    }
    if (RESOLVING.includes(action)) {
      setGone((g) => new Set(g).add(item.id));
      toast.push({ title: t(`partner.toast.${action}` as 'partner.toast.won', { name: item.business_name }), variant: 'success' });
      void log(() => setGone((g) => { const n = new Set(g); n.delete(item.id); return n; }));
    } else {
      setSent((s) => ({ ...s, [item.id]: Array.from(new Set([...(s[item.id] ?? []), action])) }));
      void log(() => setSent((s) => ({ ...s, [item.id]: (s[item.id] ?? []).filter((a) => a !== action) })));
    }
  }, [partner.code, router, t, toast]);

  const reset = (fn: () => void) => { fn(); setOffset(0); };
  const filtered = !!(risk || segment || tier || city || source !== 'all');
  const visible = data?.items.filter((i) => !gone.has(i.id)) ?? [];
  const total = data?.total ?? 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{t('partner.tri.title')}</h1>
        <p className="mt-1 text-slate-600">{t('partner.tri.sub')}</p>
      </div>

      {data && (
        <div className="grid grid-cols-3 gap-3">
          <Card className="!p-3"><p className="text-xs text-slate-500">{t('partner.tri.sum.leads')}</p><p className="text-xl font-extrabold tabular-nums text-ink">{data.total}</p></Card>
          <Card className="!p-3"><p className="text-xs text-slate-500">{t('partner.tri.sum.value')}</p><p className="text-xl font-extrabold tabular-nums text-ink">{formatINR(data.summary.total_expected_value_inr)}</p></Card>
          <Card className="!p-3"><p className="text-xs text-slate-500">{t('partner.tri.sum.high')}</p><p className="text-xl font-extrabold tabular-nums text-success">{data.summary.high_propensity}</p></Card>
        </div>
      )}

      <Card className="space-y-3">
        <Tabs ariaLabel={t('partner.f.source')} value={source} onChange={(v) => { touched.current = true; reset(() => setSource(v as Src)); }}
          tabs={[{ id: 'all', label: t('partner.f.all') }, { id: 'live', label: data?.summary.live ? `${t('partner.f.live')} (${data.summary.live})` : t('partner.f.live') }, { id: 'historical', label: t('partner.f.hist') }]} />
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="text-sm font-semibold text-ink">{t('partner.f.risk')}
            <select className={`${sel} mt-1`} value={risk} onChange={(e) => reset(() => setRisk(e.target.value))}>
              <option value="">{t('partner.f.any')}</option>
              {(['High Propensity', 'Medium Risk', 'High Risk'] as const).map((r) => <option key={r} value={r}>{L.risk(r)}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.f.segment')}
            <select className={`${sel} mt-1`} value={segment} onChange={(e) => reset(() => setSegment(e.target.value))}>
              <option value="">{t('partner.f.any')}</option>
              {SEGMENTS.map((s) => <option key={s} value={s}>{L.segment(s)}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.f.tier')}
            <select className={`${sel} mt-1`} value={tier} onChange={(e) => reset(() => setTier(e.target.value))}>
              <option value="">{t('partner.f.any')}</option>
              {[1, 2].map((n) => <option key={n} value={n}>{t('partner.tierN', { n })}</option>)}
            </select>
          </label>
          <label className="text-sm font-semibold text-ink">{t('partner.f.city')}
            <input className={`${sel} mt-1`} value={cityInput} onChange={(e) => setCityInput(e.target.value)} placeholder={t('partner.f.cityPh')} />
          </label>
          <div className="flex items-end"><Button variant="ghost" block disabled={!filtered} onClick={() => { setSource('all'); setRisk(''); setSegment(''); setTier(''); setCityInput(''); setCity(''); setOffset(0); }}>{t('partner.f.clear')}</Button></div>
        </div>
        {partner.city && <p className="text-xs text-slate-500">{t('partner.tri.territory', { city: partner.city })}</p>}
      </Card>

      {err && <ErrorBanner message={err} onRetry={() => setNonce((n) => n + 1)} retryLabel={t('common.btn.retry')} />}
      {!data && !err && <div className="space-y-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-56 w-full" />)}</div>}
      {data && visible.length === 0 && <EmptyState icon={<ListChecks className="h-8 w-8" />} title={t('partner.tri.empty')} description={t('partner.tri.empty.d')} />}
      <ul className="space-y-4">
        <AnimatePresence initial={false}>
          {visible.map((it) => (
            <motion.li key={it.id} layout exit={{ opacity: 0, height: 0, marginTop: 0 }} transition={{ duration: 0.25 }}>
              <QueueCard item={it} partner={partner} sent={[...(sent[it.id] ?? []), ...(lastActionName(it) && !sent[it.id] && !RESOLVING.includes(lastActionName(it) as Act) ? [lastActionName(it) as string] : [])]} onAct={onAct} />
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>

      {data && total > PAGE && (
        <nav aria-label="pagination" className="flex items-center justify-between gap-3">
          <Button variant="secondary" disabled={offset === 0} iconLeft={<ChevronLeft className="h-4 w-4" />} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{t('partner.page.prev')}</Button>
          <span className="text-center text-sm text-slate-600">{t('partner.page.of', { from: offset + 1, to: Math.min(total, offset + PAGE), total })}</span>
          <Button variant="secondary" disabled={offset + PAGE >= total} iconRight={<ChevronRight className="h-4 w-4" />} onClick={() => setOffset(offset + PAGE)}>{t('partner.page.next')}</Button>
        </nav>
      )}
    </div>
  );
}
