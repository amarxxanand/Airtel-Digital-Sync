import { AlertTriangle, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from './Button';

export function ErrorBanner({ message, detail, onRetry, retryLabel = 'Try again', tone = 'error', className }: { message: string; detail?: string; onRetry?: () => void; retryLabel?: string; tone?: 'error' | 'warning'; className?: string }) {
  const Icon = tone === 'error' ? XCircle : AlertTriangle;
  return (
    <div role="alert" className={cn('flex items-start gap-3 rounded-2xl p-4 ring-1', tone === 'error' ? 'bg-danger-soft text-danger-strong ring-danger/20' : 'bg-warning-soft text-warning-strong ring-warning/30', className)}>
      <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', tone === 'error' ? 'text-danger' : 'text-warning')} />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{message}</p>
        {detail && <p className="mt-0.5 break-words text-sm opacity-80">{detail}</p>}
        {onRetry && <Button variant="secondary" size="sm" className="mt-3" onClick={onRetry}>{retryLabel}</Button>}
      </div>
    </div>
  );
}
