import type { Metadata } from 'next';
import { Suspense } from 'react';
import { AppShell } from '@/components/AppShell';
import { Skeleton } from '@/components/ui';
import AdvisorChat from '@/components/advisor/AdvisorChat';

export const metadata: Metadata = { title: 'Advisor' };

export default function Page() {
  return (
    <AppShell width="wide" hideStepper={false}>
      <Suspense fallback={<Skeleton className="h-[60dvh] w-full rounded-3xl" />}>
        <AdvisorChat />
      </Suspense>
    </AppShell>
  );
}
