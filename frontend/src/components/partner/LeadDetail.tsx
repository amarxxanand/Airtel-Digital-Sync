'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, Handshake, Lightbulb, MapPin, Sparkles, Wrench } from 'lucide-react';
import { Badge, ButtonLink, Card, CardTitle, EmptyState, ErrorBanner, Skeleton, Timeline, type TimelineItem } from '@/components/ui';
import { useI18n } from '@/i18n';
import { errorKey } from '@/lib/api';
import { LANGS } from '@/i18n/types';
import { partnerApi, timeAgo, type Factor, type JourneyData, type LeadDetailData, type LeadScoreFull, type PartnerInfo, type QueueItem, type ScoreInput } from '@/lib/api-partner';
import { formatINR } from '@/lib/utils';
import { FactorBars, PropensityBar, RiskBadge, useLabels } from './shared';
import { ScoreGauge } from './Playground';

const JSTAGES = ['advisor_started', 'needs_assessed', 'recommended', 'quote_created', 'quote_accepted', 'kyc_started', 'kyc_verified', 'kyc_failed', 'order_placed', 'activated'];

interface Loaded {
  title: string;
  subtitle: string;
  segmentCode: string | null;
  score: LeadScoreFull | null;
  item: QueueItem | null;
  lead: LeadDetailData | null;
  journey: JourneyData | null;
  profile: [string, string][];
}

const yn = (v: unknown) => (v === 'Y' || v === true ? 'yes' : 'no');

