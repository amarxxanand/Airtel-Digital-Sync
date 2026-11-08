'use client';
import { Database, Eye, FileLock2, Mail, Scale, ShieldCheck, Target, Timer } from 'lucide-react';
import { useI18n, type TKey } from '@/i18n';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';

function Bullets({ prefix, count }: { prefix: string; count: number }) {
  const { t } = useI18n();
  return (
    <ul className="mt-3 space-y-2.5">
      {Array.from({ length: count }, (_, i) => (
        <li key={i} className="flex gap-3 text-slate-700">
          <span className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
          <span>{t(`privacy.${prefix}.i${i + 1}` as TKey)}</span>
        </li>
      ))}
    </ul>
  );
}

function Section({ icon: Icon, title, children }: { icon: typeof Eye; title: string; children: React.ReactNode }) {
  return (
    <Card>
      <div className="flex items-center gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl text-brand ring-1 ring-brand/40"><Icon className="h-5 w-5" /></span>
        <h2 className="text-xl font-bold leading-snug text-ink">{title}</h2>
      </div>
      <div className="mt-3">{children}</div>
    </Card>
  );
}

export function PrivacyNotice() {
  const { t } = useI18n();
  return (
    <article className="space-y-5">
      <header>
        <Badge variant="info" icon={<ShieldCheck className="h-3.5 w-3.5" />}>DPDP Act 2023</Badge>
        <h1 className="mt-3 text-3xl font-extrabold leading-tight tracking-tight text-ink sm:text-4xl">{t('privacy.title')}</h1>
        <p className="mt-2 text-lg text-slate-600">{t('privacy.subtitle')}</p>
        <p className="mt-2 text-sm text-slate-500">{t('privacy.version')}</p>
      </header>

      <Card tone="brand" className="text-lg font-semibold leading-relaxed text-ink">{t('privacy.summary')}</Card>

      <Section icon={Database} title={t('privacy.s1.title')}>
        <p className="text-slate-700">{t('privacy.s1.intro')}</p>
        <Bullets prefix="s1" count={5} />
      </Section>

      <Section icon={Target} title={t('privacy.s2.title')}>
        <p className="text-slate-700">{t('privacy.s2.body')}</p>
      </Section>

      <Section icon={Timer} title={t('privacy.s3.title')}>
        <Bullets prefix="s3" count={4} />
      </Section>

      <Section icon={FileLock2} title={t('privacy.s4.title')}>
        <p className="text-slate-700">{t('privacy.s4.body')}</p>
        <p className="mt-3 inline-block rounded-lg bg-slate-100 px-3 py-2 font-mono text-sm text-slate-700">GSTIN: 27AB••••••••1Z5 &nbsp; Udyam: UDYAM-MH-••-•••••42</p>
      </Section>

      <Section icon={Scale} title={t('privacy.s5.title')}>
        <p className="text-slate-700">{t('privacy.s5.intro')}</p>
        <Bullets prefix="s5" count={5} />
      </Section>

      <Section icon={Mail} title={t('privacy.s6.title')}>
        <p className="text-slate-700">{t('privacy.s6.body')}</p>
        <div className="mt-3 rounded-xl bg-slate-50 p-4 ring-1 ring-slate-200">
          <p className="font-semibold text-ink">{t('privacy.s6.name')}</p>
          <p className="mt-1 break-all text-slate-700">privacy@accel-business.example</p>
          <p className="text-slate-700">1800-000-0000</p>
        </div>
      </Section>

      <p className="flex items-start gap-2 text-sm text-slate-500"><Eye className="mt-0.5 h-4 w-4 shrink-0" />{t('privacy.note')}</p>
    </article>
  );
}
