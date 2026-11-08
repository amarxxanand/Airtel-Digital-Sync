import type { Config } from 'tailwindcss';

/** A colour from a CSS variable holding "R G B", so Tailwind opacity modifiers (bg-ink/10) still work. */
const v = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ['./src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      // Black-and-red theme. Every neutral is a CSS variable (globals.css): dark values on :root, the original light
      // values inside .theme-light (WhatsApp phone mock-up, QR codes). The slate scale is inverted in the dark theme,
      // so the existing text-slate-600 / bg-slate-50 / ring-slate-200 classes read correctly on black.
      colors: {
        brand: { DEFAULT: '#E40000', hover: '#FF1F1F', soft: v('brand-soft'), ring: v('brand-ring') },
        ink: { DEFAULT: v('ink'), soft: v('ink-soft') },
        surface: v('surface'),
        card: v('card'),
        slate: Object.fromEntries([50, 100, 200, 300, 400, 500, 600, 700, 800, 900].map((n) => [n, v(`slate-${n}`)])),
        success: { DEFAULT: v('success'), soft: v('success-soft'), strong: v('success-strong') },
        warning: { DEFAULT: '#F59E0B', soft: v('warning-soft'), strong: v('warning-strong') },
        danger: { DEFAULT: '#DC2626', soft: v('danger-soft'), strong: v('danger-strong') },
        info: { DEFAULT: v('info'), soft: v('info-soft'), strong: v('info-strong') },
      },
      fontFamily: {
        sans: ['var(--font-inter)', 'var(--font-deva)', 'var(--indic-stack)', 'system-ui', 'sans-serif'],
      },
      borderRadius: { '2xl': '1rem', '3xl': '1.5rem' },
      boxShadow: {
        card: 'var(--shadow-card)',
        pop: 'var(--shadow-pop)',
        glow: '0 0 0 1px rgba(228,0,0,.55), 0 10px 30px -6px rgba(228,0,0,.35)',
      },
      keyframes: {
        shimmer: { '100%': { transform: 'translateX(100%)' } },
        'slide-up': { from: { transform: 'translateY(100%)' }, to: { transform: 'translateY(0)' } },
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'toast-in': { from: { opacity: '0', transform: 'translateY(8px) scale(.98)' }, to: { opacity: '1', transform: 'none' } },
        'msg-in': { from: { opacity: '0', transform: 'translateY(10px) scale(.97)' }, to: { opacity: '1', transform: 'none' } },
        'rise-in': { from: { opacity: '0', transform: 'translateY(24px)' }, to: { opacity: '1', transform: 'none' } },
        'pulse-red': { '0%, 100%': { boxShadow: '0 0 0 0 rgba(228,0,0,.55)' }, '50%': { boxShadow: '0 0 0 10px rgba(228,0,0,0)' } },
        'dot-bounce': { '0%, 80%, 100%': { transform: 'translateY(0)', opacity: '.45' }, '40%': { transform: 'translateY(-5px)', opacity: '1' } },
      },
      animation: {
        shimmer: 'shimmer 1.6s infinite',
        'slide-up': 'slide-up .25s ease-out',
        'fade-in': 'fade-in .2s ease-out',
        'toast-in': 'toast-in .2s ease-out',
        'msg-in': 'msg-in .32s cubic-bezier(.2,.8,.2,1) both',
        'rise-in': 'rise-in .6s cubic-bezier(.2,.8,.2,1) both',
        'pulse-red': 'pulse-red 2.2s ease-out infinite',
        'dot-bounce': 'dot-bounce 1.2s ease-in-out infinite',
      },
    },
  },
  plugins: [],
};
export default config;
