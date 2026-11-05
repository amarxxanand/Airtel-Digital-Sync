import type { Metadata } from 'next';
import { Suspense } from 'react';
import { AppShell } from '@/components/AppShell';
import { QuoteLoading } from '@/components/quote/QuoteBuilder';
import SharedQuote from '@/components/quote/SharedQuote';

export const metadata: Metadata = { title: 'Shared quote' };

export default function Page() {
  return (
    <AppShell width="wide" hideStepper>
      <Suspense fallback={<QuoteLoading />}>
        <SharedQuote />
      </Suspense>
    </AppShell>
  );
}
