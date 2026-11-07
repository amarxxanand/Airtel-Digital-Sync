"""Identifier validation: GSTIN (structure, state code, checksum, OCR coercion,
checksum-guided correction), Udyam number, signatory ID, dates.

Pure functions; the registry (``registry.py``) decides between candidates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-\d{2}-\d{7}$")
SYN_ID_RE = re.compile(r"^SYN-ID-\d{6}$")

# GST state codes (CBIC / GSTN table).
GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

# Udyam state codes (as used on Udyam certificates).
UDYAM_STATE_CODES: dict[str, str] = {
    "JK": "Jammu and Kashmir",
    "HP": "Himachal Pradesh",
    "PB": "Punjab",
    "CH": "Chandigarh",
    "UK": "Uttarakhand",
    "HR": "Haryana",
    "DL": "Delhi",
    "RJ": "Rajasthan",
    "UP": "Uttar Pradesh",
    "BR": "Bihar",
    "SK": "Sikkim",
    "AR": "Arunachal Pradesh",
    "NL": "Nagaland",
    "MN": "Manipur",
    "MZ": "Mizoram",
    "TR": "Tripura",
    "ML": "Meghalaya",
    "AS": "Assam",
    "WB": "West Bengal",
    "JH": "Jharkhand",
    "OD": "Odisha",
    "CG": "Chhattisgarh",
    "MP": "Madhya Pradesh",
    "GJ": "Gujarat",
    "DH": "Dadra and Nagar Haveli and Daman and Diu",
    "MH": "Maharashtra",
    "KR": "Karnataka",
    "KA": "Karnataka",
    "GA": "Goa",
    "LD": "Lakshadweep",
    "KL": "Kerala",
    "TN": "Tamil Nadu",
    "PY": "Puducherry",
    "AN": "Andaman and Nicobar Islands",
    "TS": "Telangana",
    "TG": "Telangana",
    "AP": "Andhra Pradesh",
    "LA": "Ladakh",
}

# OCR confusions (DejaVu Sans Mono: dotted 0 vs O; J read as I ...).
TO_DIGIT = {"O": "0", "D": "0", "Q": "0", "U": "0", "I": "1", "L": "1", "J": "1", "|": "1", "!": "1",
            "T": "7", "S": "5", "B": "8", "Z": "2", "G": "6", "A": "4"}
TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G", "4": "A", "7": "T"}
CONFUSABLE_GROUPS: tuple[frozenset[str], ...] = (
    frozenset("0OQD"),
    frozenset("1ILJ"),
    frozenset("5S"),
    frozenset("8B"),
    frozenset("2Z"),
    frozenset("6G"),
    frozenset("IT"),  # mono-font I (top serif) read as T by Tesseract 5.4 on Windows (K01)
)


def confusables(ch: str) -> set[str]:
    out: set[str] = set()
    for g in CONFUSABLE_GROUPS:
        if ch in g:
            out |= g
    out.discard(ch)
    return out


# ---------------------------------------------------------------------------
# GSTIN
# ---------------------------------------------------------------------------


def gstin_check_char(first14: str) -> str:
    """Official GSTIN check digit (Luhn mod 36 variant)."""
    total = 0
    for i, ch in enumerate(first14):
        v = GSTIN_CHARS.index(ch)
        p = v * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_checksum_valid(gstin: str) -> bool:
    g = (gstin or "").upper()
    if len(g) != 15 or any(c not in GSTIN_CHARS for c in g):
        return False
    return gstin_check_char(g[:14]) == g[14]


def gstin_format_valid(gstin: str) -> bool:
    g = (gstin or "").upper()
    return bool(GSTIN_RE.match(g)) and g[:2] in GST_STATE_CODES


def gstin_state(gstin: str) -> str | None:
    return GST_STATE_CODES.get((gstin or "")[:2])


def _position_class(i: int) -> str:
    if i in (0, 1, 7, 8, 9, 10):
        return "digit"
    if i in (2, 3, 4, 5, 6, 11):
        return "letter"
    if i == 13:
        return "Z"
    return "alnum"


def clean_identifier(raw: str) -> str:
    return re.sub(r"[^0-9A-Za-z|!]", "", raw or "").upper()


def coerce_gstin(raw: str) -> str:
    """Positional coercion by GSTIN structure (digits/letters/Z)."""
    s = clean_identifier(raw)
    if len(s) != 15:
        return s.replace("|", "1").replace("!", "1")
    out = []
    for i, ch in enumerate(s):
        cls = _position_class(i)
        if cls == "digit" and not ch.isdigit():
            ch = TO_DIGIT.get(ch, ch)
        elif cls == "letter" and not ch.isalpha():
            ch = TO_LETTER.get(ch, ch)
        elif cls == "Z":
            ch = "Z" if ch in "Z2" else ch
        elif ch in "|!":
            ch = "1"
        out.append(ch)
    g = "".join(out)
    # Index 12 (entity number) is almost always '1'; 'I'/'L' there are misreads.
    if g[12] in "IL|J":
        g = g[:12] + "1" + g[13:]
    # Index 14: if the read char is confusable with the computed check char, trust the checksum.
    if all(c in GSTIN_CHARS for c in g[:14]):
        chk = gstin_check_char(g[:14])
        if g[14] != chk and chk in confusables(g[14]):
            g = g[:14] + chk
    return g


def length_repair_candidates(g: str) -> list[str]:
    """OCR sometimes inserts a spurious glyph (16 chars) or drops one (14).

    Every single deletion/insertion whose positional coercion is structurally
    valid and checksum-valid (sorted, de-duplicated).
    """
    if len(g) == 15 or not 14 <= len(g) <= 16:
        return []
    cands: set[str] = set()
    if len(g) == 16:
        for i in range(16):
            c = coerce_gstin(g[:i] + g[i + 1:])
            if gstin_format_valid(c) and gstin_checksum_valid(c):
                cands.add(c)
    else:
        for i in range(15):
            for ch in GSTIN_CHARS:
                c = coerce_gstin(g[:i] + ch + g[i:])
                if gstin_format_valid(c) and gstin_checksum_valid(c):
                    cands.add(c)
    return sorted(cands)


def repair_gstin_length(g: str) -> str:
    """Apply a length repair only when it is unambiguous."""
    cands = length_repair_candidates(g)
    return cands[0] if len(cands) == 1 else g


def _allowed(i: int, ch: str) -> bool:
    cls = _position_class(i)
    if cls == "digit":
        return ch.isdigit()
    if cls == "letter":
        return ch.isalpha()
    if cls == "Z":
        return ch == "Z"
    if i == 12:
        return ch != "0"
    return True


def confusable_variants(gstin: str) -> list[str]:
    """Checksum-valid single substitutions over OCR-confusable characters."""
    out = []
    for i, ch in enumerate(gstin):
        for alt in sorted(confusables(ch)):
            if not _allowed(i, alt):
                continue
            cand = gstin[:i] + alt + gstin[i + 1:]
            if gstin_checksum_valid(cand) and gstin_format_valid(cand):
                out.append(cand)
    # Also re-derive the check char after a confusable swap in the body.
    return out


def single_substitution_variants(gstin: str) -> list[str]:
    """Checksum-valid single-character substitutions (typo search; registry decides).

    The check character itself is ambiguous under OCR (0/O ...), so a body
    substitution is also accepted when its derived check char is confusable
    with the one read.
    """
    out: list[str] = []
    if len(gstin) != 15 or any(c not in GSTIN_CHARS for c in gstin):
        return out
    read_chk = gstin[14]
    ok_chk = {read_chk} | confusables(read_chk)
    for i in range(14):
        for alt in GSTIN_CHARS:
            if alt == gstin[i] or not _allowed(i, alt):
                continue
            body = gstin[:i] + alt + gstin[i + 1:14]
            chk = gstin_check_char(body)
            if chk in ok_chk and body[:2] in GST_STATE_CODES:
                out.append(body + chk)
    for alt in GSTIN_CHARS:  # typo in the check char itself
        cand = gstin[:14] + alt
        if alt != read_chk and gstin_checksum_valid(cand):
            out.append(cand)
    return out


@dataclass
class GstinCheck:
    raw: str
    value: str  # best reading after coercion / OCR-confusable correction
    format_valid: bool
    checksum_valid: bool
    state: str | None
    ocr_corrections: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "format_valid": self.format_valid,
            "checksum_valid": self.checksum_valid,
            "state": self.state,
            "ocr_corrected": bool(self.ocr_corrections),
        }


def check_gstin(raw: str) -> GstinCheck:
    g = coerce_gstin(raw)
    notes = []
    if g != clean_identifier(raw):
        notes.append("positional_coercion")
    return GstinCheck(
        raw=raw,
        value=g,
        format_valid=gstin_format_valid(g),
        checksum_valid=gstin_checksum_valid(g),
        state=gstin_state(g),
        ocr_corrections=notes,
    )


def pan_from_gstin(gstin: str) -> str:
    return gstin[2:12] if len(gstin) == 15 else ""


# ---------------------------------------------------------------------------
# Udyam / signatory ID / dates
# ---------------------------------------------------------------------------


def coerce_udyam(raw: str) -> str:
    s = re.sub(r"\s+", "", raw or "").upper().replace("_", "-").replace("—", "-").replace("–", "-")
    m = re.match(r"^UD[YV]AM-?([A-Z0-9]{2})-?([A-Z0-9]{2})-?([A-Z0-9]{7})$", s)
    if not m:
        return s
    st = "".join(TO_LETTER.get(c, c) for c in m.group(1))
    a = "".join(TO_DIGIT.get(c, c) for c in m.group(2))
    b = "".join(TO_DIGIT.get(c, c) for c in m.group(3))
    return f"UDYAM-{st}-{a}-{b}"


def udyam_format_valid(udyam: str) -> bool:
    u = (udyam or "").upper()
    return bool(UDYAM_RE.match(u)) and u[6:8] in UDYAM_STATE_CODES


def udyam_state(udyam: str) -> str | None:
    u = (udyam or "").upper()
    return UDYAM_STATE_CODES.get(u[6:8]) if u.startswith("UDYAM-") else None


def coerce_syn_id(raw: str) -> str:
    s = re.sub(r"\s+", "", raw or "").upper()
    m = re.match(r"^SYN-?[I1L]D-?([0-9A-Z]+)$", s)
    if not m:
        return s
    return "SYN-ID-" + "".join(TO_DIGIT.get(c, c) for c in m.group(1))


def syn_id_valid(value: str) -> bool:
    return bool(SYN_ID_RE.match(value or ""))


def parse_iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def date_sane(value: str | None, *, earliest: date = date(1950, 1, 1), latest: date | None = None) -> bool:
    d = parse_iso(value)
    if d is None:
        return False
    if d < earliest:
        return False
    return not (latest and d > latest)
