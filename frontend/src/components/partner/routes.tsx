'use client';
import { WithSearchParams } from '@/lib/search-params';
import { Dashboard } from './Dashboard';
import { LeadDetail } from './LeadDetail';
import { PartnerPage } from './PartnerPage';
import { TriageView } from './TriageView';

export function DashboardRoute() {
  return <PartnerPage>{(p) => <Dashboard key={p.code} partner={p} />}</PartnerPage>;
}
export function TriageRoute() {
  return <PartnerPage>{(p) => <TriageView key={p.code} partner={p} />}</PartnerPage>;
}
export function LeadRoute() {
  return (
    <WithSearchParams>
      {(sp) => <PartnerPage>{(p) => <LeadDetail partner={p} id={sp.get('id')} />}</PartnerPage>}
    </WithSearchParams>
  );
}
