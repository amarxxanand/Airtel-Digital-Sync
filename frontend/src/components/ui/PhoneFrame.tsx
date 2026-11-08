import { ArrowLeft, Phone, Video } from 'lucide-react';
import { cn } from '@/lib/utils';

/** Phone bezel for the WhatsApp simulator. `children` is the scrolling chat area. */
export function PhoneFrame({ title = 'Accel Business', subtitle = 'Business account', avatar, children, footer, className }: { title?: string; subtitle?: string; avatar?: React.ReactNode; children: React.ReactNode; footer?: React.ReactNode; className?: string }) {
  return (
    <div className={cn('theme-light mx-auto w-full max-w-[380px] rounded-[2.5rem] bg-ink p-2.5 shadow-pop', className)}>
      <div className="relative flex h-[min(720px,80dvh)] flex-col overflow-hidden rounded-[2rem] bg-[#ECE5DD]">
        <div className="absolute left-1/2 top-2 z-20 h-5 w-24 -translate-x-1/2 rounded-full bg-ink" aria-hidden />
        <header className="flex shrink-0 items-center gap-2 bg-[#075E54] px-3 pb-3 pt-9 text-white">
          <ArrowLeft className="h-5 w-5 opacity-90" aria-hidden />
          <div className="grid h-9 w-9 place-items-center overflow-hidden rounded-full bg-white/90 text-brand">{avatar ?? <span className="text-sm font-black">A</span>}</div>
          <div className="min-w-0 flex-1 leading-tight">
            <p className="truncate text-[15px] font-semibold">{title}</p>
            <p className="truncate text-xs text-white/75">{subtitle}</p>
          </div>
          <Video className="h-5 w-5 opacity-80" aria-hidden />
          <Phone className="h-5 w-5 opacity-80" aria-hidden />
        </header>
        <div className="flex-1 space-y-2 overflow-y-auto px-3 py-3" style={{ backgroundImage: 'radial-gradient(rgba(0,0,0,.035) 1px, transparent 1px)', backgroundSize: '14px 14px' }}>
          {children}
        </div>
        {footer && <div className="shrink-0 bg-[#F0F0F0] p-2">{footer}</div>}
      </div>
    </div>
  );
}
