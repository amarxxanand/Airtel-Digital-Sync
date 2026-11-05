import type { Metadata } from 'next';
import { TriageRoute } from '@/components/partner/routes';

export const metadata: Metadata = { title: 'Triage queue' };

export default function Page() {
  return <TriageRoute />;
}
