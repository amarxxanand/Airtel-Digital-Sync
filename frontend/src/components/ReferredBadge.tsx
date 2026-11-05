'use client';
import { Handshake } from 'lucide-react';
import { useI18n } from '@/i18n';
import { useJourney } from '@/lib/journey';
import { Badge } from '@/components/ui/Badge';

export function ReferredBadge({ className }: { className?: string }) {
  const { t } = useI18n();
  const { partnerCode } = useJourney();
  if (!partnerCode) return null;
  return (
    <Badge variant="info" icon={<Handshake className="h-3.5 w-3.5" />} className={className}>
      {t('common.misc.referredBy', { code: partnerCode })}
    </Badge>
  );
}
