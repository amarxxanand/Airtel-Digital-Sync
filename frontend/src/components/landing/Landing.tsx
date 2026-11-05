'use client';
import Link from 'next/link';
import {
  ArrowRight, BadgeCheck, Building2, Camera, Cloud, EyeOff, Factory, Handshake, MessageCircle, MessageSquareText,
  ReceiptIndianRupee, ScanLine, ShieldCheck, Smartphone, Stethoscope, Store, Trash2, Truck, Wifi, WalletCards, Sparkles,
} from 'lucide-react';
import { useI18n, type TKey } from '@/i18n';
import { resumeTarget, useJourney } from '@/lib/journey';
import { Button, ButtonLink } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { LanguagePicker } from '@/components/ui/LanguagePicker';
import { PriceTag } from '@/components/ui/PriceTag';
import { ReferredBadge } from '@/components/ReferredBadge';

function SectionTitle({ title, desc }: { title: string; desc?: string }) {
  return (
    <div className="mb-6 max-w-2xl">
      <h2 className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{title}</h2>
      {desc && <p className="mt-2 text-slate-600">{desc}</p>}
    </div>
  );
}

function ResumeBanner() {
  const { t } = useI18n();
  const j = useJourney();
  if (!j.ready || !j.hasJourney) return null;
  const target = resumeTarget(j);
  return (
    <Card tone="brand" className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-start gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-brand text-white"><Sparkles className="h-5 w-5" /></span>
        <div>
          <p className="font-bold text-ink">{t('landing.resume.title')}</p>
          <p className="text-slate-700">{t('landing.resume.desc')}</p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <ButtonLink href={target.href} size="sm" iconRight={<ArrowRight className="h-4 w-4" />}>{t('landing.resume.btn')}</ButtonLink>
        <Button variant="ghost" size="sm" onClick={() => j.reset()}>{t('landing.resume.reset')}</Button>
      </div>
    </Card>
  );
}

function HeroVisual() {
  const { t } = useI18n();
  const tiles = [Wifi, Smartphone, MessageCircle, Cloud, ShieldCheck, Camera];
  return (
    <div aria-hidden className="relative mx-auto w-full max-w-sm">
      <div className="absolute -inset-6 -z-10 rounded-[2.5rem] bg-gradient-to-br from-brand/15 via-brand-soft to-transparent blur-2xl" />
      <div className="rounded-3xl bg-white p-5 shadow-pop ring-1 ring-slate-100">
        <div className="mb-4 flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-full bg-brand text-white"><MessageSquareText className="h-5 w-5" /></span>
          <div className="flex-1 space-y-1.5"><div className="h-2.5 w-2/3 rounded-full bg-slate-200" /><div className="h-2.5 w-1/3 rounded-full bg-slate-100" /></div>
        </div>
        <div className="grid grid-cols-3 gap-2.5">
          {tiles.map((Icon, i) => (
            <div key={i} className={`grid aspect-square place-items-center rounded-2xl ${i % 2 === 0 ? 'bg-brand-soft text-brand' : 'bg-slate-100 text-slate-700'}`}><Icon className="h-7 w-7" /></div>
          ))}
        </div>
        <div className="mt-4 flex items-end justify-between rounded-2xl bg-ink p-4 text-white">
          <div>
            <p className="text-xs text-white/60">{t('landing.seg.perMonth')}</p>
            <p className="text-3xl font-extrabold tabular-nums">₹3,540</p>
          </div>
          <span className="grid h-9 w-9 place-items-center rounded-full bg-success"><BadgeCheck className="h-5 w-5" /></span>
        </div>
      </div>
    </div>
  );
}

function Hero() {
  const { t } = useI18n();
  return (
    <section className="grid grid-cols-1 items-center gap-10 lg:grid-cols-[1.15fr_.85fr]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="brand" className="!text-sm px-3 py-1.5 leading-snug">{t("landing.hero.eyebrow")}</Badge>
          <ReferredBadge className="sm:hidden" />
        </div>
        <h1 className="mt-4 text-4xl font-extrabold leading-[1.12] tracking-tight text-ink sm:text-5xl">{t('landing.hero.title')}</h1>
        <p className="mt-4 max-w-xl text-lg text-slate-600">{t('landing.hero.subtitle')}</p>
        <div className="mt-7 flex flex-col gap-3 sm:flex-row">
          <ButtonLink href="/advisor/" size="lg" className="lg:whitespace-nowrap" iconRight={<ArrowRight className="h-5 w-5" />}>{t('landing.cta.advisor')}</ButtonLink>
          <ButtonLink href="/whatsapp/" size="lg" variant="secondary" className="lg:whitespace-nowrap" iconLeft={<MessageCircle className="h-5 w-5 text-[#25D366]" />}>{t('landing.cta.whatsapp')}</ButtonLink>
        </div>
      </div>
      <HeroVisual />
    </section>
  );
}

const HOW = [
  { icon: MessageCircle, t: 'landing.how.1.t', d: 'landing.how.1.d' },
  { icon: ReceiptIndianRupee, t: 'landing.how.2.t', d: 'landing.how.2.d' },
  { icon: ScanLine, t: 'landing.how.3.t', d: 'landing.how.3.d' },
  { icon: Truck, t: 'landing.how.4.t', d: 'landing.how.4.d' },
] as const;

