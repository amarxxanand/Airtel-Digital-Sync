import type { Metadata } from 'next';
import { DashboardRoute } from '@/components/partner/routes';

export const metadata: Metadata = { title: 'Partner dashboard' };

export default function Page() {
  return <DashboardRoute />;
}
