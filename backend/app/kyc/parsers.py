"""Layout-aware field extraction from OCR lines + value normalisation.

* Certificates and the electricity bill: label in the left column, value on
  the right; long values wrap at a fixed 45 characters, often mid-word, onto
  the next visual line (whose left column may hold the rest of a two-line
  label, e.g. "Address of principal" / "place of business").
* Signatory ID card: a small grey label line *above* each bold value line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from app.kyc.ocr import Line
from app.kyc.validators import TO_DIGIT, coerce_gstin, coerce_syn_id, coerce_udyam, repair_gstin_length

# (field, label variants, wraps?)
LABELS: dict[str, list[tuple[str, tuple[str, ...], bool]]] = {
    "gst_certificate": [
        ("gstin", ("GSTIN", "GSTIN / UIN", "Registration number"), False),
        ("legal_name", ("Legal name",), True),
        ("trade_name", ("Trade name",), True),
        ("constitution", ("Constitution", "Constitution of business"), False),
        ("address", ("Address of principal", "Address of principal place of business", "Address"), True),
        ("date_of_liability", ("Date of liability",), False),
        ("type_of_registration", ("Type of registration",), False),
    ],
    "udyam_certificate": [
        ("udyam_number", ("Udyam reg. number", "Udyam registration number", "Udyam number"), False),
        ("enterprise_name", ("Enterprise name", "Name of enterprise"), True),
        ("major_activity", ("Major activity",), False),
        ("city", ("City",), False),
        ("state", ("State",), False),
        ("date_of_registration", ("Date of registration",), False),
    ],
    "signatory_id": [
        ("name", ("Name",), True),
        ("designation", ("Designation",), False),
        ("for_business", ("For business",), True),
        ("id_number", ("ID no.", "ID number"), False),
        ("valid_till", ("Valid till", "Valid upto"), False),
    ],
    "address_proof": [
        ("consumer_number", ("Consumer no.", "Consumer number"), False),
        ("billed_to", ("Billed to",), True),
        ("supply_address", ("Supply address",), True),
        ("bill_date", ("Bill date",), False),
        ("units_consumed", ("Units consumed",), False),
        ("amount_due_inr", ("Amount due (INR)", "Amount due"), False),
    ],
}
LABEL_CONTINUATIONS = ("place of business",)
FOOTER_MARKERS = ("hackathon - track", "track a test", "fictional business, person")
HEADER_MARKERS = ("specimen", "format for hackathon", "fictional utility")

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "gst_certificate": ("gstin", "legal_name", "trade_name", "constitution", "address", "date_of_liability"),
    "udyam_certificate": ("enterprise_name", "major_activity", "city", "state", "date_of_registration"),
    "signatory_id": ("name", "designation", "for_business", "id_number", "valid_till"),
    "address_proof": ("consumer_number", "billed_to", "supply_address", "bill_date"),
}

CANONICAL_STATES = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Chandigarh", "Puducherry",
    "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Andaman and Nicobar Islands",
    "Dadra and Nagar Haveli and Daman and Diu",
)
CONSTITUTIONS = ("Proprietorship", "Limited Liability Partnership", "Private Limited Company",
                 "Public Limited Company", "Partnership", "Hindu Undivided Family")
DESIGNATIONS = ("Owner", "Proprietor", "Manager", "Partner", "Designated Partner", "Director",
                "Managing Director", "Office admin", "Authorised Signatory", "Accountant")
NAME_FIELDS = ("legal_name", "trade_name", "enterprise_name", "name", "for_business", "billed_to")
ACTIVITIES = ("Services", "Trading", "Manufacturing")


@dataclass
class Extraction:
    doc_type: str
    fields: dict[str, str | None] = field(default_factory=dict)
    raw: dict[str, str] = field(default_factory=dict)
    confidence: dict[str, float] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _match_label(words: list[str], labels: list[tuple[str, tuple[str, ...], bool]]) -> tuple[str | None, int, float]:
    """Best (field, n_label_words, score) for a line prefix."""
    best: tuple[str | None, int, float] = (None, 0, 0.0)
    for fld, variants, _wraps in labels:
        for v in variants:
            n = len(v.split())
            for k in range(max(1, n - 1), min(len(words), n + 1) + 1):
                prefix = _norm(" ".join(words[:k]))
                sc = fuzz.ratio(prefix, v.lower())
                # On ties prefer the longest label ("Amount due (INR)" over "Amount due").
                if sc > best[2] or (sc == best[2] and k > best[1]):
                    best = (fld, k, sc)
    return best


def join_wrapped(parts: list[str]) -> str:
    """Join visual lines of one value per the fixed-width (45 char) wrap rule."""
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
            continue
        prev = out[-1]
        if p[0].islower() or (prev.isdigit() and p[0].isdigit()):
            out += p
        else:
            out += " " + p
    return out


def clean_text(s: str | None) -> str | None:
    if s is None:
        return None
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([,.)])", r"\1", s)
    s = re.sub(r"\(\s+", "(", s)
    s = s.replace("|", "I").strip(" :;")
    s = re.sub(r"(?<=[A-Za-z])!(?=[A-Za-z\s)]|$)", "l", s)
    return s or None


def canonical_state(s: str | None) -> str | None:
    if not s:
        return s
    s = clean_text(s) or ""
    hit = process.extractOne(s, CANONICAL_STATES, scorer=fuzz.ratio)
    if hit and hit[1] >= 80:
        return hit[0]
    return s


def _canonical_from(s: str | None, choices: tuple[str, ...], cutoff: int = 80) -> str | None:
    if not s:
        return s
    s = clean_text(s) or ""
    hit = process.extractOne(s, choices, scorer=fuzz.ratio, processor=str.lower)
    if hit and hit[1] >= cutoff:
        return hit[0]
    return s


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def normalise_date(s: str | None) -> str | None:
    if not s:
        return None
    t = s.strip()
    fixed = "".join(TO_DIGIT.get(c, c) if c.isalpha() and len(t) <= 12 else c for c in t.upper())
    m = re.search(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})", fixed)
    if m:
        y, mo, d = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    m = re.search(r"(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})", fixed)
    if m:
        d, mo, y = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", t)
    if m and m.group(2).lower() in _MONTHS:
        return f"{int(m.group(3)):04d}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return None


def normalise_digits(s: str | None) -> str | None:
    if not s:
        return None
    t = re.sub(r"(?i)^(rs\.?|inr|₹)\s*", "", s.strip())
    t = re.sub(r"\.\d{1,2}$", "", t.replace(",", ""))  # drop paise
    t = "".join(TO_DIGIT.get(c, c) for c in t.upper() if not c.isspace())
    digits = re.sub(r"\D", "", t)
    return digits or None


def normalise_address(s: str | None) -> str | None:
    s = clean_text(s)
    if not s:
        return s
    s = re.sub(r"\s*-\s*(\d[\d\s]{5,7})$", lambda m: " - " + re.sub(r"\s", "", m.group(1)), s)
    s = re.sub(r"\s*,\s*", ", ", s)
    s = re.sub(r"Shop\s*/\s*Unit", "Shop/Unit", s, flags=re.I)
    parts = split_address(s)
    if parts.get("state"):
        st = canonical_state(parts["state"])
        if st != parts["state"]:
            s = s.replace(parts["state"], st)
    return s


def split_address(addr: str | None) -> dict[str, str | None]:
    """'Shop/Unit 1, Tech Park Road, Visakhapatnam, Andhra Pradesh - 118383' -> parts."""
    out: dict[str, str | None] = {"line": None, "city": None, "state": None, "pin": None}
    if not addr:
        return out
    m = re.search(r"(\d{6})\s*$", addr)
    rest = addr
    if m:
        out["pin"] = m.group(1)
        rest = addr[: m.start()].rstrip(" -,")
    segs = [p.strip() for p in rest.split(",") if p.strip()]
    if segs:
        out["state"] = segs[-1]
    if len(segs) >= 2:
        out["city"] = segs[-2]
    if len(segs) >= 3:
        out["line"] = ", ".join(segs[:-2])
    return out


def proprietor_of(legal_name: str | None) -> tuple[str | None, str | None]:
    """'Neha Kaur (Prop. Vindhya Tours & Travels)' -> ('Neha Kaur', 'Vindhya Tours & Travels')."""
    if not legal_name:
        return None, None
    m = re.match(r"^\s*(.+?)\s*\(\s*Prop\.?\s*(.+?)\s*\)\s*$", legal_name, flags=re.I)
    if not m:
        return None, None
    return m.group(1).strip(), m.group(2).strip()


# ---------------------------------------------------------------------------
# field normalisers per doc type
# ---------------------------------------------------------------------------


def _normalise(doc_type: str, fld: str, value: str | None) -> str | None:
    if value is None:
        return None
    v = clean_text(value)
    if not v:
        return None
    if fld == "gstin":
        return repair_gstin_length(coerce_gstin(v.replace(" ", ""))) or None
    if fld in NAME_FIELDS:
        return v[0].upper() + v[1:]
    if fld == "udyam_number":
        u = coerce_udyam(v)
        return u if re.search(r"\d", u) else None
    if fld == "id_number":
        return coerce_syn_id(v)
    if fld.startswith("date") or fld in ("bill_date", "valid_till"):
        return normalise_date(v)
    if fld in ("amount_due_inr", "units_consumed", "consumer_number"):
        return normalise_digits(v)
    if fld in ("address", "supply_address"):
        return normalise_address(v)
    if fld == "state":
        return canonical_state(v)
    if fld == "constitution":
        return _canonical_from(v, CONSTITUTIONS)
    if fld == "designation":
        return _canonical_from(v, DESIGNATIONS, cutoff=85)
    if fld == "major_activity":
        return _canonical_from(v, ACTIVITIES)
    if fld == "type_of_registration":
        return _canonical_from(v, ("Regular", "Composition", "Casual Taxable Person", "Non-Resident"))
    return v


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------


def _body_lines(lines: list[Line]) -> list[Line]:
    out = []
    for ln in lines:
        t = _norm(ln.text)
        if any(m in t for m in FOOTER_MARKERS):
            break
        if any(t.startswith(m) or m in t[:40] for m in HEADER_MARKERS) and not out:
            continue
        out.append(ln)
    return out


def _extract_columns(doc_type: str, lines: list[Line]) -> Extraction:
    labels = LABELS[doc_type]
    wraps = {f: w for f, _v, w in labels}
    ex = Extraction(doc_type)
    parts: dict[str, list[str]] = {}
    confs: dict[str, list[float]] = {}
    value_x: dict[str, int] = {}
    current: str | None = None
    for ln in _body_lines(lines):
        words = [w.text for w in ln.words]
        fld, k, score = _match_label(words, labels)
        if fld and score >= 82 and fld not in parts:
            current = fld
            vals = ln.words[k:]
            parts[fld] = [" ".join(w.text for w in vals)]
            confs[fld] = [w.conf for w in vals]
            if vals:
                value_x[fld] = vals[0].x
            continue
        if current is None:
            continue
        # continuation line: drop a trailing label fragment in the left column
        cont_words = ln.words
        joined = _norm(" ".join(w.text for w in cont_words))
        for lc in LABEL_CONTINUATIONS:
            n = len(lc.split())
            if fuzz.ratio(_norm(" ".join(w.text for w in cont_words[:n])), lc) >= 80:
                cont_words = cont_words[n:]
                break
        else:
            vx = value_x.get(current)
            if vx is not None:
                cont_words = [w for w in cont_words if w.x >= vx - 40]
        if not cont_words or not joined:
            continue
        if not wraps.get(current):
            continue
        if current not in value_x:
            value_x[current] = cont_words[0].x
        parts[current].append(" ".join(w.text for w in cont_words))
        confs[current].extend(w.conf for w in cont_words)
    for fld, _v, _w in labels:
        raw = join_wrapped(parts.get(fld, []))
        ex.raw[fld] = raw
        ex.fields[fld] = _normalise(doc_type, fld, raw)
        cs = [c for c in confs.get(fld, []) if c >= 0]
        ex.confidence[fld] = round(sum(cs) / len(cs) / 100.0, 3) if cs else 0.0
    return ex


def _extract_stacked(doc_type: str, lines: list[Line]) -> Extraction:
    """Signatory card: label line above value line(s)."""
    labels = LABELS[doc_type]
    ex = Extraction(doc_type)
    parts: dict[str, list[str]] = {}
    confs: dict[str, list[float]] = {}
    current: str | None = None
    for ln in _body_lines(lines):
        t = _norm(ln.text)
        best_fld, best_sc = None, 0.0
        for fld, variants, _w in labels:
            for v in variants:
                sc = fuzz.ratio(t, v.lower())
                if sc > best_sc:
                    best_fld, best_sc = fld, sc
        if best_fld and best_sc >= 85 and best_fld not in parts:
            current = best_fld
            parts[current] = []
            confs[current] = []
            continue
        if current is None:
            continue
        # Same-line "Label: value" layouts are handled too.
        parts[current].append(ln.text)
        confs[current].extend(w.conf for w in ln.words)
    for fld, _v, _w in labels:
        raw = join_wrapped(parts.get(fld, []))
        ex.raw[fld] = raw
        ex.fields[fld] = _normalise(doc_type, fld, raw)
        cs = [c for c in confs.get(fld, []) if c >= 0]
        ex.confidence[fld] = round(sum(cs) / len(cs) / 100.0, 3) if cs else 0.0
    return ex


def extract_fields(doc_type: str, lines: list[Line]) -> Extraction:
    if doc_type == "signatory_id":
        return _extract_stacked(doc_type, lines)
    return _extract_columns(doc_type, lines)


def missing_required(ex: Extraction) -> list[str]:
    return [f for f in REQUIRED_FIELDS.get(ex.doc_type, ()) if not ex.fields.get(f)]
