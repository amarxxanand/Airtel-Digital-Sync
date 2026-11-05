'use client';
import { useEffect, useState } from 'react';
import { BadgeCheck, Building2, Cable, Check, MapPin, Store, Target, Users, Wallet, Network, RefreshCw } from 'lucide-react';
import { useI18n } from '@/i18n';
import { Button, formatINR } from '@/components/ui';
import type { BusinessProfile } from '@/lib/types';

type Tri = 'unknown' | 'yes' | 'no';
const tri = (v: boolean | null | undefined): Tri => (v === true ? 'yes' : v === false ? 'no' : 'unknown');
const fromTri = (v: Tri): boolean | null => (v === 'yes' ? true : v === 'no' ? false : null);
const pretty = (s: string) => s.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());

export function profileCount(p: BusinessProfile): number {
  return [p.business_type, p.city, p.employee_count, p.num_sites, p.has_gstin, p.has_udyam, p.monthly_budget_inr, p.current_internet].filter((v) => v !== null && v !== undefined && v !== '').length + (p.needs?.length ? 1 : 0);
}

function Chip2({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <li className="flex items-center gap-3 rounded-xl bg-slate-50 px-3 py-2.5">
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-white text-slate-600 ring-1 ring-slate-200">{icon}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-xs text-slate-500">{label}</span>
        <span className="block break-words text-sm font-semibold text-ink">{value}</span>
      </span>
    </li>
  );
}

const inputCls = 'min-h-[44px] w-full rounded-xl border border-slate-300 bg-white px-3 text-[15px] text-ink placeholder:text-slate-400';

