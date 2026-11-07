"""Verification matrix: per-document checks, registry checks and cross-document
consistency. Produces anomalies (see decision.CATALOGUE), a checks matrix for
the UI and the verified facts an order needs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from app.core.clock import business_today
from app.kyc import registry, validators
from app.kyc.classify import DOC_LABELS
from app.kyc.decision import Anomaly, make
from app.kyc.parsers import missing_required, proprietor_of, split_address
from app.kyc.pipeline import DocResult
from app.schemas.kyc import DOC_TYPES

BILL_MAX_AGE_DAYS = 90
FIELD_LABELS = {
    "gstin": "GSTIN", "legal_name": "legal name", "trade_name": "trade name", "constitution": "constitution",
    "address": "address", "date_of_liability": "date of liability", "type_of_registration": "type of registration",
    "udyam_number": "Udyam number", "enterprise_name": "enterprise name", "major_activity": "major activity",
    "city": "city", "state": "state", "date_of_registration": "date of registration", "name": "name",
    "designation": "designation", "for_business": "business name", "id_number": "ID number",
    "valid_till": "valid-till date", "consumer_number": "consumer number", "billed_to": "billed-to name",
    "supply_address": "supply address", "bill_date": "bill date", "units_consumed": "units consumed",
    "amount_due_inr": "amount due",
}
AUTHORISED_ROLES = {
    "Proprietorship": {"Owner", "Proprietor"},
    "Limited Liability Partnership": {"Partner", "Designated Partner"},
    "Private Limited Company": {"Director", "Managing Director"},
    "Public Limited Company": {"Director", "Managing Director"},
    "Partnership": {"Partner"},
}
NOT_AUTHORISED_ROLES = {"Office admin", "Accountant"}


def fmt_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def norm(s: str | None) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def same_text(a: str | None, b: str | None, tol: float = 97.0) -> bool:
    """Equal after normalisation; tiny OCR-level differences tolerated on long strings."""
    na, nb = norm(a), norm(b)
    if na == nb:
        return True
    if min(len(na), len(nb)) >= 12 and Levenshtein.distance(na, nb) <= 1:
        return True  # one OCR slip on a name ("Dentall" for "Dental", K02 on Tesseract 5.4); tampering changes words
    if min(len(na), len(nb)) >= 25:
        return fuzz.ratio(na, nb) >= tol
    return False


def business_name_match(a: str | None, b: str | None) -> bool:
    if same_text(a, b):
        return True
    na, nb = norm(a), norm(b)
    # "Trinity Bake House Pvt Ltd" vs "Trinity Bake House Private Limited"
    repl = {"private limited": "pvt ltd", "limited liability partnership": "llp", "limited": "ltd"}
    for k, val in repl.items():
        na, nb = na.replace(k, val), nb.replace(k, val)
    return na == nb


@dataclass
class Check:
    id: str
    label: str
    status: str  # pass | fail | warn | info | skipped
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "label": self.label, "status": self.status, "detail": self.detail}


@dataclass
class CrossCheckResult:
    anomalies: list[Anomaly] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)  # resolved per-doc fields (unmasked)
    registry: dict[str, Any] = field(default_factory=dict)  # unmasked registry facts
    facts: dict[str, Any] = field(default_factory=dict)  # verified facts for KycSummary (unmasked)


def run_crosscheck(docs: dict[str, DocResult | None], *, today: date | None = None) -> CrossCheckResult:
    today = today or business_today()
    out = CrossCheckResult()
    A = out.anomalies.append

    def chk(cid: str, label: str, ok: bool | None, detail: str = "", warn: bool = False) -> None:
        status = "skipped" if ok is None else ("pass" if ok else ("warn" if warn else "fail"))
        out.checks.append(Check(cid, label, status, detail))

    # ---------------- per-document: presence, quality, type ----------------
    usable: dict[str, DocResult] = {}
    missing_codes = {
        "gst_certificate": ("GST_DOC_MISSING", "Upload your GST registration certificate (Form REG-06)."),
        "udyam_certificate": ("UDYAM_DOC_MISSING", "Upload your Udyam registration certificate, or confirm the "
                              "Udyam number we found in the registry."),
        "signatory_id": ("SIGNATORY_DOC_MISSING", "Upload the authorised signatory's ID card."),
        "address_proof": ("ADDRESS_PROOF_MISSING", "Upload an electricity bill for the installation address "
                          "dated within the last 90 days."),
    }
    for dt in DOC_TYPES:
        r = docs.get(dt)
        label = DOC_LABELS[dt]
        if r is None:
            if dt != "udyam_certificate":
                code, rem = missing_codes[dt]
                A(make(code, f"The {label} has not been uploaded.", rem, doc_type=dt))
            chk(f"{dt}.present", f"{label.capitalize()} uploaded", False, "missing")
            continue
        chk(f"{dt}.present", f"{label.capitalize()} uploaded", True)
        if not r.readable:
            if r.error == "blurry":
                A(make("DOC_UNREADABLE_BLUR",
                       f"The {label} is too blurry to read (sharpness score {r.quality.get('blur_variance')}, "
                       f"minimum 100).",
                       f"Re-upload a sharp, well-lit photo or scan of the {label}: hold the phone steady, avoid "
                       "glare, and make sure all text is in focus.", doc_type=dt))
            else:
                A(make("DOC_UNREADABLE", f"The {label} file could not be opened ({r.error}).",
                       f"Upload the {label} as a PNG, JPEG, WEBP or PDF file.", doc_type=dt))
            chk(f"{dt}.quality", f"{label.capitalize()} readable", False, r.error or "")
            continue
        chk(f"{dt}.quality", f"{label.capitalize()} readable", True,
            f"sharpness {r.quality.get('blur_variance')}")
        if r.quality.get("deskewed"):
            A(make("DOC_ROTATED",
                   f"The {label} was tilted by about {abs(r.quality.get('skew_angle_deg', 0)):.0f} degrees; "
                   "we straightened it automatically.",
                   "No action needed.", doc_type=dt))
        if r.quality.get("low_resolution"):
            A(make("DOC_LOW_RESOLUTION", f"The {label} image is small ({r.quality.get('width')}x"
                   f"{r.quality.get('height')} px).", "No action needed unless fields are misread.", doc_type=dt))
        if r.detected_type is None:
            A(make("DOC_TYPE_UNRECOGNISED", f"We could not recognise the document uploaded as {label}.",
                   f"Upload the {label} (the full page, not cropped).", doc_type=dt))
            chk(f"{dt}.type", f"{label.capitalize()} type", False, "unrecognised")
            continue
        if r.detected_type != dt:
            A(make("WRONG_DOC_TYPE",
                   f"The file uploaded as {label} looks like a {DOC_LABELS[r.detected_type]}.",
                   f"Upload the {label} in this slot.", doc_type=dt,
                   suggestion={"detected_type": r.detected_type}))
            chk(f"{dt}.type", f"{label.capitalize()} type", False, f"detected {r.detected_type}")
            continue
        chk(f"{dt}.type", f"{label.capitalize()} type", True)
        usable[dt] = r
        fields = dict(r.fields)
        out.fields[dt] = fields
        miss = [f for f in missing_required(_as_extraction(dt, fields))]
        if miss:
            names = ", ".join(FIELD_LABELS.get(f, f) for f in miss)
            A(make("FIELD_UNREADABLE", f"We could not read the {names} on the {label}.",
                   f"Re-upload a clearer, uncropped photo of the {label}.", doc_type=dt, field=",".join(miss)))

    gst = out.fields.get("gst_certificate")
    udy = out.fields.get("udyam_certificate")
    sig = out.fields.get("signatory_id")
    bill = out.fields.get("address_proof")

    # ---------------- GSTIN + GST registry ----------------
    gst_rec: dict | None = None
    gst_addr = split_address(gst.get("address")) if gst else split_address(None)
    if gst is not None:
        names = [gst.get("legal_name") or "", gst.get("trade_name") or ""]
        res = registry.resolve_gstin(gst.get("gstin"), names)
        out.registry["gstin_resolution"] = res.status
        if res.status == "missing":
            A(make("GSTIN_MISSING", "No GSTIN could be read on the GST certificate.",
                   "Re-upload the full GST certificate so the 15-character GSTIN is clearly visible.",
                   doc_type="gst_certificate", field="gstin"))
            chk("gstin.format", "GSTIN format & checksum", False, "missing")
        else:
            gst["gstin"] = res.value
            chk("gstin.format", "GSTIN format & checksum", res.format_valid and res.checksum_valid,
                "valid" if res.checksum_valid else "check digit mismatch")
            if res.status == "invalid_format":
                A(make("GSTIN_INVALID_FORMAT",
                       "The GSTIN on the certificate does not have the 15-character GSTIN structure.",
                       "Re-upload a clearer photo of the GST certificate.", doc_type="gst_certificate",
                       field="gstin"))
            if res.status == "ocr_corrected":
                A(make("GSTIN_OCR_CORRECTED",
                       "Look-alike characters in the GSTIN (such as 0/O or J/I) were resolved using the "
                       "GSTIN check digit and the GST registry.", "No action needed.",
                       doc_type="gst_certificate", field="gstin"))
            if res.status in ("typo_suspected", "not_found") and not res.checksum_valid:
                A(make("GSTIN_CHECKSUM_FAIL",
                       "The GSTIN printed on the certificate fails the official GSTIN check-digit test, so "
                       "it cannot be a valid GSTIN as printed.",
                       "Check the GSTIN on your certificate against the GST portal and confirm the correct "
                       "number.", doc_type="gst_certificate", field="gstin",
                       severity="CORRECTION" if res.suggestion else "MANUAL_REVIEW"))
            if res.status == "typo_suspected" and res.suggestion:
                srec = res.suggestion_record or {}
                same_owner = same_text(srec.get("legal_name"), gst.get("legal_name"))
                pos = next((i for i, (a, b) in enumerate(zip(res.value, res.suggestion)) if a != b), None)
                A(make("GSTIN_TYPO_SUSPECTED",
                       f"The GSTIN looks mistyped by one character (position {pos + 1 if pos is not None else '?'}"
                       f"). The corrected GSTIN is {'Active and registered to the same business' if same_owner else 'registered'}"
                       f" in the GST registry.",
                       "Confirm the corrected GSTIN shown (or upload a corrected GST certificate); a KYC officer "
                       "will verify it.", doc_type="gst_certificate", field="gstin",
                       suggestion={"gstin": res.suggestion, "status": srec.get("status"),
                                   "legal_name": srec.get("legal_name"), "same_business": same_owner}))
                gst_rec = srec if same_owner else None
            elif res.status == "not_found":
                A(make("GSTIN_NOT_FOUND", "This GSTIN is not in the GST registry.",
                       "Check the GSTIN on the GST portal; if it is correct a KYC officer will verify it "
                       "manually.", doc_type="gst_certificate", field="gstin"))
            if res.record:
                gst_rec = res.record
            chk("gstin.registry", "GSTIN found in GST registry", bool(res.record),
                res.record.get("status", "") if res.record else res.status)
        if gst_rec is not None and res.record is gst_rec:
            status = (gst_rec.get("status") or "").strip()
            chk("gstin.active", "GST registration active", status == "Active", status)
            if status == "Cancelled":
                A(make("GSTIN_CANCELLED", "The GST registry shows this GST registration as Cancelled.",
                       "A cancelled GSTIN cannot be used for a business connection. If you have re-registered, "
                       "upload the new GST certificate.", doc_type="gst_certificate", field="gstin"))
            elif status == "Suspended":
                A(make("GSTIN_SUSPENDED", "The GST registry shows this GST registration as Suspended.",
                       "Resolve the suspension with the GST department, then upload the certificate again.",
                       doc_type="gst_certificate", field="gstin"))
        # state code vs address
        code_state = validators.gstin_state(gst.get("gstin") or "")
        if code_state and gst_addr.get("state"):
            ok = norm(code_state) == norm(gst_addr["state"])
            chk("gstin.state", "GSTIN state code matches address", ok, f"{code_state} / {gst_addr['state']}")
            if not ok:
                A(make("GSTIN_STATE_MISMATCH",
                       f"The GSTIN state code means {code_state}, but the address is in {gst_addr['state']}.",
                       "Upload the GST certificate for the state where the connection will be installed.",
                       doc_type="gst_certificate", field="gstin"))
        # internal consistency of the legal name (proprietorship: "Name (Prop. Trade name)")
        prop, prop_trade = proprietor_of(gst.get("legal_name"))
        if prop_trade is not None:
            ok = business_name_match(prop_trade, gst.get("trade_name"))
            chk("gst.legal_vs_trade", "Legal name consistent with trade name", ok)
            if not ok:
                A(make("LEGAL_NAME_MISMATCH",
                       f"The legal name on the GST certificate ('{gst.get('legal_name')}') names a different "
                       f"business from its own trade name ('{gst.get('trade_name')}').",
                       "The certificate appears altered. Upload the original GST certificate downloaded from "
                       "the GST portal.", doc_type="gst_certificate", field="legal_name"))
        # certificate vs registry: GST data is authoritative, any difference is real
        if gst_rec is not None and res.record is gst_rec:
            diffs = []
            pairs = [("legal_name", "legal_name"), ("trade_name", "trade_name"), ("constitution", "constitution"),
                     ("address", "principal_place_of_business"), ("date_of_liability", "registration_date")]
            for f_doc, f_reg in pairs:
                if gst.get(f_doc) and not same_text(gst.get(f_doc), gst_rec.get(f_reg)):
                    diffs.append(f_doc)
                elif f_doc in ("legal_name", "trade_name") and gst.get(f_doc) and norm(gst[f_doc]) != norm(gst_rec.get(f_reg)):
                    gst[f_doc] = gst_rec.get(f_reg)  # one OCR slip: the registry record (found via the GSTIN) is authoritative
            chk("gst.registry_fields", "GST certificate matches GST registry", not diffs,
                ", ".join(diffs) if diffs else "legal name, trade name, constitution, address, date")
            if diffs:
                detail = "; ".join(
                    f"{FIELD_LABELS[f]}: certificate '{gst.get(f)}' vs registry "
                    f"'{gst_rec.get(dict(pairs)[f])}'" for f in diffs)
                A(make("REGISTRY_MISMATCH",
                       f"The GST certificate does not match the government GST registry for this GSTIN ({detail}).",
                       "Upload the original GST certificate downloaded from the GST portal; edited "
                       "certificates cannot be accepted.", doc_type="gst_certificate", field=",".join(diffs)))
        if gst_rec is not None:
            out.registry["gst"] = {k: gst_rec.get(k) for k in (
                "gstin", "legal_name", "trade_name", "constitution", "principal_place_of_business", "state",
                "registration_date", "status")}

    constitution = (gst_rec or {}).get("constitution") or (gst or {}).get("constitution")
    trade_name = (gst or {}).get("trade_name") or (gst_rec or {}).get("trade_name")
    legal_name = (gst or {}).get("legal_name")
    city = gst_addr.get("city")
    state = gst_addr.get("state")

    # ---------------- Udyam ----------------
    udyam_value: str | None = None
    udyam_rec: dict | None = None
    if docs.get("udyam_certificate") is None:
        sug = registry.suggest_udyam(trade_name, city, state) if trade_name else None
        a = out.anomalies
        msg = "The Udyam registration certificate has not been uploaded."
        if sug:
            msg += (f" We found {sug['enterprise_name']} ({sug['city']}) in the Udyam registry and pre-filled "
                    "its Udyam number.")
        a.append(make("UDYAM_DOC_MISSING", msg,
                      "Confirm the pre-filled Udyam number is yours, or upload your Udyam certificate."
                      if sug else "Upload your Udyam registration certificate.",
                      doc_type="udyam_certificate", field="udyam_number",
                      suggestion=_udyam_suggestion(sug)))
        if sug:
            udyam_value, udyam_rec = sug["udyam_number"], sug
            out.registry["udyam_autofilled"] = True
    elif udy is not None:
        raw = udy.get("udyam_number")
        if not raw:
            sug = registry.suggest_udyam(udy.get("enterprise_name") or trade_name, udy.get("city") or city,
                                         udy.get("state") or state)
            A(make("UDYAM_NUMBER_MISSING", "The Udyam certificate does not show a Udyam registration number.",
                   "Confirm the Udyam number we found in the registry." if sug else
                   "Upload the Udyam certificate that shows your registration number (UDYAM-XX-00-0000000).",
                   doc_type="udyam_certificate", field="udyam_number",
                   suggestion=_udyam_suggestion(sug), severity="CORRECTION" if sug else None))
            chk("udyam.format", "Udyam number format", False, "missing")
        else:
            value, rec, _ = registry.resolve_udyam(raw)
            udy["udyam_number"] = value
            udyam_value = value
            fmt_ok = validators.udyam_format_valid(value or "")
            chk("udyam.format", "Udyam number format", fmt_ok)
            if not fmt_ok:
                A(make("UDYAM_INVALID_FORMAT", "The Udyam number does not have the format UDYAM-XX-00-0000000.",
                       "Re-upload a clearer photo of the Udyam certificate.", doc_type="udyam_certificate",
                       field="udyam_number"))
            else:
                ust = validators.udyam_state(value)
                if udy.get("state") and ust and norm(ust) != norm(udy.get("state")):
                    A(make("UDYAM_STATE_MISMATCH",
                           f"The Udyam number's state code means {ust}, but the certificate says {udy.get('state')}.",
                           "Upload the correct Udyam certificate.", doc_type="udyam_certificate",
                           field="udyam_number"))
                chk("udyam.registry", "Udyam number found in Udyam registry", bool(rec))
                if rec is None:
                    sug = registry.suggest_udyam(udy.get("enterprise_name"), udy.get("city"), udy.get("state"))
                    A(make("UDYAM_NOT_FOUND", "This Udyam number is not in the Udyam registry.",
                           "Check the number on the Udyam portal; a KYC officer will verify it.",
                           doc_type="udyam_certificate", field="udyam_number",
                           suggestion=_udyam_suggestion(sug)))
                else:
                    udyam_rec = rec
                    diffs = [f for f in ("enterprise_name", "city", "state")
                             if udy.get(f) and not same_text(udy.get(f), rec.get(f))]
                    chk("udyam.registry_fields", "Udyam certificate matches Udyam registry", not diffs,
                        ", ".join(diffs))
                    if diffs:
                        A(make("UDYAM_REGISTRY_MISMATCH",
                               "The Udyam certificate differs from the Udyam registry ("
                               + "; ".join(f"{FIELD_LABELS[f]}: '{udy.get(f)}' vs '{rec.get(f)}'" for f in diffs)
                               + ").", "A KYC officer will compare the certificate with the Udyam portal.",
                               doc_type="udyam_certificate", field=",".join(diffs)))
                    if udy.get("date_of_registration") and udy["date_of_registration"] != rec.get(
                            "date_of_registration"):
                        A(make("UDYAM_DATE_DIFFERS",
                               "The Udyam registration date differs from the registry copy (the registry "
                               "often shows the re-registration date).", "No action needed.",
                               doc_type="udyam_certificate", field="date_of_registration"))
                    if udy.get("major_activity") and norm(udy["major_activity"]) != norm(rec.get("major_activity")):
                        A(make("UDYAM_ACTIVITY_DIFFERS",
                               f"Major activity '{udy['major_activity']}' differs from the registry "
                               f"('{rec.get('major_activity')}'); this does not affect telecom KYC.",
                               "No action needed.", doc_type="udyam_certificate", field="major_activity"))
        if udyam_rec:
            out.registry["udyam"] = {k: udyam_rec.get(k) for k in (
                "udyam_number", "enterprise_name", "enterprise_type", "major_activity", "state", "city",
                "date_of_registration")}
    if docs.get("udyam_certificate") is None and udyam_rec:
        out.registry["udyam"] = {k: udyam_rec.get(k) for k in (
            "udyam_number", "enterprise_name", "enterprise_type", "major_activity", "state", "city",
            "date_of_registration")}

    # ---------------- cross-document business identity ----------------
    if trade_name:
        names = {
            "udyam_certificate": (udy or {}).get("enterprise_name"),
            "signatory_id": (sig or {}).get("for_business"),
            "address_proof": (bill or {}).get("billed_to"),
        }
        for dt, nm in names.items():
            if not nm:
                continue
            ok = business_name_match(nm, trade_name) or business_name_match(nm, legal_name)
            chk(f"name.{dt}", f"Business name on {DOC_LABELS[dt]} matches GST", ok, nm)
            if not ok:
                A(make("BUSINESS_NAME_MISMATCH",
                       f"The business name on the {DOC_LABELS[dt]} ('{nm}') differs from the GST trade name "
                       f"('{trade_name}').",
                       f"Upload a {DOC_LABELS[dt]} issued in the name '{trade_name}'.", doc_type=dt))
    if udy and (city or state):
        ok = (not udy.get("city") or norm(udy.get("city")) == norm(city)) and (
            not udy.get("state") or norm(udy.get("state")) == norm(state))
        chk("location.udyam", "Udyam city/state matches GST address", ok)
        if not ok:
            A(make("LOCATION_MISMATCH",
                   f"The Udyam certificate is for {udy.get('city')}, {udy.get('state')} but the GST address is in "
                   f"{city}, {state}.", "A KYC officer will confirm the business location.",
                   doc_type="udyam_certificate"))

    # ---------------- address proof ----------------
    bill_addr = split_address((bill or {}).get("supply_address"))
    if bill is not None:
        if gst and gst.get("address") and bill.get("supply_address"):
            ok = same_text(bill["supply_address"], gst["address"])
            chk("address.bill_vs_gst", "Bill supply address matches GST address", ok)
            if not ok:
                if bill_addr.get("pin") and gst_addr.get("pin") and bill_addr["pin"] != gst_addr["pin"]:
                    A(make("PIN_MISMATCH",
                           f"The bill PIN code {bill_addr['pin']} differs from the GST address PIN "
                           f"{gst_addr['pin']}.", "Upload an electricity bill for the GST-registered address, "
                           "or a KYC officer will verify the additional place of business.",
                           doc_type="address_proof", field="supply_address"))
                A(make("ADDRESS_MISMATCH", "The electricity bill address differs from the GST registered address.",
                       "Upload an electricity bill for the GST-registered address, or a KYC officer will verify "
                       "the additional place of business.", doc_type="address_proof", field="supply_address"))
        bd = validators.parse_iso(bill.get("bill_date"))
        if bd is None:
            chk("address.recency", "Bill dated within 90 days", None)
        elif bd > today:
            chk("address.recency", "Bill dated within 90 days", False, "future date")
            A(make("ADDRESS_PROOF_DATE_INVALID", f"The bill date {fmt_date(bd)} is in the future.",
                   "Upload your latest electricity bill.", doc_type="address_proof", field="bill_date"))
        else:
            age = (today - bd).days
            ok = age <= BILL_MAX_AGE_DAYS
            chk("address.recency", "Bill dated within 90 days", ok, f"{age} days old")
            if not ok:
                cutoff = today - timedelta(days=BILL_MAX_AGE_DAYS)
                A(make("ADDRESS_PROOF_EXPIRED",
                       f"The electricity bill is dated {fmt_date(bd)}, which is {age} days old; address proof must "
                       f"be at most {BILL_MAX_AGE_DAYS} days old.",
                       f"Upload an electricity bill dated on or after {fmt_date(cutoff)}.",
                       doc_type="address_proof", field="bill_date",
                       suggestion={"min_bill_date": cutoff.isoformat()}))

    # ---------------- signatory ----------------
    if sig is not None:
        vt = validators.parse_iso(sig.get("valid_till"))
        if vt is not None:
            chk("signatory.validity", "Signatory ID valid", vt >= today, sig.get("valid_till") or "")
            if vt < today:
                A(make("SIGNATORY_ID_EXPIRED", f"The signatory ID expired on {fmt_date(vt)}.",
                       "Upload a valid (unexpired) authorised signatory ID.", doc_type="signatory_id",
                       field="valid_till"))
        if sig.get("id_number") and not validators.syn_id_valid(sig["id_number"]):
            A(make("SIGNATORY_ID_INVALID", "The signatory ID number could not be validated.",
                   "Re-upload a clearer photo of the signatory ID.", doc_type="signatory_id", field="id_number"))
        desig = sig.get("designation")
        if desig and constitution:
            allowed = AUTHORISED_ROLES.get(constitution, set())
            prop_name, _ = proprietor_of(legal_name)
            is_prop = bool(prop_name) and same_text(prop_name, sig.get("name"))
            ok = True
            if desig in NOT_AUTHORISED_ROLES:
                ok = False
                A(make("SIGNATORY_NOT_AUTHORISED",
                       f"The signatory ID is for '{sig.get('name')}', designated '{desig}', who is not authorised "
                       f"to sign contracts for a {constitution.lower()}.",
                       _authorisation_remedy(constitution), doc_type="signatory_id", field="designation"))
            elif constitution == "Proprietorship" and desig == "Manager" and is_prop:
                ok = True  # the proprietor manages the business personally
            elif desig not in allowed:
                ok = False
                A(make("SIGNATORY_ROLE_MISMATCH",
                       f"'{desig}' is not a signing role for a {constitution} (expected "
                       f"{' or '.join(sorted(allowed)) or 'an authorised signatory'}).",
                       _authorisation_remedy(constitution), doc_type="signatory_id", field="designation"))
            elif constitution == "Proprietorship" and prop_name and not is_prop:
                ok = False
                A(make("SIGNATORY_NAME_MISMATCH",
                       f"The signatory '{sig.get('name')}' is not the proprietor named on the GST certificate.",
                       _authorisation_remedy(constitution), doc_type="signatory_id", field="name"))
            chk("signatory.role", "Signatory authorised for the constitution", ok, f"{desig} / {constitution}")

    # ---------------- verified facts (for KycSummary / orders) ----------------
    out.facts = {
        "business_name": trade_name or (udy or {}).get("enterprise_name"),
        "legal_name": (gst_rec or {}).get("legal_name") or legal_name,
        "constitution": constitution,
        "signatory_name": (sig or {}).get("name"),
        "signatory_designation": (sig or {}).get("designation"),
        "gstin": (gst or {}).get("gstin"),
        "udyam_number": udyam_value,
        "installation_address": (bill or {}).get("supply_address") or (gst or {}).get("address"),
        "pin_code": bill_addr.get("pin") or gst_addr.get("pin"),
        "city": bill_addr.get("city") or city,
        "state": bill_addr.get("state") or state,
    }
    return out


def _udyam_suggestion(sug: dict | None) -> dict | None:
    if not sug:
        return None
    return {"udyam_number": sug["udyam_number"], "enterprise_name": sug["enterprise_name"], "city": sug["city"],
            "state": sug["state"], "match_score": sug.get("score")}


def _authorisation_remedy(constitution: str | None) -> str:
    if constitution == "Proprietorship":
        return ("Upload the proprietor's own ID, or an authorisation letter signed by the proprietor naming this "
                "person as signatory.")
    if constitution == "Limited Liability Partnership":
        return ("Upload a designated partner's ID, or a letter of authority signed by the designated partners "
                "naming this person as signatory.")
    if constitution and "Limited" in constitution:
        return "Upload a director's ID, or a board resolution authorising this person to sign."
    return "Upload an authorisation letter for this signatory."


def _as_extraction(doc_type: str, fields: dict):
    from app.kyc.parsers import Extraction

    return Extraction(doc_type=doc_type, fields=fields)
