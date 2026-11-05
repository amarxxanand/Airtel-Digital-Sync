'use client';
import { LanguageProvider } from '@/i18n';
import { JourneyProvider } from '@/lib/journey';
import { ToastProvider } from '@/components/ui/Toast';

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <LanguageProvider>
      <JourneyProvider>
        <ToastProvider>{children}</ToastProvider>
      </JourneyProvider>
    </LanguageProvider>
  );
}