export function LeadDetail({ id, partner }: { id: string | null; partner: PartnerInfo }) {
  const { t, tx, lang } = useI18n();
  const L = useLabels();
  const [d, setD] = useState<Loaded | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!id) return;
    let live = true;
    setD(null); setErr(null);
    (async () => {
      try {
        if (id.startsWith('live:')) {
          const jid = id.slice(5);
          const [journey, queue] = await Promise.all([
            partnerApi.journey(jid),
            partnerApi.queue({ source: 'live', limit: 200 }).catch(() => null),
          ]);
          const item = queue?.items.find((i) => i.id === id) ?? null;
          let score: LeadScoreFull | null = null;
          if (item) {
            const f: ScoreInput = { lead_source: item.lead_source ?? undefined, segment: item.segment_code ?? undefined, city_tier: item.city_tier ?? undefined, preferred_language: item.language_code ?? undefined };
            score = await partnerApi.score(f).catch(() => null);
          }
          if (!live) return;
          setD({
            title: journey.business_name ?? jid, subtitle: jid, segmentCode: item?.segment_code ?? journey.segment, score, item, lead: null, journey,
            profile: [
              [t('partner.p.segment'), L.segment(item?.segment_code ?? journey.segment, item?.segment)],
              [t('partner.p.city'), journey.city ?? '-'],
              [t('partner.p.lang'), LANGS.find((l) => l.code === journey.language)?.native ?? journey.language],
              [t('partner.p.source'), L.source(item?.lead_source)],
              [t('partner.p.phone'), journey.contact_phone_masked ?? '-'],
              [t('partner.p.partner'), journey.partner_code ?? '-'],
            ],
          });
        } else {
          const lid = id.replace(/^hist:/, '');
          const lead = await partnerApi.lead(lid);
          const x = lead.lead;
          if (!live) return;
          setD({
            title: String(x.business_name), subtitle: `${lid} · ${x.business_type ?? ''}`, segmentCode: null, score: lead.score, item: null, lead, journey: null,
            profile: [
              [t('partner.p.segment'), L.segment(null, String(x.segment))],
              [t('partner.p.city'), `${x.city}, ${x.state}`],
              [t('partner.p.lang'), String(x.preferred_language)],
              [t('partner.p.source'), L.source(String(x.lead_source))],
              [t('partner.p.employees'), String(x.employee_count)],
              [t('partner.p.turnover'), String(x.annual_turnover_band)],
              ['GSTIN', t(`partner.d.${yn(x.has_gstin)}` as 'partner.d.yes')],
              ['Udyam', t(`partner.d.${yn(x.has_udyam)}` as 'partner.d.yes')],
              [t('partner.p.provider'), String(x.current_provider)],
              [t('partner.p.spend'), formatINR(Number(x.monthly_telecom_spend_inr))],
              [t('partner.p.contact'), `${x.contact_name ?? '-'} (${x.contact_role ?? '-'})`],
            ],
          });
        }
      } catch (e) { if (live) setErr(t(errorKey(e))); }
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, nonce]);

  const back = (
    <Link href="/partner/triage/" className="mb-4 inline-flex min-h-[44px] items-center gap-2 text-sm font-semibold text-slate-600 hover:text-ink"><ArrowLeft className="h-4 w-4" />{t('partner.lead.back')}</Link>
  );
  if (!id) return <div>{back}<EmptyState icon={<Lightbulb className="h-8 w-8" />} title={t('partner.lead.noId')} action={<ButtonLink href="/partner/triage/">{t('partner.lead.back')}</ButtonLink>} /></div>;
  if (err) return <div>{back}<ErrorBanner message={err} onRetry={() => setNonce((n) => n + 1)} retryLabel={t('common.btn.retry')} /></div>;
  if (!d) return <div>{back}<div className="space-y-4"><Skeleton className="h-24 w-full" /><Skeleton className="h-64 w-full" /><Skeleton className="h-64 w-full" /></div></div>;

  const { score, item, lead, journey } = d;
  const positives: Factor[] = score?.top_positive_factors ?? [];
  const risks: Factor[] = score?.top_risk_factors ?? [];
  const p = score?.propensity_score ?? item?.propensity ?? 0;
  const tier = score?.risk_tier ?? item?.risk_tier ?? 'Medium Risk';
  const assistParams = new URLSearchParams({ assisted: '1', ref: partner.code });
  if (journey) assistParams.set('journey', journey.journey_id); else if (lead) assistParams.set('lead', String(lead.lead.lead_id));
  const play = lead?.recovery.play ?? item?.recommended_action ?? score?.recommended_action;

  const events: TimelineItem[] = (journey?.events ?? []).map((e, i, arr) => {
    const known = JSTAGES.includes(e.stage);
    const failed = e.stage.includes('fail');
    return {
      id: `${e.ts}-${i}`,
      title: known ? tx(`partner.jst.${e.stage}`) : e.stage.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()),
      description: e.actor,
      time: timeAgo(e.ts, lang),
      status: failed ? 'failed' : i === arr.length - 1 && journey?.status !== 'completed' ? 'current' : 'done',
    };
  });

  return (
    <div className="space-y-6">
      {back}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{d.title}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600"><MapPin className="h-4 w-4" />{d.subtitle}{item && <Badge variant={item.source === 'live' ? 'info' : 'neutral'}>{item.source === 'live' ? t('partner.card.live') : t('partner.card.hist')}</Badge>}</p>
        </div>
        <ButtonLink href={`/advisor/?${assistParams.toString()}`} iconLeft={<Handshake className="h-4 w-4" />}>{t('partner.act.assist')}</ButtonLink>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardTitle>{t('partner.lead.profile')}</CardTitle>
          <dl className="mt-3 divide-y divide-slate-100">
            {d.profile.map(([k, v]) => <div key={k} className="flex justify-between gap-4 py-2 text-sm"><dt className="text-slate-500">{k}</dt><dd className="text-right font-semibold text-ink">{v}</dd></div>)}
          </dl>
        </Card>

        <Card className="lg:col-span-3">
          <CardTitle>{t('partner.lead.score')}</CardTitle>
          <div className="mt-2 grid items-center gap-4 sm:grid-cols-2">
            <div><ScoreGauge value={p} /><div className="mt-1 flex justify-center"><RiskBadge tier={tier} /></div></div>
            <div className="space-y-3 text-sm">
              {item && <div><p className="text-slate-500">{t('partner.card.chance')}</p><PropensityBar value={item.stage_adjusted_propensity} tier={item.risk_tier} /></div>}
              {item && <div><p className="text-slate-500">{t('partner.card.value')}</p><p className="text-xl font-extrabold tabular-nums text-ink">{formatINR(item.expected_value_inr)}</p></div>}
              {score?.expected_vs_base != null && <p className="text-slate-600">{t('partner.pg.vs', { x: score.expected_vs_base.toFixed(1) })}</p>}
            </div>
          </div>
          {(positives.length > 0 || risks.length > 0) && (
            <div className="mt-5">
              <h3 className="font-bold text-ink">{t('partner.lead.why')}</h3>
              <p className="mb-3 text-sm text-slate-600">{t('partner.lead.why.sub')} <span className="font-semibold text-success">{t('partner.lead.helps')}</span> / <span className="font-semibold text-danger">{t('partner.lead.hurts')}</span></p>
              <FactorBars positives={positives} risks={risks} />
            </div>
          )}
        </Card>
      </div>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <Card tone="white" className="border-brand-ring">
          <CardTitle className="flex items-center gap-2"><Sparkles className="h-5 w-5 text-brand" />{t('partner.lead.play')}</CardTitle>
          <p className="mt-2 text-ink">{play}</p>
          {item?.additional_actions.map((a) => <p key={a} className="mt-2 text-sm text-slate-600">• {a}</p>)}
        </Card>

        {lead && (
          <Card>
            <CardTitle className="flex items-center gap-2"><Wrench className="h-5 w-5 text-brand" />{t('partner.lead.drop')}</CardTitle>
            <p className="mt-2 text-sm text-slate-500">{t('partner.lead.stage')}</p>
            <p className="font-semibold text-ink">{L.stage(String(lead.lead.stage_reached))}</p>
            <p className="mt-2 text-sm text-slate-500">{t('partner.lead.reason')}</p>
            <p className="font-semibold text-ink">{String(lead.lead.drop_reason ?? '-')}</p>
            <div className={`mt-4 rounded-xl p-3 text-sm ${lead.recovery.digitally_fixable ? 'bg-success-soft text-ink' : 'bg-warning-soft text-ink'}`}>
              <b>{t('partner.lead.fix')}</b> {lead.recovery.digitally_fixable ? t('partner.lead.fix.yes') : t('partner.lead.fix.no')}
            </div>
          </Card>
        )}

        {journey && (
          <Card>
            <CardTitle>{t('partner.lead.timeline')}</CardTitle>
            <p className="mb-3 mt-1 text-sm text-slate-600">{t('partner.lead.jstage')}: <b className="text-ink">{L.stage(journey.funnel_stage)}</b>{journey.stage_detail ? ` · ${journey.stage_detail}` : ''}</p>
            {events.length ? <Timeline items={events} /> : <p className="text-sm text-slate-500">{t('partner.lead.noEvents')}</p>}
          </Card>
        )}
      </div>
    </div>
  );
}
