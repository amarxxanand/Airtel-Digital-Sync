import { AppShell } from '@/components/AppShell';
import { Landing } from '@/components/landing/Landing';

export default function HomePage() {
  return (
    <AppShell width="wide">
      <Landing />
    </AppShell>
  );
}
