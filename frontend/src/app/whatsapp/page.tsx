import type { Metadata } from 'next';
import { AppShell } from '@/components/AppShell';
import WhatsAppSim from '@/components/whatsapp/WhatsAppSim';

export const metadata: Metadata = { title: 'WhatsApp' };

export default function Page() {
  return (
    <AppShell width="wide" hideStepper>
      <WhatsAppSim />
    </AppShell>
  );
}
