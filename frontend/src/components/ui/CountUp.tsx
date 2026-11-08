'use client';
import { useEffect, useRef, useState } from 'react';

const reduced = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/**
 * Animates a number to `value`: from 0 the first time it scrolls into view, then from the previous value whenever it
 * changes (a quote total repricing). `format` turns the number into text, e.g. formatINR.
 */
export function CountUp({ value, from = 0, format = (n) => Math.round(n).toLocaleString('en-IN'), duration = 900, className }: {
  value: number; from?: number; format?: (n: number) => string; duration?: number; className?: string;
}) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const shownRef = useRef(from);
  const [shown, setShown] = useState(from);
  const [started, setStarted] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') { setStarted(true); return; }
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { setStarted(true); io.disconnect(); } }, { threshold: 0.2 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!started) return;
    const from = shownRef.current;
    if (reduced() || from === value) { shownRef.current = value; setShown(value); return; }
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const n = from + (value - from) * eased;
      shownRef.current = n;
      setShown(n);
      if (p < 1) raf = requestAnimationFrame(step);
      else { shownRef.current = value; setShown(value); }
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, started, duration]);

  return <span ref={ref} className={className} aria-label={format(value)}><span aria-hidden>{format(started ? shown : value)}</span></span>;
}
