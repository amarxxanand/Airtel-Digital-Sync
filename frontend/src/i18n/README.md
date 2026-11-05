# i18n

Tiny typed dictionary system, no library. 10 languages: en hi mr gu ta te kn bn pa ml.

- `useI18n()` returns `{ lang, setLang, t, tx }`.
  - `t('landing.hero.title', { n: 3 })` is **typed**: keys are derived from the English dictionary of each namespace. `{name}` placeholders are interpolated.
  - `tx(key)` is the untyped variant for dynamic keys, e.g. ``tx(`quote.cat.${category}`)``.
- Key format is `<namespace>.<key>`; keys inside a namespace may contain dots (`common.btn.continue`, `landing.how.1.t`).
- Missing key in a language falls back to English, then to the key string itself.
- `LanguageProvider` (mounted in `components/Providers.tsx`) resolves language on first load: `?lang=xx` > `localStorage['udyam.lang']` > `en`. It sets `<html lang>`. Switching persists to localStorage.
- Backend `language` fields use the same codes.

## Adding a namespace (advisor, quote, kyc, track, partner, whatsapp ...)

1. Create `src/i18n/dict-<name>.ts`:

```ts
import { defineNs } from './types';
export const quote = defineNs({
  en: { 'title': 'Your quote', 'total': 'Total per month' },
  hi: { 'title': 'आपका कोटेशन', 'total': 'कुल मासिक' },
  // mr gu ta te kn bn pa ml: provide ALL ten, natural not machine-literal.
});
```

   English is mandatory and defines the key set. Other languages are `Partial` (so a typo'd key is a type error), but ship all ten.
2. Register it with ONE line in `src/i18n/registry.ts`: import it and add `quote,` to `namespaces`.
3. Use `t('quote.title')`.

Conventions: keep strings short; use `{param}` not concatenation; numbers/currency via `formatINR` from `@/lib/utils`, never inside strings; language names are NOT translated (native names live in `LANGS`); keep brand names ("Accel Business", "Udyam Digital") untranslated or transliterated consistently.
