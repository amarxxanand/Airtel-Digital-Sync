'use client';
import { useLayoutEffect, useRef, useState } from 'react';
import { Badge, type BadgeVariant } from '@/components/ui';
import { useI18n } from '@/i18n';
import { cn } from '@/lib/utils';
import type { Factor, RiskTier } from '@/lib/api-partner';

const STAGE_KEY: Record<string, string> = {
  'Lead': 'lead', 'Contacted': 'contacted', 'Needs assessed': 'needs', 'Quote accepted': 'quote', 'KYC complete': 'kyc', 'Activated': 'activated',
};
const RISK_KEY: Record<RiskTier, string> = { 'High Propensity': 'high', 'Medium Risk': 'medium', 'High Risk': 'low' };
const RISK_VARIANT: Record<RiskTier, BadgeVariant> = { 'High Propensity': 'success', 'Medium Risk': 'warning', 'High Risk': 'danger' };
const SEG_KEY: Record<string, string> = { micro: 'micro', prof: 'prof', multi: 'multi', mfg: 'mfg' };
export const SEGMENTS = ['micro', 'prof', 'mfg', 'multi'] as const;
export const SEGMENT_LABEL_TO_CODE: Record<string, string> = {
  'micro retail & services': 'micro', 'professional offices': 'prof', 'small multi-site businesses': 'multi', 'small manufacturers': 'mfg',
};
export const LEAD_SOURCES: { value: string; key: string }[] = [
  { value: 'Referral', key: 'ref' }, { value: 'Inbound call', key: 'call' }, { value: 'Channel partner', key: 'cp' },
  { value: 'Field sales', key: 'field' }, { value: 'Website form', key: 'web' }, { value: 'WhatsApp campaign', key: 'wa' },
];

export function useLabels() {
  const { tx } = useI18n();
  return {
    stage: (s: string | null | undefined) => (s && STAGE_KEY[s] ? tx(`partner.stage.${STAGE_KEY[s]}`) : s ?? ''),
    risk: (r: RiskTier) => tx(`partner.risk.${RISK_KEY[r] ?? 'medium'}`),
    segment: (code: string | null | undefined, label?: string | null) => {
      const c = code ?? SEGMENT_LABEL_TO_CODE[(label ?? '').toLowerCase()];
      return c && SEG_KEY[c] ? tx(`partner.seg.${c}`) : label ?? '';
    },
    source: (v: string | null | undefined) => {
      const s = LEAD_SOURCES.find((x) => x.value === v);
      return s ? tx(`partner.src.${s.key}`) : v ?? '';
    },
  };
}

export function RiskBadge({ tier }: { tier: RiskTier }) {
  const L = useLabels();
  return <Badge variant={RISK_VARIANT[tier] ?? 'neutral'}>{L.risk(tier)}</Badge>;
}

export const pct = (p: number, d = 1) => `${(p * 100).toFixed(p < 0.1 ? d : 0)}%`;

export function PropensityBar({ value, tier, className }: { value: number; tier: RiskTier; className?: string }) {
  const color = tier === 'High Propensity' ? 'bg-success' : tier === 'Medium Risk' ? 'bg-warning' : 'bg-danger';
  // The scale tops out at 40%: most leads sit well below 20%, so a 0-100% bar would look empty.
  const w = Math.max(3, Math.min(100, (value / 0.4) * 100));
  return (
    <div className={cn('flex items-center gap-2', className)}>
      <div className="h-2.5 min-w-0 flex-1 overflow-hidden rounded-full bg-slate-100" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
        <div className={cn('h-full rounded-full', color)} style={{ width: `${w}%` }} />
      </div>
      <span className="w-12 shrink-0 text-right text-sm font-bold tabular-nums text-ink">{pct(value)}</span>
    </div>
  );
}

/** Diverging bar list: positive (green, right) vs negative (red, left). Labels come from the model, in English. */
export function FactorBars({ positives, risks }: { positives: Factor[]; risks: Factor[] }) {
  const all = [...positives.map((f) => ({ ...f, impact: Math.abs(f.impact) })), ...risks.map((f) => ({ ...f, impact: -Math.abs(f.impact) }))].sort((a, b) => b.impact - a.impact);
  const max = Math.max(0.01, ...all.map((f) => Math.abs(f.impact)));
  return (
    <ul className="space-y-3">
      {all.map((f) => (
        <li key={f.feature + f.label}>
          <p className="mb-1 text-sm font-medium text-ink">{f.label}</p>
          <div className="relative flex h-3 items-center" aria-label={`${f.label}: ${f.impact > 0 ? '+' : ''}${f.impact.toFixed(2)}`}>
            <div className="absolute left-1/2 top-0 h-full w-px bg-slate-300" />
            <div className="flex h-full w-1/2 justify-end"><div className={cn('h-full rounded-l-full bg-danger', f.impact >= 0 && 'hidden')} style={{ width: `${(Math.abs(f.impact) / max) * 100}%` }} /></div>
            <div className="flex h-full w-1/2"><div className={cn('h-full rounded-r-full bg-success', f.impact < 0 && 'hidden')} style={{ width: `${(Math.abs(f.impact) / max) * 100}%` }} /></div>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Wrapping SVG tick for recharts category axes (labels can be long in Indic scripts). */
export function WrapTick({ x = 0, y = 0, payload, width = 100 }: { x?: number; y?: number; payload?: { value: string }; width?: number }) {
  const words = String(payload?.value ?? '').split(' ');
  const lines: string[] = [];
  const maxChars = Math.max(8, Math.floor(width / 6.5));
  for (const w of words) {
    const last = lines[lines.length - 1];
    if (last !== undefined && (last + ' ' + w).length <= maxChars) lines[lines.length - 1] = last + ' ' + w; else lines.push(w);
  }
  const shown = lines.slice(0, 3);
  return (
    <text x={x - 6} y={y - ((shown.length - 1) * 7)} textAnchor="end" fill="currentColor" fontSize={12}>
      {shown.map((l, i) => <tspan key={i} x={x - 6} dy={i === 0 ? 4 : 14}>{l}</tspan>)}
    </text>
  );
}

/** Fixed-width chart host: measures its own box (ResponsiveContainer over-measured inside grid cards on phones). */
export function ChartBox({ height, label, children }: { height: number; label: string; children: (width: number) => React.ReactElement }) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setW(Math.floor(el.getBoundingClientRect().width));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return <div ref={ref} role="img" aria-label={label} className="w-full min-w-0 max-w-full overflow-hidden" style={{ height }}>{w > 0 ? children(w) : null}</div>;
}
