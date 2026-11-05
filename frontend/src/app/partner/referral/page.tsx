import type { Metadata } from 'next';
import { PartnerShell } from '@/components/PartnerShell';
import { Placeholder } from '@/components/Placeholder';

export const metadata: Metadata = { title: 'Referral QR' };

export default function Page() {
  return (
    <PartnerShell>
      <Placeholder title="Referral QR" description="Your referral link and QR code for omnichannel attribution." route="/partner/referral/" />
    </PartnerShell>
  );
}
