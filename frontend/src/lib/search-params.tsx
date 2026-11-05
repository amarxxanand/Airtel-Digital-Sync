'use client';
/**
 * Static-export rule: any page reading query params must call useSearchParams()
 * inside a client component that is wrapped in <Suspense>. Use this helper:
 *
 *   export default function Page() {
 *     return <WithSearchParams>{(sp) => <QuoteView id={sp.get('id')} />}</WithSearchParams>;
 *   }
 *
 * (The page file must start with 'use client' because the child is a function.)
 */
import { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import { Skeleton } from '@/components/ui/Skeleton';

function Inner({ children }: { children: (sp: URLSearchParams) => React.ReactNode }) {
  const sp = useSearchParams();
  return <>{children(sp as unknown as URLSearchParams)}</>;
}

export function WithSearchParams({
  children,
  fallback,
}: {
  children: (sp: URLSearchParams) => React.ReactNode;
  fallback?: React.ReactNode;
}) {
  return (
    <Suspense fallback={fallback ?? <Skeleton className="h-40 w-full" />}>
      <Inner>{children}</Inner>
    </Suspense>
  );
}
