import type { Metadata } from 'next';
import { AppShell } from '@/components/AppShell';
import { DemoConsole } from '@/components/demo/DemoConsole';

export const metadata: Metadata = { title: 'Judge console' };

export default function Page() {
  return (
    <AppShell width="wide" hideStepper>
      <DemoConsole />
    </AppShell>
  );
}
