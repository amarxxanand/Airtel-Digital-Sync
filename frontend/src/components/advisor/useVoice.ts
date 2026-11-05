'use client';
import { useCallback, useEffect, useRef, useState } from 'react';

interface SpeechRecResult { isFinal: boolean; 0: { transcript: string } }
interface SpeechRecEvent { resultIndex: number; results: ArrayLike<SpeechRecResult> }
interface SpeechRec {
  lang: string; interimResults: boolean; continuous: boolean; maxAlternatives: number;
  onresult: ((e: SpeechRecEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void; stop: () => void; abort: () => void;
}
type SpeechRecCtor = new () => SpeechRec;

function recCtor(): SpeechRecCtor | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: SpeechRecCtor; webkitSpeechRecognition?: SpeechRecCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** Web Speech API wrapper: speech-to-text (mic) and text-to-speech (speaker). Degrades gracefully. */
export function useVoice(speechLang: string) {
  const [sttSupported, setSttSupported] = useState(false);
  const [ttsSupported, setTtsSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState('');
  const recRef = useRef<SpeechRec | null>(null);

  useEffect(() => {
    setSttSupported(!!recCtor());
    setTtsSupported(typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined');
    return () => {
      recRef.current?.abort();
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
    };
  }, []);

  const stopListening = useCallback(() => { recRef.current?.stop(); }, []);

  /** Start listening; onFinal gets the final transcript, onError an error code (e.g. not-allowed). */
  const listen = useCallback((onFinal: (text: string) => void, onError?: (code: string) => void) => {
    const Ctor = recCtor();
    if (!Ctor) return;
    recRef.current?.abort();
    const rec = new Ctor();
    rec.lang = speechLang;
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    let finalText = '';
    let delivered = false;
    rec.onresult = (e) => {
      let interimText = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else interimText += r[0].transcript;
      }
      setInterim((finalText + interimText).trim());
    };
    rec.onerror = (e) => { if (e.error !== 'no-speech' && e.error !== 'aborted') onError?.(e.error); };
    rec.onend = () => {
      setListening(false);
      setInterim('');
      if (!delivered && finalText.trim()) { delivered = true; onFinal(finalText.trim()); }
    };
    recRef.current = rec;
    try { rec.start(); setListening(true); } catch { setListening(false); }
  }, [speechLang]);

  const cancelSpeech = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
  }, []);

  const speak = useCallback((text: string) => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    const clean = text.replace(/[•↳•]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 600);
    if (!clean) return;
    const u = new SpeechSynthesisUtterance(clean);
    u.lang = speechLang;
    const prefix = speechLang.split('-')[0].toLowerCase();
    const voices = window.speechSynthesis.getVoices();
    const v = voices.find((x) => x.lang.replace('_', '-').toLowerCase() === speechLang.toLowerCase())
      ?? voices.find((x) => x.lang.toLowerCase().startsWith(prefix));
    if (v) u.voice = v;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
  }, [speechLang]);

  return { sttSupported, ttsSupported, listening, interim, listen, stopListening, speak, cancelSpeech };
}
