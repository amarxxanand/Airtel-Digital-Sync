'use client';
import { AppShell } from '@/components/AppShell';
import { ButtonLink } from '@/components/ui/Button';
import { useI18n } from '@/i18n';
import { Compass } from 'lucide-react';

export default function NotFound() {
  const { t } = useI18n();
  return (
    <AppShell hideStepper>
      <div className="flex flex-col items-center py-16 text-center">
        <span className="grid h-16 w-16 place-items-center rounded-2xl bg-slate-100 text-slate-500"><Compass className="h-8 w-8" /></span>
        <h1 className="mt-5 text-3xl font-extrabold text-ink">{t('common.notfound.title')}</h1>
        <p className="mt-2 text-slate-600">{t('common.err.notFound')}</p>
        <ButtonLink href="/" className="mt-6">{t('common.notfound.cta')}</ButtonLink>
      </div>
    </AppShell>
  );
}
