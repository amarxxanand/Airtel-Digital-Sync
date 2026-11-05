'use client';
import { WithSearchParams } from '@/lib/search-params';
import { Skeleton } from '@/components/ui/Skeleton';
import { KycFlow } from './KycFlow';

export function KycEntry() {
  return (
    <WithSearchParams fallback={<div className="mx-auto max-w-2xl space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-64 w-full" /></div>}>
      {(sp) => <KycFlow sp={sp} />}
    </WithSearchParams>
  );
}
