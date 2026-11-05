import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: { DEFAULT: '#E40000', hover: '#C00000', soft: '#FFF1F1', ring: '#F8B4B4' },
        ink: { DEFAULT: '#14141F', soft: '#3B3B4A' },
        surface: '#F6F7F9',
        success: { DEFAULT: '#0F9D58', soft: '#E7F6EE' },
        warning: { DEFAULT: '#F59E0B', soft: '#FEF3DC' },
        danger: { DEFAULT: '#DC2626', soft: '#FDECEC' },
        info: { DEFAULT: '#2563EB', soft: '#E8EFFD' },
      },
      fontFamily: {
        sans: ['var(--font-inter)', 'var(--font-deva)', 'var(--indic-stack)', 'system-ui', 'sans-serif'],
      },
      borderRadius: { '2xl': '1rem', '3xl': '1.5rem' },
      boxShadow: {
        card: '0 1px 2px rgba(20,20,31,.04), 0 4px 16px rgba(20,20,31,.06)',
        pop: '0 8px 32px rgba(20,20,31,.16)',
      },
      keyframes: {
        shimmer: { '100%': { transform: 'translateX(100%)' } },
        'slide-up': { from: { transform: 'translateY(100%)' }, to: { transform: 'translateY(0)' } },
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'toast-in': { from: { opacity: '0', transform: 'translateY(8px) scale(.98)' }, to: { opacity: '1', transform: 'none' } },
      },
      animation: {
        shimmer: 'shimmer 1.6s infinite',
        'slide-up': 'slide-up .25s ease-out',
        'fade-in': 'fade-in .2s ease-out',
        'toast-in': 'toast-in .2s ease-out',
      },
    },
  },
  plugins: [],
};
export default config;
