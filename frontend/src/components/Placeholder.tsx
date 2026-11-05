'use client';
import { Hammer } from 'lucide-react';
import { useI18n } from '@/i18n';
import { Card } from '@/components/ui/Card';
import { Skeleton } from '@/components/ui/Skeleton';
import { Badge } from '@/components/ui/Badge';

/** "Coming soon" skeleton used by routes that page agents will replace. */
export function Placeholder({ title, description, route }: { title: string; description: string; route: string }) {
  const { t } = useI18n();
  return (
    <div className="space-y-6">
      <div>
        <Badge variant="warning" icon={<Hammer className="h-3.5 w-3.5" />}>{t('common.misc.soon')}</Badge>
        <h1 className="mt-3 text-3xl font-extrabold tracking-tight text-ink">{title}</h1>
        <p className="mt-2 text-lg text-slate-600">{description}</p>
        <p className="mt-1 font-mono text-sm text-slate-400">{route}</p>
      </div>
      <Card className="space-y-4">
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
        <Skeleton className="h-12 w-40" />
      </Card>
      <p className="text-slate-500">{t('common.misc.soonDesc')}</p>
    </div>
  );
}