export function ProfilePanel({ profile, segmentLabel, editable, busy, onSave }: {
  profile: BusinessProfile;
  segmentLabel?: string;
  editable: boolean;
  busy: boolean;
  onSave: (patch: BusinessProfile, recommendNow: boolean) => void;
}) {
  const { t, tx } = useI18n();
  const [f, setF] = useState({ type: '', city: '', emp: '', sites: '', budget: '', net: '', gst: 'unknown' as Tri, udyam: 'unknown' as Tri });

  useEffect(() => {
    setF({
      type: profile.business_type ?? '', city: profile.city ?? '', emp: profile.employee_count?.toString() ?? '', sites: profile.num_sites?.toString() ?? '',
      budget: profile.monthly_budget_inr?.toString() ?? '', net: profile.current_internet ?? '', gst: tri(profile.has_gstin), udyam: tri(profile.has_udyam),
    });
  }, [profile]);

  const yn = (v: boolean | null | undefined) => (v === true ? t('advisor.profile.yes') : v === false ? t('advisor.profile.no') : '');

  if (editable) {
    const num = (s: string) => (s.trim() === '' || Number.isNaN(Number(s)) ? null : Math.max(0, Math.round(Number(s))));
    const build = (): BusinessProfile => {
      const p: BusinessProfile = {};
      if (f.type.trim()) p.business_type = f.type.trim();
      if (f.city.trim()) p.city = f.city.trim();
      const emp = num(f.emp); if (emp && emp >= 1) p.employee_count = emp;
      const sites = num(f.sites); if (sites && sites >= 1) p.num_sites = sites;
      const budget = num(f.budget); if (budget !== null) p.monthly_budget_inr = budget;
      if (f.net.trim()) p.current_internet = f.net.trim();
      const g = fromTri(f.gst); if (g !== null) p.has_gstin = g;
      const u = fromTri(f.udyam); if (u !== null) p.has_udyam = u;
      return p;
    };
    const field = (id: string, label: string, el: React.ReactNode) => (
      <div><label htmlFor={`pp-${id}`} className="mb-1 block text-xs font-semibold text-slate-600">{label}</label>{el}</div>
    );
    const triSel = (id: string, v: Tri, set: (v: Tri) => void) => (
      <select id={`pp-${id}`} value={v} onChange={(e) => set(e.target.value as Tri)} className={inputCls}>
        <option value="unknown">-</option><option value="yes">{t('advisor.profile.yes')}</option><option value="no">{t('advisor.profile.no')}</option>
      </select>
    );
    return (
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); onSave(build(), true); }}>
        <p className="text-sm text-slate-600">{t('advisor.profile.hint')}</p>
        {field('type', t('advisor.profile.type'), <input id="pp-type" className={inputCls} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })} />)}
        {field('city', t('advisor.profile.city'), <input id="pp-city" className={inputCls} value={f.city} onChange={(e) => setF({ ...f, city: e.target.value })} />)}
        <div className="grid grid-cols-2 gap-3">
          {field('emp', t('advisor.profile.employees'), <input id="pp-emp" inputMode="numeric" className={inputCls} value={f.emp} onChange={(e) => setF({ ...f, emp: e.target.value })} />)}
          {field('sites', t('advisor.profile.sites'), <input id="pp-sites" inputMode="numeric" className={inputCls} value={f.sites} onChange={(e) => setF({ ...f, sites: e.target.value })} />)}
        </div>
        <div className="grid grid-cols-2 gap-3">
          {field('gst', t('advisor.profile.gst'), triSel('gst', f.gst, (v) => setF({ ...f, gst: v })))}
          {field('udyam', t('advisor.profile.udyam'), triSel('udyam', f.udyam, (v) => setF({ ...f, udyam: v })))}
        </div>
        {field('budget', `${t('advisor.profile.budget')} (₹)`, <input id="pp-budget" inputMode="numeric" className={inputCls} value={f.budget} onChange={(e) => setF({ ...f, budget: e.target.value })} />)}
        {field('net', t('advisor.profile.internet'), <input id="pp-net" className={inputCls} value={f.net} onChange={(e) => setF({ ...f, net: e.target.value })} />)}
        {!!profile.needs?.length && <p className="text-sm text-slate-600"><span className="font-semibold text-ink">{t('advisor.profile.needs')}: </span>{profile.needs.map((n) => (tx(`advisor.need.${n}`) === `advisor.need.${n}` ? pretty(n) : tx(`advisor.need.${n}`))).join(', ')}</p>}
        <div className="flex flex-col gap-2 pt-1">
          <Button type="submit" block loading={busy} iconLeft={<RefreshCw className="h-4 w-4" aria-hidden />}>{t('advisor.profile.recommend')}</Button>
          <Button type="button" block variant="secondary" disabled={busy} onClick={() => onSave(build(), false)} iconLeft={<Check className="h-4 w-4" aria-hidden />}>{t('advisor.profile.save')}</Button>
        </div>
      </form>
    );
  }

  const rows: { icon: React.ReactNode; label: string; value: string }[] = [];
  const ic = 'h-4 w-4';
  if (profile.business_type) rows.push({ icon: <Store className={ic} />, label: t('advisor.profile.type'), value: segmentLabel ? `${profile.business_type} · ${segmentLabel}` : profile.business_type });
  if (profile.city) rows.push({ icon: <MapPin className={ic} />, label: t('advisor.profile.city'), value: profile.city_tier ? `${profile.city} · ${t('advisor.profile.tier', { n: profile.city_tier })}` : profile.city });
  if (profile.employee_count != null) rows.push({ icon: <Users className={ic} />, label: t('advisor.profile.employees'), value: String(profile.employee_count) });
  if (profile.num_sites != null) rows.push({ icon: <Building2 className={ic} />, label: t('advisor.profile.sites'), value: String(profile.num_sites) });
  if (profile.has_gstin != null) rows.push({ icon: <BadgeCheck className={ic} />, label: t('advisor.profile.gst'), value: yn(profile.has_gstin) });
  if (profile.has_udyam != null) rows.push({ icon: <BadgeCheck className={ic} />, label: t('advisor.profile.udyam'), value: yn(profile.has_udyam) });
  if (profile.monthly_budget_inr != null) rows.push({ icon: <Wallet className={ic} />, label: t('advisor.profile.budget'), value: formatINR(profile.monthly_budget_inr) });
  if (profile.current_internet) rows.push({ icon: <Network className={ic} />, label: t('advisor.profile.internet'), value: profile.current_internet });
  if (profile.needs?.length) rows.push({ icon: <Target className={ic} />, label: t('advisor.profile.needs'), value: profile.needs.map((n) => (tx(`advisor.need.${n}`) === `advisor.need.${n}` ? pretty(n) : tx(`advisor.need.${n}`))).join(', ') });

  if (!rows.length) {
    return (
      <div className="flex flex-col items-center gap-2 py-6 text-center">
        <Cable className="h-8 w-8 text-slate-300" aria-hidden />
        <p className="text-sm text-slate-600">{t('advisor.profile.empty')}</p>
      </div>
    );
  }
  return <ul className="space-y-2">{rows.map((r) => <Chip2 key={r.label} {...r} />)}</ul>;
}
