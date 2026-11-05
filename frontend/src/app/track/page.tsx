'use client';
import { AppShell } from '@/components/AppShell';
import { TrackView } from '@/components/track/TrackView';
import { WithSearchParams } from '@/lib/search-params';

export default function Page() {
  return (
    <AppShell width="wide">
      <WithSearchParams>{(sp) => <TrackView token={sp.get('t')} demo={sp.get('demo') === '1'} />}</WithSearchParams>
    </AppShell>
  );
}
