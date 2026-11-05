export type Lang = 'en' | 'hi' | 'mr' | 'gu' | 'ta' | 'te' | 'kn' | 'bn' | 'pa' | 'ml';

export const LANGS: { code: Lang; native: string; english: string; speech: string }[] = [
  { code: 'en', native: 'English', english: 'English', speech: 'en-IN' },
  { code: 'hi', native: 'हिन्दी', english: 'Hindi', speech: 'hi-IN' },
  { code: 'mr', native: 'मराठी', english: 'Marathi', speech: 'mr-IN' },
  { code: 'gu', native: 'ગુજરાતી', english: 'Gujarati', speech: 'gu-IN' },
  { code: 'ta', native: 'தமிழ்', english: 'Tamil', speech: 'ta-IN' },
  { code: 'te', native: 'తెలుగు', english: 'Telugu', speech: 'te-IN' },
  { code: 'kn', native: 'ಕನ್ನಡ', english: 'Kannada', speech: 'kn-IN' },
  { code: 'bn', native: 'বাংলা', english: 'Bengali', speech: 'bn-IN' },
  { code: 'pa', native: 'ਪੰਜਾਬੀ', english: 'Punjabi', speech: 'pa-IN' },
  { code: 'ml', native: 'മലയാളം', english: 'Malayalam', speech: 'ml-IN' },
];

export const LANG_CODES = LANGS.map((l) => l.code);
export const isLang = (v: unknown): v is Lang => typeof v === 'string' && (LANG_CODES as string[]).includes(v);

/** A namespace: English is mandatory and defines the key set; other languages may be partial (fall back to en). */
export type NsDict<T extends Record<string, string>> = { en: T } & Partial<Record<Exclude<Lang, 'en'>, Partial<T>>>;
export function defineNs<T extends Record<string, string>>(d: NsDict<T>): NsDict<T> {
  return d;
}
