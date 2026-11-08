'use client';
import Link from 'next/link';
import { UserCog } from 'lucide-react';
import { useI18n } from '@/i18n';
import { Logo } from '@/components/Logo';
import { JourneyStepper, stepForPath } from '@/components/JourneyStepper';
import { ReferredBadge } from '@/components/ReferredBadge';
import { LanguageSwitcher } from '@/components/ui/LanguagePicker';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';

/**
 * Customer shell: sticky header (logo, stepper on md+, language, partner login),
 * centred content column, footer. Use <AppShell> in every customer-facing page.
 * width="wide" widens the column (quote builder, demo console).
 */
export function AppShell({ children, width = 'narrow', hideStepper }: { children: React.ReactNode; width?: 'narrow' | 'wide'; hideStepper?: boolean }) {
  const { t } = useI18n();
  const path = usePathname() ?? '/';
  const showMobileStepper = !hideStepper && stepForPath(path) >= 0;
  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[70] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:shadow-pop">{t('common.misc.skip')}</a>
      <header className="sticky top-0 z-40 border-b border-brand/30 bg-black/80 pt-safe shadow-[0_8px_30px_-12px_rgba(228,0,0,.35)] backdrop-blur-md">
        <div className="mx-auto flex h-16 w-full max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Logo />
          {!hideStepper && <JourneyStepper className="mx-6 hidden max-w-xl flex-1 md:flex" />}
          <div className="ml-auto flex items-center gap-2">
            <ReferredBadge className="hidden sm:inline-flex" />
            <LanguageSwitcher />
            <Link href="/partner/" className="hidden min-h-[44px] items-center gap-1.5 rounded-xl px-3 text-sm font-semibold text-slate-700 hover:bg-slate-100 sm:inline-flex">
              <UserCog className="h-4 w-4" />
              {t('common.nav.partnerLogin')}
            </Link>
          </div>
        </div>
        {showMobileStepper && (
          <div className="border-t border-slate-100 px-4 py-2.5 md:hidden"><JourneyStepper compact /></div>
        )}
      </header>

      <main id="main" className={cn('mx-auto w-full flex-1 px-4 py-6 sm:px-6 sm:py-10', width === 'wide' ? 'max-w-6xl' : 'max-w-2xl')}>
        {children}
      </main>

      <footer className="border-t border-brand/25 bg-black pb-safe">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-6 text-sm text-slate-600 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="space-y-1">
            <Logo href={null} showProduct={false} className="scale-90 origin-left" />
            <p>{t('common.footer.synthetic')}</p>
          </div>
          <nav className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <Link href="/privacy/" className="inline-flex min-h-[44px] items-center font-semibold text-ink underline-offset-4 hover:underline">{t('common.footer.privacy')}</Link>
            <Link href="/partner/" className="inline-flex min-h-[44px] items-center sm:hidden">{t('common.nav.partnerLogin')}</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
