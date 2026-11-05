'use client';
import { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import { Placeholder } from '@/components/Placeholder';
import { Skeleton } from '@/components/ui/Skeleton';

/**
 * Reference implementation of the static-export query-param pattern:
 * page.tsx (server, exports metadata) renders <Suspense><ClientView/></Suspense>,
 * and ClientView (a 'use client' component) calls useSearchParams().
 * Page agents: copy this shape for /quote/?id=, /q/?t=, /kyc/?app=, /track/?t=, /partner/lead/?id=.
 */
function Inner({ title, description, route, param }: { title: string; description: string; route: string; param: string }) {
  const sp = useSearchParams();
  const value = sp.get(param);
  return <Placeholder title={title} description={value ? `${description} (${param}=${value})` : description} route={route} />;
}

export function ParamPlaceholder(props: { title: string; description: string; route: string; param: string }) {
  return (
    <Suspense fallback={<Skeleton className="h-48 w-full" />}>
      <Inner {...props} />
    </Suspense>
  );
}
