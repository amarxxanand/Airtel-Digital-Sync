# Advisor rules: eligibility, recommendation, pricing

Owner: commerce (`backend/app/catalogue`, `backend/app/quote`). This is the spec the
deterministic engine implements; the LLM advisor only fills `BusinessProfile` slots and
rephrases the engine's text. Data source: `data/product_catalogue.csv` (25 rows). Tests:
`backend/tests/test_catalogue_*.py`, `backend/tests/fixtures/advisor_scenarios.json`.

## 1. Eligibility (derived from the CSV)

| Rule | Products |
|---|---|
| City tier 1 only | P03 (all others: Tier 1 + 2) |
| `min_employees` | P03 >= 5, P05 >= 10, P06 >= 25, P10 >= 10, P12 >= 3, P21 >= 10, P24 >= 10 (others 1) |
| `min_sites` | P10 >= 3 (others 1) |
| `requires_gstin` | P03, P05, P06, P10, P12, P13, P14, P15, P21, P24 |
| `requires_one_of` (same cart) | P09, P10, P21: P01/P02/P03/P05/P06 (**AirFiber P04 is not a valid base**) · P11: P01/P02/P03 · P12, P23: P01-P06 (P04 ok) · P22: P01-P04 |
| `min_contract_months` | 1: P07 P08 P14 · 3: P15 · 6: P04 · 12: P01 P02 P03 P05 P09 P11 P12 P13 P16 P17 P18 P19 P20 P22 P23 P25 · 24: P06 P10 P21 P24 |

`check_eligibility(profile, cart)` checks each product (cart order, duplicate lines merged) in
this **precedence** and returns every issue, deduplicated on `(product_id, code)`:

1. `UNKNOWN_PRODUCT` (other checks skipped): "We couldn't find product {id} in the catalogue."
2. `CITY_TIER`: "{name} is currently available only in Tier-1 cities, and {city} is a Tier-2 city."
3. `FIBRE_NOT_FEASIBLE`: only when the profile has a `pincode` and the coverage check says no fibre there; applies to the
   fibre products P01, P02, P03, P05, P06: "{name} needs a fibre line, which isn't available at pincode {pincode} yet."
   (see section 8).
4. `REQUIRES_GSTIN`: "{name} requires an active, verified GSTIN." (gives **"Managed SD-WAN requires an active, verified GSTIN."** verbatim)
5. `MIN_EMPLOYEES`: "{name} is offered to businesses with {n} or more employees."
6. `MIN_SITES`: "{name} is designed for businesses with {n} or more locations." (gives **"Managed SD-WAN is designed for businesses with 3 or more locations."** verbatim)
7. `REQUIRES_BASE`: P09 is fixed text **"Backup Failover requires an active primary broadband or leased line connection."**; others "{name} needs {plain base list} in the same order." A base counts only if it is in the cart **and has no error of its own** (an ineligible P03 does not unlock P09). In the recommender, a fibre-only add-on (P09, P10, P11, P21) blocked this way at a no-fibre pincode is reported as `FIBRE_NOT_FEASIBLE` instead, because that is the real cause.
8. `QUANTITY` (warning): a per-site product with quantity > `num_sites`.

Unknown facts produce **warnings**, not errors (KYC verifies them): `has_gstin is None` with a
GSTIN product; `employee_count is None` with `min_employees > 1`; an unknown city with a Tier-1-only
product. `num_sites is None` means 1. `valid = no error-severity issues`.

## 2. Profile slots and defaults

Slots: `business_type, segment, city, state, city_tier, employee_count, num_sites, has_gstin,
has_udyam, monthly_budget_inr, current_internet, needs[], pain_points[], quantities{}`.
The recommender works on an *effective* profile and lists every assumption in
`Recommendation.assumptions`:

| Slot missing | Assumption |
|---|---|
| segment | `classify_business_type(business_type)`; nothing matches: `micro` |
| segment vs sites | `num_sites >= 3` turns micro/prof into `multi` (mfg stays mfg) |
| city_tier | from the city map; unknown city: **Tier 2** (flagged) |
| employee_count | micro 2 · prof 5 · multi 15 · mfg 12 (dataset minimum per segment) |
| num_sites | 1, multi 3 |
| has_gstin | micro: no · prof/multi/mfg: yes (flagged, verified at KYC) |

## 3. Business type to segment

`classify_business_type(text) -> (segment, confidence)`. Exact dataset business type: 1.0.
Keyword (longest match wins; Latin keywords use word boundaries, Indic ones substring): 0.8.
A chain word (chain, branches, outlets, stores, शाखा, ...) with a micro/prof keyword gives `multi` (0.85).
Nothing matched: `micro` at 0.3. The full lists live in `catalogue/segments.py`:

- **micro**: Bakery, Boutique, Hardware store, Kirana store, Mobile repair shop, Optician, Pharmacy,
  Salon, Stationery shop, Sweet shop + kirana, grocery, general store, provision, shop, dukaan, chemist,
  medical store, parlour, beauty, barber, tailor, garments, mithai, halwai, restaurant, cafe, dhaba,
  किराना, दुकान, दवा, मिठाई, सैलून, மளிகை, கடை, মুদি, দোকান, કરિયાણા, દુકાન, కిరాణా, ಕಿರಾಣಿ, ਕਰਿਆਨਾ, ਦੁਕਾਨ, പലചരക്ക്, കട ...
- **prof**: Architecture studio, CA firm, Coaching centre, Dental clinic, Diagnostic lab, Insurance agency,
  Law office, Physiotherapy clinic, Real estate agency, Travel agency + clinic, doctor, dentist, chartered
  accountant, coaching, tuition, lawyer, advocate, vakil, consultant, office, agency, क्लिनिक, दवाखाना,
  वकील, कोचिंग, ऑफिस, மருத்துவமனை, ক্লিনিক, ದವಾಖಾನೆ ...
- **multi**: Apparel retail chain, Bakery chain, Budget hotel group, Electronics retail chain, Gym chain,
  Pharmacy chain, Pre-school chain, Restaurant chain + chain, branches, outlets, franchise, hotel group ...
- **mfg**: Auto-parts unit, Food processing unit, Furniture workshop, Packaging unit, Plastic moulding unit,
  Printing press, Textile unit + factory, manufacturing, plant, workshop, fabrication, mill, karkhana,
  कारखाना, फैक्ट्री, தொழிற்சாலை, কারখানা, કારખાનું, ఫ్యాక్టరీ, ಕಾರ್ಖಾನೆ, ਫੈਕਟਰੀ, ഫാക്ടറി ...

## 4. City to tier/state

All 22 dataset cities (Tier 1: Ahmedabad, Bengaluru, Chennai, Delhi, Hyderabad, Kolkata, Mumbai,
Pune; Tier 2: Bhopal, Coimbatore, Indore, Jaipur, Kochi, Lucknow, Ludhiana, Mysuru, Nagpur, Nashik,
Patna, Surat, Vadodara, Visakhapatnam) plus aliases (Bangalore, Bombay, Calcutta, Madras, New Delhi,
Gurugram, Noida, Thane, Navi Mumbai, Secunderabad, Vizag, Baroda, Cochin, Mysore...) and native-script
names. Unknown city: Tier 2, flagged as an assumption.

## 5. Need tags and quantities

| Tag | Product | Tag | Product |
|---|---|---|---|
| upi_pos | P19 x pos_counters per site | calling | P12 x channels (fallback: mobile lines) |
| whatsapp | P15 | tollfree | P13 |
| sms | P14 | website | P18 |
| cctv | P23 x cameras per site | fleet | P25 x vehicles |
| email | P16 x email_users | iot | P24 x machines (fallback: none) |
| backup | P17 (data backup) | wifi_guest | P22 per site |
| security | P20 x devices | static_ip | P11 |
| firewall | P21 per site (fallback: P20) | multi_site_network | P10 per site |
| failover | P09 per site | high_speed | base upgrade (P02, or P03 in Tier 1) |
| dedicated_line | base P05 (P06 if >= 25 staff and high_speed or >= 100 staff) | mobile | mobile lines (kept under budget pressure) |

