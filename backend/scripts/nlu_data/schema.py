"""Interface of a language content module (``scripts/nlu_data/lang_<code>.py``) and its validator.

A content module is plain data. Required module-level names:

    LANG: str                      # one of LANG_CODES; must match the file name (lang_hi_latn.py -> "hi_latn")
    SCRIPT: str                    # main script, ISO 15924: Latn Deva Gujr Guru Beng Taml Telu Knda Mlym

    BUSINESS: dict[str, list[str]] # label -> noun phrases naming the business, usable as the object of a frame
                                   # ("किराने की दुकान", "medical store"). Labels: nlu_labels.BT_CANONICAL types and
                                   # "other:<segment>" for real businesses outside that list (car garage, tent house,
                                   # brick kiln, tattoo studio...). Include colloquial, code-mixed and English-loanword
                                   # forms the way owners really say them (native script AND Latin where people do).
    CITY_LOC: dict[str, list[str]] # canonical city (nlu_labels.CITY_KNOWN) -> locative phrase meaning "in <city>"
                                   # ("लखनऊ में", "சென்னையில்", "in Pune"), inflected forms welcome.
    CITY_NAME: dict[str, list[str]]# canonical city -> the bare name as typed in this language/script.
    NEEDS: dict[str, list[str]]    # need tag (nlu_labels.NEED_LABELS) -> COMPLETE CLAUSES expressing that need.
                                   # Mix direct keyword clauses ("CCTV कैमरे चाहिए") with indirect paraphrases that
                                   # avoid the keyword ("मैं बाहर रहूँ तब भी दुकान फ़ोन पर दिखती रहे" -> cctv).
    GST_YES, GST_NO: list[str]     # complete clauses. GST_NO includes "applied / pending / will apply / not yet"
    UDYAM_YES, UDYAM_NO: list[str] # same for Udyam / MSME registration.
    STAFF, SITES, BUDGET: list[str]# clauses containing "{n}" ("{n} लोग काम करते हैं", "{n} ब्रांच हैं",
                                   # "महीने का बजट {n} रुपये है"). The model is not trained on numbers; these add realism.
    FRAMES: list[tuple[str, str]]  # (frame_id, template). Full natural messages using any of the placeholders
                                   # {bt} {city} {city_name} {staff} {sites} {need} {need2} {gst} {udyam} {budget}.
                                   # Frame ids are unique within the module; the builder splits train/val/test by
                                   # frame, so write many different frames rather than many fillers.
    BARE: list[tuple[str, str]]    # (bare_id, template) short replies to one question, exactly one placeholder:
                                   # {bt}, {city_name}, {need}, {gst} or {udyam} ("{bt}", "{bt} है", "{need}").
    NEGATIVES: list[str]           # complete messages with NO business type, NO city, NO need, NO GST/Udyam
                                   # status: greetings + mic checks + ASR noise ("hello hello audible"), questions
                                   # to the bot, off-topic talk, requests for unrelated services ("can you suggest
                                   # a good astrologer"), statements about the speaker. No placeholders.
    REG_DISTRACTORS: list[str]     # clauses that mention tax / GST / registration words WITHOUT saying whether the
                                   # business has a GSTIN or Udyam ("my CA handles GST work", "what is Udyam?").
    NEED_DISTRACTORS: list[str]    # clauses with need-like words that are NOT a request ("the camera at home broke",
                                   # "my nephew does the billing") -> no need.

Optional: ``NOTES: str`` (free text for reviewers) and
    TOWNS: list[tuple[str, str]]   # (bare name, locative phrase) of real towns that are NOT among the 40
                                   # catalogue cities ("अजमेर", "अजमेर में"). Rendered into {city_name}/{city} with
                                   # city label null, so the model learns that an unknown town is not a known city
                                   # (without them it maps Warangal to Thane, Patiala to Patna). >= 20 when present.

Labelling rules the builder applies (content authors only pick the right key):
- {bt} label = its BUSINESS key; with {sites} n >= 2 the chain rule (nlu_labels.CHAIN_OF) upgrades it.
- {need}/{need2} label = their NEEDS keys; {gst} -> True/False from GST_YES/GST_NO; {udyam} likewise.
- Anything not filled by a placeholder is unstated: null / [].
"""

from __future__ import annotations

import importlib
import re
import string
from types import ModuleType
from typing import Any

from app.advisor import nlu_labels as L

LANG_CODES: tuple[str, ...] = ("en", "hi", "hi_latn", "mr", "gu", "pa", "bn", "ta", "te", "kn", "ml")
SCRIPTS = {"en": "Latn", "hi": "Deva", "hi_latn": "Latn", "mr": "Deva", "gu": "Gujr", "pa": "Guru", "bn": "Beng",
           "ta": "Taml", "te": "Telu", "kn": "Knda", "ml": "Mlym"}
