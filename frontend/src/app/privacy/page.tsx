import type { Metadata } from 'next';
import { AppShell } from '@/components/AppShell';
import { PrivacyNotice } from '@/components/privacy/PrivacyNotice';

export const metadata: Metadata = { title: 'Privacy notice' };

export default function PrivacyPage() {
  return (
    <AppShell hideStepper>
      <PrivacyNotice />
    </AppShell>
  );
}
