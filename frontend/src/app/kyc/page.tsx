import type { Metadata } from 'next';
import { AppShell } from '@/components/AppShell';
import { KycEntry } from '@/components/kyc/KycEntry';

export const metadata: Metadata = { title: 'Smart KYC' };

export default function Page() {
  return (
    <AppShell width="wide">
      <KycEntry />
    </AppShell>
  );
}