# Unicode block of each Indic script (for the script-share check).
SCRIPT_RANGE = {"Deva": (0x0900, 0x097F), "Beng": (0x0980, 0x09FF), "Guru": (0x0A00, 0x0A7F),
                "Gujr": (0x0A80, 0x0AFF), "Taml": (0x0B80, 0x0BFF), "Telu": (0x0C00, 0x0C7F),
                "Knda": (0x0C80, 0x0CFF), "Mlym": (0x0D00, 0x0D7F)}

PLACEHOLDERS = frozenset({"bt", "city", "city_name", "staff", "sites", "need", "need2", "gst", "udyam", "budget"})
BARE_PLACEHOLDERS = frozenset({"bt", "city_name", "need", "gst", "udyam"})

# Minimum sizes. They keep each language pulling its weight in the mix; more is better.
MIN = {
    "canonical_types": 30,   # of the 38 BT_CANONICAL types
    "phrases_per_type": 1,
    "other_per_segment": 5,  # other:<segment> phrases
    "cities": 20,
    "need_tags": 20,         # all of them
    "phrases_per_need": 4,
    "reg_clauses": 6,        # each of GST_YES / GST_NO / UDYAM_YES / UDYAM_NO
    "qty_clauses": 4,        # each of STAFF / SITES / BUDGET
    "frames": 30,
    "bare": 8,
    "negatives": 60,
    "reg_distractors": 8,
    "need_distractors": 8,
    "towns": 20,
}
REQUIRED = ("LANG", "SCRIPT", "BUSINESS", "CITY_LOC", "CITY_NAME", "NEEDS", "GST_YES", "GST_NO", "UDYAM_YES",
            "UDYAM_NO", "STAFF", "SITES", "BUDGET", "FRAMES", "BARE", "NEGATIVES", "REG_DISTRACTORS",
            "NEED_DISTRACTORS")


def fields_of(template: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(template) if f}


def script_share(texts: list[str], script: str) -> float:
    """Share of letters in ``script`` (Latin letters count as Latin)."""
    if script == "Latn":
        lo, hi = 0x0041, 0x024F
    else:
        lo, hi = SCRIPT_RANGE[script]
    total = mine = 0
    for t in texts:
        for ch in t:
            if ch.isalpha() or 0x0900 <= ord(ch) <= 0x0DFF:
                total += 1
                mine += lo <= ord(ch) <= hi
    return mine / total if total else 0.0


def _strs(errors: list[str], name: str, value: Any, minimum: int, *, need_n: bool = False,
          no_fields: bool = False) -> None:
    if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
        errors.append(f"{name}: must be a list of non-empty strings")
        return
    if len(value) < minimum:
        errors.append(f"{name}: {len(value)} < {minimum}")
    if len(set(value)) != len(value):
        errors.append(f"{name}: duplicate entries")
    for s in value:
        f = fields_of(s)
        if need_n and f != {"n"}:
            errors.append(f"{name}: {s!r} must contain exactly the placeholder {{n}}")
        if no_fields and f:
            errors.append(f"{name}: {s!r} must not contain placeholders")


