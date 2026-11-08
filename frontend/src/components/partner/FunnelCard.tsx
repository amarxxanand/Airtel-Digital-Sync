'use client';
import { Bar, BarChart, CartesianGrid, Legend, Tooltip, XAxis, YAxis } from 'recharts';
import { Card, CardTitle, Skeleton } from '@/components/ui';
import { useI18n } from '@/i18n';
import type { PartnerDashboardData } from '@/lib/api-partner';
import { formatNumber } from '@/lib/utils';
import { ChartBox, useLabels, WrapTick } from './shared';

export function FunnelCard({ data, loading }: { data: PartnerDashboardData | null; loading: boolean }) {
  const { t } = useI18n();
  const L = useLabels();
  const rows = data
    ? data.historical_funnel.map((h, i) => ({
        stage: L.stage(h.stage),
        historical: h.cumulative_pct,
        digital: data.digital_funnel[i]?.cumulative_pct ?? 0,
        hCount: h.count,
        dCount: data.digital_funnel[i]?.count ?? 0,
      }))
    : [];
  const last = rows[rows.length - 1];
  return (
    <Card className="h-full min-w-0 overflow-hidden">
      <CardTitle>{t('partner.funnel.title')}</CardTitle>
      <p className="mt-1 text-sm text-slate-600">{t('partner.funnel.sub')}</p>
      {loading || !last ? (
        <Skeleton className="mt-4 h-72 w-full" />
      ) : (
        <>
          <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <span className="text-slate-600">{t('partner.funnel.hist')}: <b className="text-ink">{last.historical}%</b> <span className="text-slate-400">({formatNumber(rows[0].hCount)} → {formatNumber(last.hCount)})</span></span>
            <span className="text-slate-600">{t('partner.funnel.dig')}: <b className="text-brand">{last.digital}%</b></span>
          </div>
          <div className="mt-2">
            <ChartBox height={340} label={t('partner.funnel.title')}>
              {(w) => (
              <BarChart width={w} height={340} data={rows} layout="vertical" margin={{ left: 0, right: 28, top: 8, bottom: 0 }} barGap={2}>
                <CartesianGrid horizontal={false} stroke="#34343c" />
                <XAxis type="number" domain={[0, 100]} tickFormatter={(v) => `${v}%`} fontSize={11} stroke="#9a9aa6" />
                <YAxis type="category" dataKey="stage" width={100} tick={<WrapTick width={84} />} interval={0} axisLine={false} tickLine={false} />
                <Tooltip formatter={(v, n, p) => [`${v}% (${formatNumber(n === 'digital' ? p.payload.dCount : p.payload.hCount)})`, n === 'digital' ? t('partner.funnel.dig') : t('partner.funnel.hist')] as [string, string]} />
                <Legend formatter={(v) => (v === 'digital' ? t('partner.funnel.dig') : t('partner.funnel.hist'))} wrapperStyle={{ fontSize: 12 }} />
                <Bar isAnimationActive={false} dataKey="historical" fill="#6b6b78" radius={[0, 4, 4, 0]} barSize={10} />
                <Bar isAnimationActive={false} dataKey="digital" fill="#E40000" radius={[0, 4, 4, 0]} barSize={10} />
              </BarChart>
              )}
            </ChartBox>
          </div>
        </>
      )}
    </Card>
  );
}
