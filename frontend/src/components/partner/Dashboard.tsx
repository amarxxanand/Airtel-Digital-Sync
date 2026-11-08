'use client';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Activity, CheckCircle2, Clock, Database, FileText, IndianRupee, Percent, ShoppingBag, Users, Zap } from 'lucide-react';
import { Badge, Button, Card, CardTitle, EmptyState, ErrorBanner, Modal, Skeleton, StatCard, useToast } from '@/components/ui';
import { useI18n } from '@/i18n';
import { ApiError, errorKey } from '@/lib/api';
import { partnerApi, timeAgo, type CommissionEvent, type PartnerDashboardData, type PartnerInfo } from '@/lib/api-partner';
import { formatINR } from '@/lib/utils';
import { CountUp } from '@/components/ui/CountUp';
import { FunnelCard } from './FunnelCard';
import { ModelCard } from './ModelCard';
import { Playground } from './Playground';
import { ReferralCard } from './ReferralCard';

const TOKEN_KEY = 'udyam.adminToken';
const EVENT_ICON: Record<string, typeof Users> = { lead: Users, quote: FileText, order: ShoppingBag, activation: CheckCircle2 };

function Activity_({ events, loading }: { events: CommissionEvent[] | null; loading: boolean }) {
  const { t, tx, lang } = useI18n();
  return (
    <Card>
      <CardTitle className="mb-3 flex items-center gap-2"><Activity className="h-5 w-5 text-brand" />{t('partner.recent.title')}</CardTitle>
      {loading ? (
        <div className="space-y-3">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
      ) : !events || events.length === 0 ? (
        <EmptyState icon={<Zap className="h-8 w-8" />} title={t('partner.recent.empty')} />
      ) : (
        <ul className="divide-y divide-slate-100">
          {events.map((e, i) => {
            const Icon = EVENT_ICON[e.event] ?? Zap;
            return (
              <li key={`${e.journey_id}-${e.event}-${i}`}>
                <Link href={`/partner/lead/?id=${encodeURIComponent(`live:${e.journey_id}`)}`} className="flex min-h-[44px] items-center gap-3 py-2.5 hover:bg-slate-50">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-slate-100 text-slate-600"><Icon className="h-4 w-4" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-ink">{tx(`partner.ev.${e.event}`)}</span>
                    <span className="block truncate text-xs text-slate-500">{e.journey_id} · {timeAgo(e.ts, lang)}</span>
                  </span>
                  {e.commission_inr > 0 ? <Badge variant="success">+{formatINR(e.commission_inr)}</Badge> : e.value_inr > 0 ? <span className="text-sm tabular-nums text-slate-500">{formatINR(e.value_inr)}</span> : null}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

export function Dashboard({ partner }: { partner: PartnerInfo }) {
  const { t } = useI18n();
  const toast = useToast();
  const [data, setData] = useState<PartnerDashboardData | null>(null);
  const [events, setEvents] = useState<CommissionEvent[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tokenOpen, setTokenOpen] = useState(false);
  const [token, setToken] = useState('demo-admin-token');
  const [tokenErr, setTokenErr] = useState(false);
  const [seeding, setSeeding] = useState(false);

  const load = useCallback(() => {
    setErr(null);
    setData(null);
    partnerApi.dashboard(partner.code).then(setData).catch((e) => setErr(t(errorKey(e))));
    partnerApi.commissions(partner.code).then((c) => setEvents(c.events.slice(0, 6))).catch(() => setEvents([]));
  }, [partner.code, t]);
  useEffect(load, [load]);

  const seed = async (tok: string) => {
    setSeeding(true);
    setTokenErr(false);
    try {
      await partnerApi.seed(tok);
      try { window.localStorage.setItem(TOKEN_KEY, tok); } catch { /* ignore */ }
      setTokenOpen(false);
      toast.push({ title: t('partner.seed.done'), variant: 'success' });
      load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) { setTokenErr(true); setTokenOpen(true); }
      else toast.push({ title: t(errorKey(e)), variant: 'error' });
    } finally { setSeeding(false); }
  };
  const onLoadDemo = () => {
    let saved: string | null = null;
    try { saved = window.localStorage.getItem(TOKEN_KEY); } catch { /* ignore */ }
    if (saved) void seed(saved); else setTokenOpen(true);
  };

  const k = data?.kpis;
  const speed = k && k.avg_hours_to_activation != null && k.historical_avg_days_to_activation != null
    ? t('partner.kpi.speed', { h: Math.round(k.avg_hours_to_activation), d: Math.round(k.historical_avg_days_to_activation) }) : undefined;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{t('partner.dash.title')}</h1>
          <p className="mt-1 text-slate-600">{t('partner.dash.sub')}</p>
        </div>
        <Button variant="secondary" iconLeft={<Database className="h-4 w-4" />} loading={seeding} onClick={onLoadDemo}>{t('partner.seed.btn')}</Button>
      </div>

      {err && <ErrorBanner message={err} onRetry={load} retryLabel={t('common.btn.retry')} />}

      <section aria-label={t('partner.dash.title')} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {!k && !err
          ? Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-28 w-full" />)
          : k && (
            <>
              <StatCard label={t('partner.kpi.journeys')} value={<CountUp value={k.digital_journeys} />} icon={<Users className="h-5 w-5" />} />
              <StatCard label={t('partner.kpi.quotes')} value={<CountUp value={k.quotes} />} icon={<FileText className="h-5 w-5" />} />
              <StatCard label={t('partner.kpi.orders')} value={<CountUp value={k.orders} />} icon={<ShoppingBag className="h-5 w-5" />} />
              <StatCard label={t('partner.kpi.activations')} value={<CountUp value={k.activations} />} icon={<CheckCircle2 className="h-5 w-5" />} hint={speed} />
              <StatCard label={t('partner.kpi.conversion')} value={<CountUp value={k.conversion_pct} format={(n) => `${n.toFixed(1)}%`} />} icon={<Percent className="h-5 w-5" />}
                delta={{ value: `${(k.conversion_pct / k.historical_conversion_pct).toFixed(1)}x`, positive: k.conversion_pct >= k.historical_conversion_pct }}
                hint={t('partner.kpi.vsHist', { pct: k.historical_conversion_pct })} className="col-span-2 lg:col-span-1" />
              <StatCard label={t('partner.kpi.earned')} value={<CountUp value={k.commission_earned_inr} format={formatINR} />} icon={<IndianRupee className="h-5 w-5" />}
                hint={k.commission_retention_held_inr ? t('partner.kpi.held', { amt: formatINR(k.commission_retention_held_inr) }) : undefined} />
              <StatCard label={t('partner.kpi.pending')} value={<CountUp value={k.commission_pending_inr} format={formatINR} />} icon={<Clock className="h-5 w-5" />} />
              <Link href="/partner/triage/" className="col-span-2 flex min-h-[44px] items-center justify-center rounded-2xl bg-brand p-4 text-center font-bold text-white shadow-card hover:bg-brand-hover lg:col-span-1">{t('partner.dash.toQueue')}</Link>
            </>
          )}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="min-w-0 lg:col-span-3"><FunnelCard data={data} loading={!data && !err} /></div>
        <div className="min-w-0 lg:col-span-2"><ReferralCard partner={partner} /></div>
      </div>

      <Activity_ events={events} loading={events === null} />
      <ModelCard />
      <Playground />

      <Modal
        open={tokenOpen}
        onClose={() => setTokenOpen(false)}
        title={t('partner.seed.title')}
        closeLabel={t('common.btn.close')}
        footer={<div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setTokenOpen(false)}>{t('common.btn.cancel')}</Button><Button loading={seeding} onClick={() => seed(token.trim())}>{t('partner.seed.go')}</Button></div>}
      >
        <p className="mb-3 text-slate-600">{t('partner.seed.desc')}</p>
        <label className="block text-sm font-semibold text-ink" htmlFor="adm-token">{t('partner.seed.label')}</label>
        <input id="adm-token" value={token} onChange={(e) => setToken(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && seed(token.trim())} autoComplete="off" className="mt-1 min-h-[44px] w-full rounded-xl border border-slate-300 px-3 font-mono text-sm" />
        {tokenErr && <p role="alert" className="mt-2 text-sm font-medium text-danger">{t('partner.seed.bad')}</p>}
      </Modal>
    </div>
  );
}
