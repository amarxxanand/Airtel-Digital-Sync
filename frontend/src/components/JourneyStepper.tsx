'use client';
import { usePathname } from 'next/navigation';
import { useI18n } from '@/i18n';
import { Stepper } from '@/components/ui/Stepper';

/** Map the current route to a journey step index. */
export function stepForPath(path: string): number {
  if (path.startsWith('/advisor')) return 0;
  if (path.startsWith('/quote') || path.startsWith('/q/')) return 1;
  if (path.startsWith('/kyc')) return 2;
  if (path.startsWith('/track')) return 3;
  return -1;
}

export function JourneyStepper({ current, compact, className }: { current?: number; compact?: boolean; className?: string }) {
  const { t } = useI18n();
  const path = usePathname() ?? '/';
  const idx = current ?? stepForPath(path);
  const steps = [
    { key: 'discover', label: t('common.stepper.discover') },
    { key: 'quote', label: t('common.stepper.quote') },
    { key: 'kyc', label: t('common.stepper.kyc') },
    { key: 'track', label: t('common.stepper.track') },
  ];
  return <Stepper steps={steps} current={idx} compact={compact} ariaLabel={t('common.stepper.aria')} className={className} />;
}
