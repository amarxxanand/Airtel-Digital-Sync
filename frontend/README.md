# Udyam Digital frontend

Next.js 14 (App Router, static export) + React 18 + TypeScript strict + Tailwind 3.4, lucide-react, framer-motion, recharts, clsx.
Fictional operator "Accel Telecom" / "Accel Business". No third-party logos.

## Scripts
| | |
|---|---|
| `npm run dev` | dev server on :3000 (API at `NEXT_PUBLIC_API_BASE=http://localhost:8000`, see `.env.development`) |
| `npm run build` | static export to `out/` (prod base is `''` = same origin, served by FastAPI/Caddy) |
| `npm run typecheck` | `tsc --noEmit` |
| `npm run start` | `npx serve out` on :3000 |

## Structure
```
src/app/                 routes (all exist): / /advisor /quote /q /kyc /track /partner /partner/triage /partner/lead /partner/referral /whatsapp /demo /privacy + not-found
src/components/ui/       design system (import from '@/components/ui')
src/components/          AppShell (customer), PartnerShell, Logo, JourneyStepper, ReferredBadge, Placeholder, ParamPlaceholder, Providers
src/components/landing/  landing page; src/components/privacy/ privacy notice
src/i18n/                typed dictionaries, see src/i18n/README.md
src/lib/                 api.ts, types.ts, journey.tsx, search-params.tsx, utils.ts (cn, formatINR, formatDate)
docs/screenshots/        visual verification output
```

## Conventions for page agents
- **Shell**: customer routes wrap content in `<AppShell>` (`width="wide"` for the quote builder/demo; `hideStepper` for non-journey pages). `/partner/*` uses `<PartnerShell partner={{name, code}}>`. Replace the `Placeholder` in each `page.tsx`.
- **Query params (static export)**: `page.tsx` stays a server component (exports `metadata`) and renders a client component wrapped in `<Suspense>`. The client component calls `useSearchParams()`. See `components/ParamPlaceholder.tsx`; or in a `'use client'` page use `<WithSearchParams>{(sp) => ...}</WithSearchParams>` from `@/lib/search-params`. Never call `useSearchParams` outside Suspense: the build fails.
- **UI**: use `@/components/ui`: Button/ButtonLink (primary/secondary/ghost/danger, `loading`), Card, Badge (+`statusVariant()`), Chip/QuickReplies, Toggle, Stepper, Modal/BottomSheet, `useToast().push()`, Skeleton, Spinner, EmptyState, ErrorBanner, Tabs, StatCard, Timeline, DataTable (cards on mobile), PhoneFrame, PriceTag, LanguagePicker. 44px+ tap targets, focus rings are global, motion respects `prefers-reduced-motion`.
- **Money**: always `formatINR(n)` (en-IN grouping, rupee sign). Charts: recharts, colours from the Tailwind palette (`brand #E40000`, ink `#14141F`, success/warning/danger/info).
- **Text**: every user-visible string goes through `t()`; add a namespace with all 10 languages (see i18n README). Test long Indic wrapping with `?lang=ta`.
- **API**: `import { api, ApiError, errorKey } from '@/lib/api'`. Grouped: `api.catalogue / quotes / advisor / kyc / orders / leads / partner / whatsapp / system`. Errors are `ApiError {status, detail, isNetwork, isTimeout, isNotFound}`; map with `t(errorKey(e))`. `upload()` does multipart. `quotes.pdfUrl(id)` is a plain URL. Types in `lib/types.ts` mirror `backend/app/schemas/*.py` (uncertain fields optional, `Loose` for unfrozen shapes).
- **Journey**: `useJourney()` gives `{journeyId, sessionId, quoteId, kycApplicationId, trackingToken, partnerCode, assisted, update(patch), reset(), hasJourney, ready}` persisted in `localStorage['udyam.journey']`. `?ref=CODE` (and `?assisted=1`) on any URL are captured automatically; `<ReferredBadge/>` shows attribution. Call `update()` at each milestone so the landing "Resume" banner works (`resumeTarget()`).
- Static export: no server code, no `next/image` optimisation, links end with a trailing slash, no dynamic route segments (use query params).

## Screenshots
```
python3 -m http.server 4173 -d out &
google-chrome --headless=new --disable-gpu --hide-scrollbars --virtual-time-budget=4000 \
  --window-size=390,844 --screenshot=docs/screenshots/x.png "http://localhost:4173/?lang=hi"
```
(`--window-size=1440,900` for desktop.) `?lang=xx` switches language on first load.