Quantity defaults (a `quantities[slot]` value wins; "per site" means x `num_sites`):
pos_counters 1/site · cameras 2/site (micro) else 4/site · vehicles 5 · machines 10 ·
devices = min(employees, 50) · email_users = min(employees, 50) (micro: 2) ·
mobile_lines: micro min(2, emp), prof min(5, max(1, emp//4)), multi min(10, max(2, sites//2)), mfg min(6, max(2, emp//20)).
Calling channels = max(2, min(10, emp//5)).

## 6. Recommendation algorithm

1. **Base connectivity** (per site, never dropped):
   - `dedicated_line`, or mfg with GSTIN and >= 10 staff: P05 (P06 as above), when eligible.
   - `high_speed`: P03 if Tier 1 + GSTIN + >= 5 staff, else P02 (P03 shown in `blocked`).
   - prof with >= 10 staff or static_ip/calling/firewall needs, multi, mfg: P02. Otherwise P01.
   - micro whose `current_internet`/pain points mention AirFiber/5G/"no fibre": P04, **unless** a
     chosen add-on (failover, static IP, firewall, SD-WAN) needs a fibre/leased base: then P01.
   - Asked-for but ineligible bases (P03, P05, P06) go to `blocked` with their eligibility message.
2. **Mobile lines**: P07 (micro) / P08 (others) x mobile_lines.
3. **Add-ons**: every need tag maps to a product (section 5). Segment defaults the owner did not ask
   for: core (dropped first under budget pressure): prof P16, multi P09 + P10 (only when eligible:
   >= 3 sites, >= 10 staff, GSTIN). Suggested as `optional` add-ons only: micro P19, P22, P15;
   prof P20, P17, P09; multi P23, P19; mfg P16, P20, P23, P24. Every line is checked with
   `check_eligibility`; ineligible needs go to `blocked`, with fallbacks (firewall: P20; calling:
   mobile lines). Missing GSTIN gives an "assisted GST/Udyam registration" nudge in the summary.
4. **Dependency safety**: the final cart is re-checked; anything with an error is removed into `blocked`.
   A base other products depend on gets `locked_reason`.
5. **Budget fitting** (`monthly_budget_inr` vs core monthly on the plan the items need, i.e. after the
   contract discount, before GST), in drop order:
   (a) swap P08 to P07, (b) cut mobile lines to 1, (c) downgrade base one step at a time
   P03, P02, P01, P04 while every dependent stays valid and explicit high_speed/dedicated needs hold,
   (0) first move un-asked segment defaults to optional, then (d) drop mobile lines (unless `mobile` was asked), (e) drop asked-for add-ons, least essential first:
   website, sms, tollfree, wifi_guest, backup, email, security, static_ip, calling, whatsapp, fleet,
   iot, firewall, cctv, failover, multi_site_network, upi_pos. Then a refill pass puts back any dropped
   item that fits again (most important first). Dropped items become `optional`
   add-ons. If the total is still over budget, `within_budget=false` and the note gives the minimum.
6. **Contract** = max `min_contract_months` of core lines. `monthly_total_inr` is at list price;
   `monthly_contract_inr` is the price on that plan (see section 7), which equals the quote's
   `monthly_after_discount_inr` for the same cart.
7. **Peer insight**: activated leads in `smb_leads.csv` with the same business type (n >= 20), else
   segment: "{pct}% of {group} like yours that joined Accel chose {product}" for the core
   non-mobile product with the highest share.

## 7. Pricing (quote)

Every price stays inside the catalogue band [`price_min`, `price_max`] (historical deals in
`smb_leads.csv` all sit inside it, on average 48% of the way up):

| Contract | Position in band | Example P01 (999-1,199) |
|---|---|---|
| list price, < 12 months | 0.50 (middle) | 1,099 |
| 12-23 months | 0.25 | 1,049 |
| 24+ months | 0.00 (floor) | 999 |

Unit price shown = list price; monthly = unit x qty; one-time = setup x qty.
discount = list subtotal - sum(term unit price x qty), so the % depends on the cart;
`term_options` lists the price of the same cart for every allowed contract length (1/3/6/12/24).
GST 18% on (subtotal - discount) and separately on one-time;
first bill = monthly total + one-time total; contract value = monthly total x months + one-time total.
All amounts are integer rupees rounded half-up. If the requested contract is shorter than required, it
is raised to the minimum and a `CONTRACT_TOO_SHORT` warning is added. Quotes are valid 15 days from
`business_today()`.

## 8. Fibre feasibility before the quote

`app/catalogue/feasibility.py`. Why: in `smb_leads.csv`, tier-2 leads that finished KYC still dropped 48.2%
of the time (tier 1: 27.3%), mostly at fulfilment ("Installation delayed beyond 21 days", "Site not feasible
for fibre"). Coverage is now checked while the owner is still choosing.

- **Pincode** (`profile.pincode`, 6 digits, first digit 1-9): read from text with a pincode keyword in any of the
  10 languages ("pincode 226101", "पिन कोड 226101", "பின் கோடு 641001"), or as a bare 6-digit reply right after
  the advisor asked for it. When the bundle has a fibre line and no pincode is known, the recommendation text
  ends by asking for it.
- **Coverage** (mock): production calls the network-planning / GIS feasibility API. Here a pincode lacks fibre with
  the probability seen in the data for its city tier (4.6% tier 1, 9.5% tier 2, 7% unknown), using a stable hash,
  so the same pincode always gives the same answer. Demo pincodes: **226101 = no fibre**, **411001 = fibre**.
- **No fibre**: P01, P02, P03, P05, P06 get `FIBRE_NOT_FEASIBLE`, so the base falls back to P04 Biz 5G AirFiber
  (2 days to install); fibre-only add-ons are listed as blocked with the reason; the quote cannot include fibre.
- **Fibre available**: the advisor confirms it with the fibre line's install days.

## 9. Savings view

When the owner mentions what they pay today (`current_monthly_spend_inr`: "we currently pay 1500",
"अभी हम 1500 रुपये देते हैं"), the recommendation carries `spend`: today's spend against the bundle on the
recommended plan **with GST** (the same number as the quote's monthly total), the difference, the cost per day and
per year, and the number of services on the one bill. A cheaper bundle shows the saving; a dearer one shows the
extra per day and what it buys. Indian-language extraction needs a "currently" word and a rupee amount, and never
takes a number from a budget phrase.