function HowItWorks() {
  const { t } = useI18n();
  return (
    <section>
      <SectionTitle title={t('landing.how.title')} />
      <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {HOW.map((h, i) => (
          <li key={i}>
            <Card className="h-full">
              <div className="mb-4 flex items-center justify-between">
                <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-soft text-brand"><h.icon className="h-6 w-6" /></span>
                <span className="text-4xl font-black text-slate-200 tabular-nums">{i + 1}</span>
              </div>
              <h3 className="text-lg font-bold leading-snug text-ink">{t(h.t as TKey)}</h3>
              <p className="mt-1.5 text-slate-600">{t(h.d as TKey)}</p>
            </Card>
          </li>
        ))}
      </ol>
    </section>
  );
}

const SEGMENTS = [
  { icon: Store, k: 'micro', from: 1500, to: 3000, plus: false },
  { icon: Stethoscope, k: 'prof', from: 3500, to: 7500, plus: false },
  { icon: Building2, k: 'multi', from: 8000, to: 22000, plus: false },
  { icon: Factory, k: 'mfg', from: 12000, to: 40000, plus: true },
] as const;

function Segments() {
  const { t } = useI18n();
  return (
    <section>
      <SectionTitle title={t('landing.seg.title')} desc={t('landing.seg.desc')} />
      <div className="grid gap-4 sm:grid-cols-2">
        {SEGMENTS.map((s) => (
          <Link key={s.k} href={`/advisor/?segment=${s.k}`} className="group block rounded-2xl">
            <Card interactive className="flex h-full flex-col">
              <span className="mb-4 grid h-12 w-12 place-items-center rounded-2xl bg-ink text-white"><s.icon className="h-6 w-6" /></span>
              <h3 className="text-lg font-bold text-ink">{t(`landing.seg.${s.k}.t` as TKey)}</h3>
              <p className="mt-1.5 flex-1 text-slate-600">{t(`landing.seg.${s.k}.d` as TKey)}</p>
              <div className="mt-5 flex items-end justify-between gap-2 border-t border-slate-100 pt-4">
                <PriceTag amount={s.from} to={s.to} plus={s.plus} size="md" suffix={t('landing.seg.perMonth')} />
                <ArrowRight className="mb-1 h-5 w-5 shrink-0 text-slate-400 transition group-hover:translate-x-1 group-hover:text-brand" />
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </section>
  );
}

const TRUST = [
  { icon: ShieldCheck, k: 'dpdp' },
  { icon: EyeOff, k: 'mask' },
  { icon: Trash2, k: 'delete' },
  { icon: WalletCards, k: 'fees' },
] as const;

function TrustStrip() {
  const { t } = useI18n();
  return (
    <section className="rounded-3xl bg-ink p-6 text-white sm:p-10">
      <h2 className="text-2xl font-extrabold tracking-tight sm:text-3xl">{t('landing.trust.title')}</h2>
      <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {TRUST.map((x) => (
          <div key={x.k} className="flex gap-3">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-white/10 text-white"><x.icon className="h-5 w-5" /></span>
            <div>
              <h3 className="font-bold leading-snug">{t(`landing.trust.${x.k}.t` as TKey)}</h3>
              <p className="mt-1 text-sm text-white/70">{t(`landing.trust.${x.k}.d` as TKey)}</p>
            </div>
          </div>
        ))}
      </div>
      <Link href="/privacy/" className="mt-7 inline-flex min-h-[44px] items-center gap-2 font-semibold text-white underline underline-offset-4 hover:text-white/80">
        {t('landing.privacy.link')} <ArrowRight className="h-4 w-4" />
      </Link>
    </section>
  );
}

function PartnerCTA() {
  const { t } = useI18n();
  return (
    <Card tone="soft" className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-start gap-4">
        <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-white text-brand shadow-card"><Handshake className="h-6 w-6" /></span>
        <div>
          <h2 className="text-lg font-bold text-ink">{t('landing.partner.title')}</h2>
          <p className="mt-1 max-w-xl text-slate-600">{t('landing.partner.desc')}</p>
        </div>
      </div>
      <ButtonLink href="/partner/" variant="secondary" className="shrink-0">{t('landing.partner.cta')}</ButtonLink>
    </Card>
  );
}

export function Landing() {
  const { t } = useI18n();
  return (
    <div className="space-y-14 sm:space-y-20">
      <ResumeBanner />
      <Hero />
      <section aria-labelledby="lang-h">
        <div className="mb-5 max-w-2xl">
          <h2 id="lang-h" className="text-2xl font-extrabold tracking-tight text-ink sm:text-3xl">{t('landing.lang.title')}</h2>
          <p className="mt-2 text-slate-600">{t('landing.lang.desc')}</p>
        </div>
        <LanguagePicker />
      </section>
      <HowItWorks />
      <Segments />
      <TrustStrip />
      <PartnerCTA />
    </div>
  );
}