def validate(mod: ModuleType) -> list[str]:
    """Return a list of problems (empty = valid)."""
    errors: list[str] = []
    missing = [n for n in REQUIRED if not hasattr(mod, n)]
    if missing:
        return [f"missing names: {missing}"]
    lang = mod.LANG
    if lang not in LANG_CODES:
        errors.append(f"LANG {lang!r} not in {LANG_CODES}")
    elif not mod.__name__.endswith(f"lang_{lang}"):
        errors.append(f"LANG {lang!r} does not match module {mod.__name__}")
    elif mod.SCRIPT != SCRIPTS[lang]:
        errors.append(f"SCRIPT {mod.SCRIPT!r} should be {SCRIPTS[lang]!r}")

    bad_bt = [k for k in mod.BUSINESS if k not in L.BT_LABELS]
    if bad_bt:
        errors.append(f"BUSINESS: unknown labels {bad_bt}")
    canon = [k for k in mod.BUSINESS if k in L.BT_CANONICAL]
    if len(canon) < MIN["canonical_types"]:
        errors.append(f"BUSINESS: {len(canon)} canonical types < {MIN['canonical_types']} "
                      f"(missing: {sorted(set(L.BT_CANONICAL) - set(canon))})")
    for seg in L.SEGMENTS:
        if len(mod.BUSINESS.get(f"other:{seg}", [])) < MIN["other_per_segment"]:
            errors.append(f"BUSINESS: other:{seg} needs >= {MIN['other_per_segment']} phrases")
    for k, v in mod.BUSINESS.items():
        _strs(errors, f"BUSINESS[{k}]", v, MIN["phrases_per_type"], no_fields=True)

    for name in ("CITY_LOC", "CITY_NAME"):
        d = getattr(mod, name)
        bad = [k for k in d if k not in L.CITY_KNOWN]
        if bad:
            errors.append(f"{name}: unknown cities {bad}")
        if len(d) < MIN["cities"]:
            errors.append(f"{name}: {len(d)} cities < {MIN['cities']}")
        for k, v in d.items():
            _strs(errors, f"{name}[{k}]", v, 1, no_fields=True)

    bad_needs = [k for k in mod.NEEDS if k not in L.NEED_LABELS]
    if bad_needs:
        errors.append(f"NEEDS: unknown tags {bad_needs}")
    if len(set(mod.NEEDS) & set(L.NEED_LABELS)) < MIN["need_tags"]:
        errors.append(f"NEEDS: missing tags {sorted(set(L.NEED_LABELS) - set(mod.NEEDS))}")
    for k, v in mod.NEEDS.items():
        _strs(errors, f"NEEDS[{k}]", v, MIN["phrases_per_need"], no_fields=True)

    for name in ("GST_YES", "GST_NO", "UDYAM_YES", "UDYAM_NO"):
        _strs(errors, name, getattr(mod, name), MIN["reg_clauses"], no_fields=True)
    for name in ("STAFF", "SITES", "BUDGET"):
        _strs(errors, name, getattr(mod, name), MIN["qty_clauses"], need_n=True)
    _strs(errors, "NEGATIVES", mod.NEGATIVES, MIN["negatives"], no_fields=True)
    _strs(errors, "REG_DISTRACTORS", mod.REG_DISTRACTORS, MIN["reg_distractors"], no_fields=True)
    _strs(errors, "NEED_DISTRACTORS", mod.NEED_DISTRACTORS, MIN["need_distractors"], no_fields=True)

    for name, allowed, minimum, exactly_one in (("FRAMES", PLACEHOLDERS, MIN["frames"], False),
                                               ("BARE", BARE_PLACEHOLDERS, MIN["bare"], True)):
        items = getattr(mod, name)
        if not isinstance(items, list) or not all(isinstance(x, tuple) and len(x) == 2 for x in items):
            errors.append(f"{name}: must be a list of (id, template) tuples")
            continue
        ids = [i for i, _ in items]
        if len(set(ids)) != len(ids):
            errors.append(f"{name}: duplicate ids")
        if len(items) < minimum:
            errors.append(f"{name}: {len(items)} < {minimum}")
        for fid, tpl in items:
            if not re.fullmatch(r"[a-z0-9_]+", fid):
                errors.append(f"{name}: id {fid!r} must match [a-z0-9_]+")
            f = fields_of(tpl)
            if f - allowed:
                errors.append(f"{name}[{fid}]: unknown placeholders {sorted(f - allowed)}")
            if exactly_one and len(f) != 1:
                errors.append(f"{name}[{fid}]: needs exactly one placeholder, has {sorted(f)}")
            if not exactly_one and not f:
                errors.append(f"{name}[{fid}]: has no placeholder")

    towns = getattr(mod, "TOWNS", None)
    if towns is not None:
        if not isinstance(towns, list) or not all(isinstance(x, tuple) and len(x) == 2 and all(
                isinstance(y, str) and y.strip() for y in x) for x in towns):
            errors.append("TOWNS: must be a list of (bare name, locative phrase) tuples")
        else:
            if len(towns) < MIN["towns"]:
                errors.append(f"TOWNS: {len(towns)} < {MIN['towns']}")
            from app.advisor import nlu

            known = [name for name, loc in towns if nlu._find_city_known(name) or nlu._find_city_known(loc)]
            if known:
                errors.append(f"TOWNS: these resolve to a catalogue city (not allowed): {known[:8]}")
    if lang in SCRIPTS and not errors:
        texts = [t for _, t in mod.FRAMES] + list(mod.NEGATIVES) + [p for v in mod.NEEDS.values() for p in v]
        share = script_share(texts, SCRIPTS[lang])
        floor = 0.9 if SCRIPTS[lang] == "Latn" else 0.6  # code-mixing with Latin words is fine in Indic scripts
        if share < floor:
            errors.append(f"script share of {SCRIPTS[lang]} is {share:.2f} < {floor}")
    return errors


def load(code: str) -> ModuleType:
    return importlib.import_module(f"scripts.nlu_data.lang_{code}")


def main() -> int:  # python -m scripts.nlu_data.schema [codes...]
    import sys

    codes = sys.argv[1:] or list(LANG_CODES)
    bad = 0
    for code in codes:
        try:
            errs = validate(load(code))
        except ModuleNotFoundError:
            errs = ["module not written yet"]
        bad += bool(errs)
        print(f"lang_{code}: {'OK' if not errs else ''}")
        for e in errs:
            print(f"  - {e}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
