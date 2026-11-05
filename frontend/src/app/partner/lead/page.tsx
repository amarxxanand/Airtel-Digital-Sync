import type { Metadata } from 'next';
import { LeadRoute } from '@/components/partner/routes';

export const metadata: Metadata = { title: 'Lead details' };

export default function Page() {
  return <LeadRoute />;
}
