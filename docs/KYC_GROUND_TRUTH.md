# Smart KYC: ground truth for the K01–K12 specimen suite

**This is the team's own adjudication, not the judges' answer key** (the judges hold that in
`YTL_TrackA_Judges_Only.zip`, which students never see). Decisions for borderline cases (e.g. K05:
missing Udyam certificate -> MANUAL_REVIEW vs NEEDS_REUPLOAD) are our judgement calls.

Adjudicated from field-level visual transcription of all 47 images (with zoomed
glyph checks of every identifier), Tesseract experiments, GSTIN checksums and
lookups in `mock_gstin_registry.csv` / `mock_udyam_registry.csv`.
Machine-readable: `data/ground_truth/kyc_team_adjudication.json`; test oracle:
`backend/tests/fixtures/kyc_expected.json`. Reference date: **2026-07-15**.

| ID | Business | Planted problem | Decision | Engine must |
|---|---|---|---|---|
| K01 | Vindhya Tours & Travels | GSTIN `37IHKXV5167L1ZS` **Cancelled** in registry; Udyam number blank; signatory "Office admin" | REJECTED | GSTIN_CANCELLED, UDYAM_NUMBER_MISSING, SIGNATORY_NOT_AUTHORISED |
| K02 | Harmony Dental Care | GST certificate **rotated ~6°** (enlarged 1446×1894 canvas). After deskew all fields valid; GSTIN `19EOGXH4115Y1ZL` (letter O) Active | APPROVED | deskew, DOC_ROTATED (INFO) |
| K03 | Ganesh Woodcraft | **None.** OCR trap: dotted zero in `27XUIXG0767D1ZP` read as "O" | APPROVED | positional coercion; never GSTIN_NOT_FOUND |
| K04 | Saffron Dental Care LLP | GST certificate **heavily blurred** (Laplacian var ≈ 1 vs ≈ 900–1900 clean) | NEEDS_REUPLOAD | DOC_UNREADABLE_BLUR |
| K05 | Balaji Realty LLP | **Udyam certificate missing**; registry name+city search finds `UDYAM-KL-00-5521886` (Kochi); signatory "Owner" of an LLP | MANUAL_REVIEW | UDYAM_DOC_MISSING (+ auto-fill suggestion) |
| K06 | Saffron Unisex Salon | GSTIN `08YKZXS8189L1ZO` **fails checksum**, not in registry; single-digit fix → `08YKZXS5189L1ZO` (Active, same proprietor) | MANUAL_REVIEW | GSTIN_CHECKSUM_FAIL, GSTIN_TYPO_SUSPECTED (suggest correction) |
| K07 | Neelgiri Physio Clinic | GST legal name "Neha Banerjee (Prop. **Shri** Physio Clinic)" contradicts trade name and the registry ("…Prop. Neelgiri Physio Clinic") | REJECTED | LEGAL_NAME_MISMATCH, REGISTRY_MISMATCH |
| K08 | Green Leaf Legal Associates | Signatory "Office admin" (proprietorship) | MANUAL_REVIEW | SIGNATORY_NOT_AUTHORISED |
| K09 | Kaveri Insurance Advisors | Signatory "Office admin" (proprietorship) | MANUAL_REVIEW | SIGNATORY_NOT_AUTHORISED |
| K10 | Kaveri Stays LLP | GSTIN `27QHJXK0658U1ZL` Active (OCR trap: J→I, dotted 0→O); signatory "Owner" of an LLP | MANUAL_REVIEW | SIGNATORY_ROLE_MISMATCH; never GSTIN_NOT_FOUND |
| K11 | Trinity Bake House Pvt Ltd | Electricity bill dated **2025-10-31** = 257 days old (limit 90) | NEEDS_REUPLOAD | ADDRESS_PROOF_EXPIRED (ask for bill on/after 2026-04-16) |
| K12 | Star Electronics | Golden clean case | APPROVED | no non-INFO anomalies |

Decision precedence: any REJECT → REJECTED; else NEEDS_REUPLOAD; else MANUAL_REVIEW / CORRECTION → MANUAL_REVIEW; else APPROVED.

## Registry "noise" that must NOT fail an application (K12 has it too)
- Udyam certificate `date_of_registration` never equals the Udyam registry date → INFO only.
- Udyam certificate `major_activity` often "Services" while the registry says "Trading" (K06, K10, K11, K12) → INFO only.
- GST certificate fields are *not* noisy: gstin, legal_name, trade_name, constitution, address and `date_of_liability` (= registry `registration_date`) match the registry exactly for every honest case. Any GST-field difference is a real anomaly (K07).

## OCR difficulty notes
- Layout: label column on the left (x < ~480 px of 1240), value column on the right; signatory ID card has a small grey label *above* each bold value.
- Pink diagonal watermark: use the **red channel** (watermark ≈ white there) + Otsu → K12 GST page OCRs perfectly in ~0.35 s (`--oem 1 --psm 6`).
- Addresses wrap at a fixed 45 characters, often mid-word ("Visakhapatnam, An" / "dhra Pradesh - 762071"; "Mahar" / "ashtra"; "West Be" / "ngal"; "Rajasthan" / "- 194057"). Join without a space when the continuation starts lowercase or digit-after-digit; with a space otherwise; then validate state names / PIN.
- Identifiers use DejaVu Sans Mono: digit **0 has a centre dot**, letter O does not. Tesseract confuses them both ways (K03, K07, K10, K11: 0→O; K08: O→0) and reads J as I (K10). Fix with **positional coercion** by GSTIN structure (idx 0-1 digits; 2-6 letters; 7-10 digits; 11 letter; 12 alnum; 13 'Z'; 14 checksum), then **checksum-guided single-substitution search** over confusable pairs (0/O, 1/I/L/J, 5/S, 8/B, 2/Z, 6/G), then registry lookup. Note the dataset's PAN 4th char is always `X`.
- K02: deskew before line grouping (estimate angle from text lines / page border; ~6°), otherwise values shift onto the wrong label rows.
- K04: detect blur first (variance of Laplacian on grayscale, threshold ≈ 100) and stop with NEEDS_REUPLOAD.
- Signatory designation vs constitution: Proprietorship → Owner (Manager accepted when the person is the proprietor named in the GST legal name); LLP → Partner / Designated Partner; Private Limited → Director. "Office admin" → SIGNATORY_NOT_AUTHORISED; other mismatches (e.g. "Owner" of an LLP/Pvt Ltd) → SIGNATORY_ROLE_MISMATCH (MANUAL_REVIEW).

## Where the original spec was wrong
- K02 is not "cropped / missing GSTIN": it is rotated; the GSTIN is present and valid.
- K03 and K10 GSTINs *are* in the registry (Active). "Not found" came from misreading dotted zeros (and J→I).
- K04's GST certificate is blurred (not missing).
- K06 is a checksum-failing single-digit typo (`8`→`5` at index 7), not "O instead of 0 at the start".
- K07 should be a reject because the certificate contradicts the government registry, not merely a fuzzy-name mismatch.
- P03 (Biz Fibre 1G) is Tier-1 only, a rule the spec's eligibility section omits.
