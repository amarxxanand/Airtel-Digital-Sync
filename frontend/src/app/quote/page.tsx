import type { Metadata } from 'next';
import { Suspense } from 'react';
import { AppShell } from '@/components/AppShell';
import QuoteBuilder, { QuoteLoading } from '@/components/quote/QuoteBuilder';

export const metadata: Metadata = { title: 'Your quote' };

export default function Page() {
  return (
    <AppShell width="wide">
      <Suspense fallback={<QuoteLoading />}>
        <QuoteBuilder />
      </Suspense>
    </AppShell>
  );
}
