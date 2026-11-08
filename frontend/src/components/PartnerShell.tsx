'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Bot, Home, LayoutDashboard, ListChecks, QrCode, Users } from 'lucide-react';
import { useI18n, type TKey } from '@/i18n';
import { Logo } from '@/components/Logo';
import { LanguageSwitcher } from '@/components/ui/LanguagePicker';
import { cn } from '@/lib/utils';

const NAV: { href: string; key: TKey; icon: typeof Home; match: (p: string) => boolean }[] = [
  { href: '/partner/', key: 'common.partner.dashboard', icon: LayoutDashboard, match: (p) => p === '/partner' || p === '/partner/' },
  { href: '/partner/triage/', key: 'common.partner.triage', icon: ListChecks, match: (p) => p.startsWith('/partner/triage') },
  { href: '/partner/lead/', key: 'common.partner.leads', icon: Users, match: (p) => p.startsWith('/partner/lead') },
  { href: '/advisor/?assisted=1', key: 'common.partner.assisted', icon: Bot, match: () => false },
  { href: '/partner/referral/', key: 'common.partner.referral', icon: QrCode, match: (p) => p.startsWith('/partner/referral') },
];

export function PartnerChip({ name = 'Demo partner', code = 'PRT-DEMO', className }: { name?: string; code?: string; className?: string }) {
  return (
    <div className={cn('flex items-center gap-3 rounded-2xl bg-slate-100 p-2.5', className)}>
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-ink text-sm font-bold text-white">{name.slice(0, 1)}</span>
      <span className="min-w-0 leading-tight">
        <span className="block truncate text-sm font-semibold text-ink">{name}</span>
        <span className="block truncate text-xs text-slate-500">{code}</span>
      </span>
    </div>
  );
}

/**
 * Partner/field-sales shell for /partner/*: sidebar on lg+, top bar + scrollable
 * nav chips on mobile. Pass partner={{name, code}} once real identity is wired.
 */
export function PartnerShell({ children, partner }: { children: React.ReactNode; partner?: { name?: string; code?: string } }) {
  const { t } = useI18n();
  const path = usePathname() ?? '/partner/';
  return (
    <div className="min-h-screen bg-surface lg:flex">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-brand/20 bg-black p-4 lg:sticky lg:top-0 lg:flex lg:h-screen">
        <Logo href="/partner/" />
        <p className="mb-2 mt-8 px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">{t('common.partner.portal')}</p>
        <nav className="flex flex-col gap-1">
          {NAV.map((n) => {
            const on = n.match(path);
            return (
              <Link key={n.key} href={n.href} aria-current={on ? 'page' : undefined} className={cn('flex min-h-[44px] items-center gap-3 rounded-xl px-3 text-[15px] font-semibold transition-colors', on ? 'text-brand-hover ring-1 ring-inset ring-brand/55' : 'text-slate-700 hover:bg-slate-100')}>
                <n.icon className="h-5 w-5" />
                {t(n.key)}
              </Link>
            );
          })}
        </nav>
        <div className="mt-auto space-y-3">
          <Link href="/" className="flex min-h-[44px] items-center gap-3 rounded-xl px-3 text-sm font-semibold text-slate-600 hover:bg-slate-100"><Home className="h-5 w-5" />{t('common.partner.customerSite')}</Link>
          <PartnerChip name={partner?.name ?? t('common.partner.demoName')} code={partner?.code} />
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-40 border-b border-brand/30 bg-black/80 pt-safe backdrop-blur-md lg:hidden">
          <div className="flex h-14 items-center gap-3 px-4">
            <Logo href="/partner/" showProduct={false} />
            <div className="ml-auto flex items-center gap-2"><LanguageSwitcher /></div>
          </div>
          <nav className="flex gap-2 overflow-x-auto px-4 pb-2.5" aria-label={t('common.partner.portal')}>
            {NAV.map((n) => {
              const on = n.match(path);
              return (
                <Link key={n.key} href={n.href} aria-current={on ? 'page' : undefined} className={cn('inline-flex min-h-[44px] shrink-0 items-center gap-2 rounded-full px-4 text-sm font-semibold', on ? 'bg-brand text-white' : 'bg-slate-100 text-slate-700')}>
                  <n.icon className="h-4 w-4" />
                  {t(n.key)}
                </Link>
              );
            })}
          </nav>
        </header>
        <div className="hidden items-center justify-end gap-3 border-b border-brand/20 bg-black/60 px-8 py-3 lg:flex">
          <LanguageSwitcher />
        </div>
        <main className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">{children}</main>
      </div>
    </div>
  );
}
