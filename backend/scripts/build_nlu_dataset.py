"""Build the synthetic training set of the on-host NLU model (``local_nlu``). SPEC section 7.

    cd backend && .venv/bin/python -m scripts.build_nlu_dataset [--out var/ml/nlu_dataset] [--seed 13]
        [--langs en hi ...] [--target-per-lang 2500] [--fixture tests/fixtures/advisor_nlu_eval.json]
        [--distill --teacher gemini|anthropic --distill-n N] [--allow-invalid]

Input: the hand-written content modules ``scripts/nlu_data/lang_<code>.py`` (interface + validator in
``scripts/nlu_data/schema.py``). Output: ``train.jsonl``, ``val.jsonl``, ``test.jsonl`` and ``manifest.json``.

Guarantees
- Deterministic: every random choice comes from a ``random.Random`` seeded with a sha256 of (seed, lang, family,
  attempt); iteration follows list order or sorted keys; JSON is written with ``sort_keys``. Two runs with the same
  inputs give byte-identical files (sha256 per file in the manifest).
- Family split: an example's family is its frame / bare template / negative / distractor string. sha256(family)
  decides train 80 / val 10 / test 10, so a family never spans splits. Negatives and distractors combined into one
  message are drawn from the same split.
- Lexical holdout: ~10% of business phrases (sha256 of the normalised phrase, the same in every language) never
  appear in train or val; test frames use them often, as out-of-vocabulary wording.
- Leak guard: a generated text is dropped when its normalised form equals a fixture text or has a char-trigram
  Jaccard >= 0.8 with one (prefix-filtered inverted index, so it stays fast). Works with a missing or half-written
  fixture (texts are salvaged with a regex from invalid JSON).
- >= 30% pure abstention (all labels null / []): negatives, augmented negatives and distractor sentences.
- No PII / KYC / customer data: everything comes from templates (plus optional teacher paraphrases of them).

``--distill`` asks a teacher LLM (Gemini or Claude, keys from the environment) for colloquial paraphrases of
sampled seed examples, labels them with ``nlu.LLM_EXTRACT_SYSTEM``/``LLM_EXTRACT_SCHEMA``, passes the labels through
``nlu.sanitize_llm`` and the GST/Udyam evidence guards, and keeps a paraphrase only when its labels equal the seed's.
Teacher responses are cached in ``<out>/teacher_cache/`` keyed by the sha256 of the request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from app.advisor import nlu
from app.advisor import nlu_labels as L
from app.catalogue import segments as seg
from scripts.nlu_data import schema

GENERATOR_VERSION = "build_nlu_dataset/4"
BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_OUT = Path("var/ml/nlu_dataset")
DEFAULT_FIXTURE = Path("tests/fixtures/advisor_nlu_eval.json")
SPLITS = ("train", "val", "test")
LEAK_JACCARD = 0.8
HOLDOUT_PCT = 10
TEST_HELDOUT_BIAS = 0.4  # chance a test-split {bt} uses a held-out phrase when its label has one
# Share of each language's target per generator. Pure abstention = negative + distractor (0.36 nominal).
MIX = {"frame": 0.46, "bare": 0.12, "frame_distractor": 0.06, "negative": 0.22, "distractor": 0.14}
ATTEMPTS = 4  # tries per wanted example before a family gives up (duplicates, leaks)
# Every trainable business phrase appears in at least this many training examples (see cover_phrases).
MIN_PHRASE_TRAIN = 3
# Share of {city}/{city_name} fills that use a town outside the 40 catalogue cities (label null), when the module
# lists TOWNS. Without them the city head maps every unknown town to a similar-sounding catalogue city.
TOWN_SHARE = 0.25
# After the coverage top-up, each language is topped up with more negative / distractor variants until at least
# this share of its examples is pure abstention (SPEC 7 asks for >= 30%).
ABSTAIN_FLOOR = 0.34

STAFF_N = (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 18, 20, 25, 30, 40, 50, 60)
SITES_N = (2, 3, 4, 5, 6, 7, 8, 10, 12, 15)
BUDGET_N = (500, 800, 1000, 1200, 1500, 2000, 2500, 3000, 4000, 5000, 6000, 7500, 8000, 10000, 12000, 15000,
            20000, 25000, 30000, 40000, 50000)


def lang_tag(code: str) -> str:
    """Output language tag (the fixture's spelling): hi_latn -> hi-Latn."""
    return "hi-Latn" if code == "hi_latn" else code


def code_of(tag: str) -> str:
    return "hi_latn" if tag.lower() in ("hi-latn", "hi_latn", "hinglish") else tag


# ---------------------------------------------------------------------------
# Language-neutral augmentation material (greetings and fillers never carry a label)
# ---------------------------------------------------------------------------
GREETINGS: dict[str, tuple[str, ...]] = {
    "en": ("hello", "hi", "hi there", "good morning", "good evening", "hello sir", "hey", "namaste", "hello madam"),
    "hi_latn": ("namaste", "namaste ji", "hello ji", "ram ram ji", "hello bhaiya", "sat sri akal ji", "salaam",
                "namaskar", "hello sir ji", "jai shri krishna"),
    "hi": ("नमस्ते", "नमस्ते जी", "हैलो", "राम राम जी", "जी नमस्कार", "हेलो सर", "प्रणाम", "नमस्कार भैया"),
    "mr": ("नमस्कार", "नमस्कार साहेब", "हॅलो", "राम राम", "नमस्ते"),
    "gu": ("નમસ્તે", "કેમ છો", "જય શ્રી કૃષ્ણ", "હેલો", "નમસ્કાર"),
    "pa": ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ", "ਹੈਲੋ", "ਨਮਸਤੇ ਜੀ"),
    "bn": ("নমস্কার", "হ্যালো", "আদাব", "নমস্কার দাদা"),
    "ta": ("வணக்கம்", "வணக்கம் சார்", "ஹலோ"),
    "te": ("నమస్కారం", "నమస్తే", "హలో అండి"),
    "kn": ("ನಮಸ್ಕಾರ", "ಹಲೋ", "ನಮಸ್ಕಾರ ಸರ್"),
    "ml": ("നമസ്കാരം", "ഹലോ", "നമസ്കാരം സർ"),
}
FILLERS: dict[str, tuple[str, ...]] = {
    "en": ("umm", "uh", "okay so", "see", "actually", "basically", "so", "you know", "hmm"),
    "hi_latn": ("umm", "haan to", "matlab", "dekhiye", "achha", "wo kya hai ki", "suniye", "haan ji", "hmm"),
    "hi": ("अं", "हाँ तो", "मतलब", "देखिए", "अच्छा", "वो क्या है कि", "सुनिए", "हम्म"),
    "mr": ("म्हणजे", "बघा", "हां तर", "अं", "ऐका"),
    "gu": ("એટલે", "જુઓ", "હા તો", "અં"),
    "pa": ("ਮਤਲਬ", "ਦੇਖੋ", "ਹਾਂ ਜੀ", "ਅੱਛਾ"),
    "bn": ("মানে", "দেখুন", "হ্যাঁ তো", "আচ্ছা"),
    "ta": ("அதாவது", "பாருங்க", "சரி", "ம்ம்"),
    "te": ("అంటే", "చూడండి", "సరే", "ఆ"),
    "kn": ("ಅಂದ್ರೆ", "ನೋಡಿ", "ಸರಿ", "ಹ್ಮ್"),
    "ml": ("അതായത്", "നോക്കൂ", "ശരി", "ഹ്മ്"),
}
THOUSAND = {"en": "thousand", "hi_latn": "hazaar", "hi": "हज़ार", "mr": "हजार", "gu": "હજાર", "pa": "ਹਜ਼ਾਰ",
            "bn": "হাজার", "ta": "ஆயிரம்", "te": "వేలు", "kn": "ಸಾವಿರ", "ml": "ആയിരം"}
NATIVE_ZERO = {"Deva": 0x0966, "Beng": 0x09E6, "Guru": 0x0A66, "Gujr": 0x0AE6, "Taml": 0x0BE6, "Telu": 0x0C66,
               "Knda": 0x0CE6, "Mlym": 0x0D66}
LANG_NAME = {
    "en": "English (Indian English, Latin script)",
    "hi": "Hindi in Devanagari script (English loanwords in Devanagari are fine)",
    "hi_latn": "Hinglish: Hindi typed in Roman/Latin letters, mixed with English words",
    "mr": "Marathi in Devanagari script", "gu": "Gujarati in Gujarati script", "pa": "Punjabi in Gurmukhi script",
    "bn": "Bengali in Bengali script", "ta": "Tamil in Tamil script", "te": "Telugu in Telugu script",
    "kn": "Kannada in Kannada script", "ml": "Malayalam in Malayalam script",
}
# Number words that belong to one Devanagari language only (NUMBER_WORDS mixes hi and mr).
_HI_ONLY = {"दो", "पांच", "पाँच", "छह", "छः", "नौ", "दस", "बारह", "पंद्रह", "बीस", "पच्चीस", "चालीस", "पचास", "सौ"}
_MR_ONLY = {"दोन", "पाच", "सहा", "नऊ", "दहा", "बारा", "वीस"}
_LATIN_SKIP = {"single", "a couple of", "couple of", "hundred"}


def _number_words(code: str, script: str) -> dict[int, list[str]]:
    """value -> number words of this language (from nlu.NUMBER_WORDS, so the deterministic parser knows them)."""
    keys = list(nlu.NUMBER_WORDS)
    latin = [k for k in keys if all(ord(c) < 0x0900 for c in k)]
    split = latin.index("ek") if "ek" in latin else len(latin)
    if code == "en":
        words = [k for k in latin[:split] if k not in _LATIN_SKIP]
    elif code == "hi_latn":
        words = latin[split:]
    elif script == "Latn":
        words = []
    else:
        lo, hi = schema.SCRIPT_RANGE[script]
        words = [k for k in keys if k and all(lo <= ord(c) <= hi or c == " " for c in k)]
        if code == "hi":
            words = [w for w in words if w not in _MR_ONLY]
        elif code == "mr":
            words = [w for w in words if w not in _HI_ONLY]
    out: dict[int, list[str]] = defaultdict(list)
    for w in words:
        out[nlu.NUMBER_WORDS[w]].append(w)
    return dict(out)


# ---------------------------------------------------------------------------
# Hashing / determinism helpers
# ---------------------------------------------------------------------------
def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def rng_for(*parts: Any) -> random.Random:
    return random.Random(int(_sha("\x1f".join(map(str, parts)))[:16], 16))


def split_of(family: str) -> str:
    """train 80 / val 10 / test 10 by sha256. Negative and distractor families (<tag>/n|d/<hash of the normalised
    sentence>) split on the sentence alone, so the same sentence lands in the same split in every language."""
    parts = family.split("/")
    key = "/".join(parts[1:]) if len(parts) == 3 and parts[1] in ("n", "d") else family
    b = int(_sha(key), 16) % 100
    return "train" if b < 80 else "val" if b < 90 else "test"


def leak_norm(text: str) -> str:
    """nlu.normalize + punctuation/symbols stripped + whitespace collapsed (the leak-guard and dedup key)."""
    t = nlu.normalize(text)
    t = "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in t)
    return " ".join(t.split())


def trigrams(t: str) -> frozenset[str]:
    if len(t) < 3:
        return frozenset([t]) if t else frozenset()
    return frozenset(t[i:i + 3] for i in range(len(t) - 2))


def is_held_out(phrase: str) -> bool:
    return int(_sha("holdout\x1f" + leak_norm(phrase)), 16) % 100 < HOLDOUT_PCT


# ---------------------------------------------------------------------------
# Fixture leak guard
# ---------------------------------------------------------------------------
def load_fixture_texts(path: Path) -> tuple[list[str], str]:
    """Texts of the eval fixture and a status: ok | missing | partial | empty. Never raises."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return [], "missing"
    texts: list[str] = []
    status = "ok"
    try:
        data = json.loads(raw)
        cases = data.get("cases", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        for c in cases:
            if isinstance(c, dict) and isinstance(c.get("text"), str) and c["text"].strip():
                texts.append(c["text"])
    except ValueError:  # being written right now: salvage every complete "text": "..." string
        status = "partial"
        for m in re.finditer(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"', raw):
            try:
                texts.append(json.loads(f'"{m.group(1)}"'))
            except ValueError:
                continue
    return texts, (status if texts else "empty")


class LeakGuard:
    """Exact match + char-trigram Jaccard >= threshold against the fixture texts.

    Prefix filter: if J(A, B) >= t then |A & B| >= ceil(t * |A|), so any |A| - ceil(t * |A|) + 1 trigrams of A
    include one of B's. Taking A's rarest trigrams (by fixture document frequency) as that prefix makes the
    candidate set tiny; candidates are then checked exactly with a length filter first.
    """

    def __init__(self, texts: list[str], threshold: float = LEAK_JACCARD) -> None:
        self.t = threshold
        norms = sorted({leak_norm(x) for x in texts if leak_norm(x)})
        self.exact = set(norms)
        self.grams = [trigrams(n) for n in norms]
        self.index: dict[str, list[int]] = defaultdict(list)
        for i, g in enumerate(self.grams):
            for x in sorted(g):
                self.index[x].append(i)
        self.df = {k: len(v) for k, v in self.index.items()}

    def __len__(self) -> int:
        return len(self.exact)

    def hit(self, text: str) -> bool:
        if not self.exact:
            return False
        n = leak_norm(text)
        if n in self.exact:
            return True
        a = trigrams(n)
        if not a:
            return False
        need = math.ceil(self.t * len(a))
        prefix = sorted(a, key=lambda x: (self.df.get(x, 0), x))[:len(a) - need + 1]
        cands = sorted({i for x in prefix for i in self.index.get(x, ())})
        for i in cands:
            b = self.grams[i]
            if not (self.t * len(a) <= len(b) <= len(a) / self.t):
                continue
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= self.t:
                return True
        return False


# ---------------------------------------------------------------------------
# Per-language content, prepared once
# ---------------------------------------------------------------------------
class LangData:
    def __init__(self, mod: ModuleType) -> None:
        self.mod = mod
        self.code: str = mod.LANG
        self.tag = lang_tag(self.code)
        self.script: str = mod.SCRIPT
        self.latin = self.script == "Latn"
        self.greetings = GREETINGS.get(self.code, ("hello",))
        self.fillers = FILLERS.get(self.code, ("umm",))
        self.thousand = THOUSAND.get(self.code, "thousand")
        self.numwords = _number_words(self.code, self.script)
        # Business phrases: held-out ones only in test.
        self.bt_labels = [b for b in L.BT_LABELS if mod.BUSINESS.get(b)]
        # A held-out phrase inside a phrase the model trains on ("ফার্মেসি" in "ফার্মেসি চেন") is not unseen: train it.
        all_phrases = [p for b in self.bt_labels for p in mod.BUSINESS[b]]
        seen_norm = [leak_norm(p) for p in all_phrases if not is_held_out(p)]
        contained = {p for p in all_phrases if is_held_out(p)
                     and any(leak_norm(p) in q and leak_norm(p) != q for q in seen_norm)}
        self.bt_all: dict[str, list[str]] = {}
        self.bt_seen: dict[str, list[str]] = {}
        self.bt_held: dict[str, list[str]] = {}
        for b in self.bt_labels:
            phrases = list(dict.fromkeys(mod.BUSINESS[b]))
            held = [p for p in phrases if is_held_out(p) and p not in contained]
            if len(held) == len(phrases):  # keep at least one trainable phrase per label
                keep = max(phrases, key=lambda p: (_sha("holdout\x1f" + leak_norm(p)), p))
                held = [p for p in held if p != keep]
            self.bt_all[b] = phrases
            self.bt_held[b] = held
            self.bt_seen[b] = [p for p in phrases if p not in held]
        self.force_bt: tuple[str, str] | None = None  # set by cover_phrases to render one chosen phrase
        self.city_loc = {c: list(mod.CITY_LOC[c]) for c in L.CITY_KNOWN if mod.CITY_LOC.get(c)}
        self.city_name = {c: list(mod.CITY_NAME[c]) for c in L.CITY_KNOWN if mod.CITY_NAME.get(c)}
        self.city_both = [c for c in self.city_loc if c in self.city_name]
        self.towns: list[tuple[str, str]] = list(dict.fromkeys(getattr(mod, "TOWNS", None) or []))
        self.need_tags = [t for t in L.NEED_LABELS if mod.NEEDS.get(t)]
        # Families -> split.
        self.frames = [(fid, tpl, f"{self.tag}/f/{fid}") for fid, tpl in mod.FRAMES]
        self.bare = [(bid, tpl, f"{self.tag}/b/{bid}") for bid, tpl in mod.BARE]
        self.negatives = [(s, f"{self.tag}/n/{_sha(leak_norm(s))[:10]}") for s in dict.fromkeys(mod.NEGATIVES)]
        dist = [s for s in dict.fromkeys(list(mod.REG_DISTRACTORS) + list(mod.NEED_DISTRACTORS))]
        self.distractors = [(s, f"{self.tag}/d/{_sha(leak_norm(s))[:10]}") for s in dist]
        self.neg_by_split: dict[str, list[str]] = {s: [] for s in SPLITS}
        for s, fam in self.negatives:
            self.neg_by_split[split_of(fam)].append(s)
        self.dist_by_split: dict[str, list[str]] = {s: [] for s in SPLITS}
        for s, fam in self.distractors:
            self.dist_by_split[split_of(fam)].append(s)

    def holdout_stats(self) -> dict[str, int]:
        return {"phrases": sum(len(v) for v in self.bt_all.values()),
                "held_out": sum(len(v) for v in self.bt_held.values())}

    # --- slot fillers ------------------------------------------------------
    def pick_bt(self, rng: random.Random, split: str) -> tuple[str, str]:
        if self.force_bt is not None:
            return self.force_bt
        label = rng.choice(self.bt_labels)
        if split == "test":
            held = self.bt_held[label]
            if held and rng.random() < TEST_HELDOUT_BIAS:
                return label, rng.choice(held)
            return label, rng.choice(self.bt_all[label])
        return label, rng.choice(self.bt_seen[label])

    def native(self, s: str) -> str:
        zero = NATIVE_ZERO.get(self.script)
        return "".join(chr(zero + int(c)) if zero and c.isdigit() else c for c in s)

    def render_num(self, rng: random.Random, n: int, budget: bool = False) -> str:
        opts = ["ascii", "ascii"]
        if not self.latin:
            opts.append("native")
        if n in self.numwords:
            opts.append("words")
        if budget and n >= 1000 and n % 1000 == 0:
            opts += ["thousand", "comma"]
            if n // 1000 in self.numwords:
                opts.append("word_thousand")
            if self.latin:
                opts.append("k")
        if budget and n >= 1000 and n % 1000 and n % 100 == 0:
            opts.append("comma")
        mode = rng.choice(opts)
        if mode == "native":
            return self.native(str(n))
        if mode == "words":
            return rng.choice(self.numwords[n])
        if mode == "thousand":
            k = str(n // 1000)
            return f"{self.native(k) if not self.latin and rng.random() < 0.4 else k} {self.thousand}"
        if mode == "word_thousand":
            return f"{rng.choice(self.numwords[n // 1000])} {self.thousand}"
        if mode == "k":
            return f"{n // 1000}k"
        if mode == "comma":
            s = f"{n:,}"
            return self.native(s) if not self.latin and rng.random() < 0.4 else s
        return str(n)


def empty_labels() -> dict[str, Any]:
    return {"business": None, "city": None, "has_gstin": None, "has_udyam": None, "needs": []}


def is_abstain(labels: dict[str, Any]) -> bool:
    return (labels["business"] is None and labels["city"] is None and labels["has_gstin"] is None
            and labels["has_udyam"] is None and not labels["needs"])


def sort_needs(tags: list[str]) -> list[str]:
    order = {t: i for i, t in enumerate(L.NEED_LABELS)}
    return sorted(dict.fromkeys(tags), key=order.__getitem__)


def apply_chain(label: str | None, sites: int | None) -> str | None:
    """SPEC 7 chain rule: CHAIN_OF type with 2+ sites -> chain type. A non-canonical business with 3+ sites is
    filed as multi, the way the eval fixture's labelling rules file it."""
    if label is None or sites is None:
        return label
    if sites >= 2 and label in L.CHAIN_OF:
        return L.CHAIN_OF[label]
    if sites >= 3 and label in ("other:micro", "other:prof"):
        return "other:multi"
    return label


_STRIP_PUNCT = re.compile(r"[.,!?;:।॥\"“”]+")


def tidy(text: str) -> str:
    text = re.sub(r"\s+([,.!?;:।])", r"\1", " ".join(text.split()))
    return text.strip()


def typo(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    idx = [i for i, w in enumerate(words) if len(w) >= 5 and w.isascii() and w.isalpha()]
    if not idx:
        return text
    i = rng.choice(idx)
    w = words[i]
    p = rng.randrange(1, len(w) - 1)
    op = rng.choice(("swap", "drop", "dup"))
    if op == "swap":
        w = w[:p] + w[p + 1] + w[p] + w[p + 2:]
    elif op == "drop":
        w = w[:p] + w[p + 1:]
    else:
        w = w[:p] + w[p] + w[p:]
    words[i] = w
    return " ".join(words)


def augment(ld: LangData, text: str, rng: random.Random, *, greeting: float, filler: float) -> str:
    """Label-preserving noise: greeting prefix, ASR filler, case and punctuation dropping, light Latin typos."""
    if rng.random() < greeting:
        text = rng.choice(ld.greetings) + rng.choice((", ", " ", ". ", "! ")) + text
    if rng.random() < filler:
        f = rng.choice(ld.fillers)
        if "," in text and rng.random() < 0.5:
            head, tail = text.split(",", 1)
            text = f"{head}, {f}{tail}" if tail.startswith(" ") else f"{head}, {f} {tail}"
        else:
            text = f"{f} {text}"
    if ld.latin and rng.random() < 0.3:
        text = text.lower()
    if rng.random() < 0.2:
        text = _STRIP_PUNCT.sub(" ", text)
    if ld.latin and rng.random() < 0.12:
        text = typo(text, rng)
    return tidy(text)


# ---------------------------------------------------------------------------
# Generators. Each returns (text, labels) or None.
# ---------------------------------------------------------------------------
def render_frame(ld: LangData, tpl: str, rng: random.Random, split: str) -> tuple[str, dict[str, Any]]:
    fields = schema.fields_of(tpl)
    v: dict[str, str] = {}
    lab = empty_labels()
    sites = None
    if "bt" in fields:
        lab["business"], v["bt"] = ld.pick_bt(rng, split)
    if ("city" in fields or "city_name" in fields) and ld.towns and rng.random() < TOWN_SHARE:
        name, loc = rng.choice(ld.towns)  # a real town that is not a catalogue city: no city label
        if "city" in fields:
            v["city"] = loc
        if "city_name" in fields:
            v["city_name"] = name
    elif "city" in fields or "city_name" in fields:
        pool = ld.city_both if ("city" in fields and "city_name" in fields) else (
            list(ld.city_loc) if "city" in fields else list(ld.city_name))
        city = rng.choice(pool)
        lab["city"] = city
        if "city" in fields:
            v["city"] = rng.choice(ld.city_loc[city])
        if "city_name" in fields:
            v["city_name"] = rng.choice(ld.city_name[city])
    if "staff" in fields:
        v["staff"] = rng.choice(ld.mod.STAFF).format(n=ld.render_num(rng, rng.choice(STAFF_N)))
    if "sites" in fields:
        sites = rng.choice(SITES_N)
        v["sites"] = rng.choice(ld.mod.SITES).format(n=ld.render_num(rng, sites))
    if "budget" in fields:
        v["budget"] = rng.choice(ld.mod.BUDGET).format(n=ld.render_num(rng, rng.choice(BUDGET_N), budget=True))
    if "need" in fields or "need2" in fields:
        tags = rng.sample(ld.need_tags, 2)
        v["need"] = rng.choice(ld.mod.NEEDS[tags[0]])
        v["need2"] = rng.choice(ld.mod.NEEDS[tags[1]])
        lab["needs"] = sort_needs([t for t, k in zip(tags, ("need", "need2")) if k in fields])
    if "gst" in fields:
        lab["has_gstin"] = rng.random() < 0.5
        v["gst"] = rng.choice(ld.mod.GST_YES if lab["has_gstin"] else ld.mod.GST_NO)
    if "udyam" in fields:
        lab["has_udyam"] = rng.random() < 0.5
        v["udyam"] = rng.choice(ld.mod.UDYAM_YES if lab["has_udyam"] else ld.mod.UDYAM_NO)
    lab["business"] = apply_chain(lab["business"], sites)
    return tidy(tpl.format(**v)), lab


def gen_frame(ld: LangData, item: tuple[str, str, str], j: int, seed: int) -> tuple[str, dict[str, Any]]:
    fid, tpl, fam = item
    rng = rng_for(seed, ld.code, "frame", fid, j)
    text, lab = render_frame(ld, tpl, rng, split_of(fam))
    return augment(ld, text, rng, greeting=0.18, filler=0.12), lab


def gen_bare(ld: LangData, item: tuple[str, str, str], j: int, seed: int) -> tuple[str, dict[str, Any]]:
    bid, tpl, fam = item
    rng = rng_for(seed, ld.code, "bare", bid, j)
    text, lab = render_frame(ld, tpl, rng, split_of(fam))
    return augment(ld, text, rng, greeting=0.08, filler=0.1), lab


def gen_frame_distractor(ld: LangData, item: tuple[str, str, str], j: int, seed: int) -> tuple[str, dict] | None:
    fid, tpl, fam = item
    split = split_of(fam)
    pool = ld.dist_by_split[split]
    if not pool:
        return None
    rng = rng_for(seed, ld.code, "frame_distractor", fid, j)
    text, lab = render_frame(ld, tpl, rng, split)
    d = rng.choice(pool)
    text = f"{text} {d}" if rng.random() < 0.65 else f"{d} {text}"
    return augment(ld, tidy(text), rng, greeting=0.1, filler=0.1), lab


def gen_negative(ld: LangData, item: tuple[str, str], j: int, seed: int) -> tuple[str, dict[str, Any]]:
    s, fam = item
    if j == 0:
        return s, empty_labels()
    rng = rng_for(seed, ld.code, "negative", fam, j)
    pool = [x for x in ld.neg_by_split[split_of(fam)] if x != s]
    kind = j % 4
    if kind == 1 and pool:
        other = rng.choice(pool)
        s = f"{s} {other}" if rng.random() < 0.5 else f"{other} {s}"
    elif kind == 2 and pool and rng.random() < 0.5:
        s = f"{s} {rng.choice(pool)} {rng.choice(pool)}"
    return augment(ld, s, rng, greeting=0.25, filler=0.3), empty_labels()


def gen_distractor(ld: LangData, item: tuple[str, str], j: int, seed: int) -> tuple[str, dict[str, Any]]:
    s, fam = item
    if j == 0:
        return s, empty_labels()
    rng = rng_for(seed, ld.code, "distractor", fam, j)
    split = split_of(fam)
    negs = ld.neg_by_split[split]
    others = [x for x in ld.dist_by_split[split] if x != s]
    kind = j % 4
    if kind == 1 and negs:
        n = rng.choice(negs)
        s = f"{n} {s}" if rng.random() < 0.5 else f"{s} {n}"
    elif kind == 2 and others:
        s = f"{s} {rng.choice(others)}"
    return augment(ld, s, rng, greeting=0.2, filler=0.25), empty_labels()


GENERATORS = (  # (mix key, source name, items attribute, generator)
    ("frame", "frame", "frames", gen_frame),
    ("bare", "bare", "bare", gen_bare),
    ("frame_distractor", "distractor", "frames", gen_frame_distractor),
    ("negative", "negative", "negatives", gen_negative),
    ("distractor", "distractor", "distractors", gen_distractor),
)


class Collector:
    """Dedups (global, by normalised text), applies the leak guard, and counts what it dropped."""

    def __init__(self, guard: LeakGuard) -> None:
        self.guard = guard
        self.seen: set[str] = set()
        self.examples: list[dict[str, Any]] = []
        self.leak_drops: Counter[str] = Counter()
        self.dup_drops: Counter[str] = Counter()

    def add(self, tag: str, family: str, source: str, text: str, labels: dict[str, Any]) -> bool:
        key = leak_norm(text)
        if not key or key in self.seen:
            self.dup_drops[tag] += 1
            return False
        self.seen.add(key)  # a leaked text stays "seen" so later attempts do not count it again
        if self.guard.hit(text):
            self.leak_drops[tag] += 1
            return False
        self.examples.append({"lang": tag, "family": family, "split": split_of(family), "source": source,
                              "text": text, "labels": labels})
        return True


def generate_lang(ld: LangData, col: Collector, target: int, seed: int) -> dict[str, int]:
    made: dict[str, int] = {}
    for key, source, attr, fn in GENERATORS:
        items = getattr(ld, attr)
        if not items:
            made[key] = 0
            continue
        per_item = max(1, math.ceil(target * MIX[key] / len(items)))
        n = 0
        for item in items:
            family = item[-1]
            got = 0
            for j in range(per_item * ATTEMPTS):
                if got >= per_item:
                    break
                try:
                    res = fn(ld, item, j, seed)
                except (KeyError, IndexError, ValueError) as exc:  # only reachable with --allow-invalid
                    print(f"  ! {ld.code} {key} {family}: {type(exc).__name__}: {exc}", file=sys.stderr)
                    break
                if res is None:
                    break
                if col.add(ld.tag, family, source, res[0], res[1]):
                    got += 1
            n += got
        made[key] = n
    made["cover"] = cover_phrases(ld, col, seed)
    made["abstain_topup"] = top_up_abstention(ld, col, seed)
    return made


def top_up_abstention(ld: LangData, col: Collector, seed: int) -> int:
    """More augmented negative / distractor variants (same families, so splits are unchanged) until at least
    ABSTAIN_FLOOR of this language's examples are pure abstention. Returns examples added."""
    mine = [e for e in col.examples if e["lang"] == ld.tag]
    total, abst = len(mine), sum(1 for e in mine if is_abstain(e["labels"]))
    items = [(gen_negative, it) for it in ld.negatives] + [(gen_distractor, it) for it in ld.distractors]
    if not items:
        return 0
    added = 0
    for j in range(1000, 1000 + 64):  # variant indexes well past the ones generate_lang used
        for fn, item in items:
            if abst >= ABSTAIN_FLOOR * total:
                return added
            text, lab = fn(ld, item, j, seed)
            if col.add(ld.tag, item[-1], "negative" if fn is gen_negative else "distractor", text, lab):
                abst += 1
                total += 1
                added += 1
    return added


def cover_phrases(ld: LangData, col: Collector, seed: int) -> int:
    """Top up business phrases that are rare in training.

    pick_bt draws a label first and a phrase second, so a label with many phrases (other:micro has ~40) leaves
    some phrases with no training example at all, and the model then meets a word only inside another phrase's
    context ("tyre shop" only in "chain of tyre shops" -> a staff count next to a tyre shop read as a chain).
    Each trainable phrase gets at least MIN_PHRASE_TRAIN training examples, rendered through training-split frames
    and bare templates, so no family changes split. Held-out phrases stay test-only. Returns examples added."""
    items = sorted(it for it in (*ld.frames, *ld.bare)
                   if "bt" in schema.fields_of(it[1]) and split_of(it[2]) == "train")
    if not items:
        return 0
    train_texts = [leak_norm(e["text"]) for e in col.examples if e["lang"] == ld.tag and e["split"] == "train"]
    added = 0
    for label in ld.bt_labels:
        for phrase in ld.bt_seen[label]:
            key = leak_norm(phrase)
            if not key:
                continue
            have = sum(1 for t in train_texts if key in t)
            for k in range(MIN_PHRASE_TRAIN * ATTEMPTS * 2):
                if have >= MIN_PHRASE_TRAIN:
                    break
                rng = rng_for(seed, ld.code, "cover", label, phrase, k)
                _, tpl, fam = rng.choice(items)
                ld.force_bt = (label, phrase)
                try:
                    text, lab = render_frame(ld, tpl, rng, "train")
                finally:
                    ld.force_bt = None
                text = augment(ld, text, rng, greeting=0.1, filler=0.1)
                norm = leak_norm(text)
                if col.add(ld.tag, fam, "bare" if fam.split("/")[-2] == "b" else "frame", text, lab):
                    added += 1
                    train_texts.append(norm)
                    have += key in norm  # a typo can garble the phrase: then it does not count as covered
    return added


# ---------------------------------------------------------------------------
# Distillation (teacher paraphrases)
# ---------------------------------------------------------------------------
class Teacher(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, messages: list[dict[str, str]], json_schema: dict,
                      timeout: float | None = None) -> dict[str, Any]: ...


PARAPHRASE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"variants": {"type": "array", "items": {"type": "string"}}},
    "required": ["variants"],
    "additionalProperties": False,
}


def paraphrase_system(code: str) -> str:
    return (
        "You rewrite chat messages that Indian small-business owners send to a telecom advisor. "
        f"Write exactly 3 colloquial variants of the user's message in {LANG_NAME.get(code, code)}, the way real "
        "owners type or speak on a phone: vary word order, wording and tone, use everyday code-mixing where people "
        "really do. Keep EVERY fact: the same business, city, numbers, needs and GST/Udyam status. Add nothing new, "
        "drop nothing, never add names, phone numbers or addresses. If the message states no business facts, keep "
        'it that way. Reply with JSON only: {"variants": ["...", "...", "..."]}.'
    )


def make_teacher(name: str) -> Teacher:
    """GeminiProvider / AnthropicProvider; a clear SystemExit when the key is missing."""
    if name == "gemini":
        from app.advisor.llm.gemini import GeminiProvider

        p = GeminiProvider()
        if not p.api_key:
            raise SystemExit("--distill --teacher gemini needs GEMINI_API_KEY (or UDYAM_GEMINI_API_KEY) in the "
                             "environment; none is set.")
        return p  # type: ignore[return-value]
    if name == "anthropic":
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise SystemExit("--distill --teacher anthropic needs ANTHROPIC_API_KEY in the environment; none is set.")
        from app.advisor.llm.anthropic_api import AnthropicProvider

        return AnthropicProvider()  # type: ignore[return-value]
    raise SystemExit(f"unknown teacher {name!r} (use gemini or anthropic)")


class CachedTeacher:
    """complete_json with an on-disk cache keyed by sha256 of (teacher, model, system, messages, schema)."""

    def __init__(self, teacher: Teacher, cache_dir: Path) -> None:
        self.teacher = teacher
        self.cache_dir = cache_dir
        self.hits = self.calls = self.errors = 0

    def ask(self, system: str, user: str, json_schema: dict) -> dict[str, Any] | None:
        req = {"teacher": getattr(self.teacher, "name", "?"), "model": getattr(self.teacher, "model", "?"),
               "system": system, "messages": [{"role": "user", "content": user}], "schema": json_schema}
        key = _sha(json.dumps(req, ensure_ascii=False, sort_keys=True))
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            try:
                self.hits += 1
                return json.loads(path.read_text(encoding="utf-8"))["response"]
            except (ValueError, KeyError):
                self.hits -= 1
        self.calls += 1
        try:
            resp = self.teacher.complete_json(system, req["messages"], json_schema)
        except Exception as exc:  # LLMError, network, quota: skip this seed, do not cache
            self.errors += 1
            print(f"  ! teacher error: {type(exc).__name__}: {str(exc)[:120]}", file=sys.stderr)
            return None
        if not isinstance(resp, dict):
            self.errors += 1
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"request": req, "response": resp}, ensure_ascii=False, sort_keys=True),
                        encoding="utf-8")
        return resp


def _map_business(bt: str | None, sites: int | None) -> str | None:
    """Teacher's English business description -> our label (canonical, else other:<segment>), chain rule applied."""
    if not bt:
        return None
    low = bt.strip().lower()
    canon = {b.lower(): b for b in L.BT_CANONICAL}
    label = canon.get(low)
    if label is None:
        guess = nlu.business_type_of(nlu.normalize(bt))
        if guess in L.BT_CANONICAL:
            label = guess
    if label is None:
        d = seg.classify_detail(bt)
        label = d["business_type"] if d["business_type"] in L.BT_CANONICAL else f"other:{d['segment']}"
    return apply_chain(label, sites)


def teacher_labels(raw: dict[str, Any] | None, text: str) -> tuple[dict[str, Any] | None, str]:
    """Teacher extraction -> our label dict, or (None, reason). Same sanitising + evidence guards as nlu.merge;
    a variant whose GST/Udyam claim the guard has to remove is rejected (the teacher read a status the text does
    not support)."""
    if not isinstance(raw, dict):
        return None, "bad_response"
    clean = nlu.sanitize_llm(raw)
    if "has_gstin" in clean and not nlu._GST_EVIDENCE.search(text):
        return None, "guard"
    if "has_udyam" in clean and not nlu._UDYAM_EVIDENCE.search(text):
        return None, "guard"
    city = clean.get("city")
    lab = {
        "business": _map_business(clean.get("business_type"), clean.get("num_sites")),
        "city": (city if city in L.CITY_KNOWN else f"?{city}") if city else None,
        "has_gstin": clean.get("has_gstin"),
        "has_udyam": clean.get("has_udyam"),
        "needs": sort_needs(clean.get("needs", [])),
    }
    return lab, "ok"


def distill(examples: list[dict[str, Any]], teacher: Teacher, *, n_per_lang: int, seed: int, cache_dir: Path,
            col: Collector) -> dict[str, Any]:
    """Paraphrase sampled seeds, keep variants whose teacher labels equal the seed labels. Adds to ``col``."""
    ct = CachedTeacher(teacher, cache_dir)
    stats: Counter[str] = Counter()
    by_lang: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ex in examples:
        if ex["source"] != "distill":
            by_lang[ex["lang"]].append(ex)
    for tag in sorted(by_lang):
        code = code_of(tag)
        seeds = sorted(by_lang[tag], key=lambda e: _sha(f"{seed}\x1fdistill\x1f{e['text']}"))[:n_per_lang]
        system = paraphrase_system(code)
        for ex in seeds:
            stats["seeds"] += 1
            resp = ct.ask(system, ex["text"], PARAPHRASE_SCHEMA)
            variants = resp.get("variants") if isinstance(resp, dict) else None
            if not isinstance(variants, list):
                stats["bad_paraphrase"] += 1
                continue
            for var in variants[:3]:
                if not isinstance(var, str) or not var.strip() or len(var) > 400:
                    stats["bad_variant"] += 1
                    continue
                var = tidy(var)
                stats["variants"] += 1
                raw = ct.ask(nlu.LLM_EXTRACT_SYSTEM, var, nlu.LLM_EXTRACT_SCHEMA)
                lab, why = teacher_labels(raw, var)
                if lab is None:
                    stats[f"dropped_{why}"] += 1
                    continue
                if lab != ex["labels"]:
                    stats["dropped_mismatch"] += 1
                    continue
                if col.add(tag, ex["family"], "distill", var, dict(ex["labels"], needs=list(ex["labels"]["needs"]))):
                    stats["kept"] += 1
                else:
                    stats["dropped_dup_or_leak"] += 1
    return {**dict(sorted(stats.items())), "cache_hits": ct.hits, "teacher_calls": ct.calls,
            "teacher_errors": ct.errors, "teacher": getattr(teacher, "name", "?"),
            "model": getattr(teacher, "model", "?")}


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def load_modules(codes: list[str], allow_invalid: bool) -> tuple[list[ModuleType], dict[str, dict[str, Any]]]:
    mods: list[ModuleType] = []
    report: dict[str, dict[str, Any]] = {}
    for code in codes:
        try:
            mod = schema.load(code)
        except ModuleNotFoundError as exc:
            if exc.name == f"scripts.nlu_data.lang_{code}":
                report[code] = {"status": "skipped", "note": "module not written yet"}
                print(f"  - lang_{code}: not present, skipped", file=sys.stderr)
                continue
            report[code] = {"status": "refused", "note": f"import failed: {exc}"}
            print(f"  ! lang_{code}: import failed ({exc}), refused", file=sys.stderr)
            continue
        except Exception as exc:  # a module half-written by another agent
            report[code] = {"status": "refused", "note": f"import failed: {type(exc).__name__}: {exc}"}
            print(f"  ! lang_{code}: import failed ({type(exc).__name__}: {exc}), refused", file=sys.stderr)
            continue
        errors = schema.validate(mod)
        if errors and not allow_invalid:
            report[code] = {"status": "refused", "note": f"{len(errors)} validation errors", "errors": errors[:20]}
            print(f"  ! lang_{code}: invalid ({len(errors)} errors, first: {errors[0]}), refused "
                  "(pass --allow-invalid to use it anyway)", file=sys.stderr)
            continue
        report[code] = {"status": "used_invalid" if errors else "used", "tag": lang_tag(code)}
        if errors:
            report[code]["errors"] = errors[:20]
        mods.append(mod)
    return mods, report


def _hist(examples: list[dict[str, Any]]) -> dict[str, Any]:
    h: dict[str, Counter] = {k: Counter() for k in ("business", "city", "has_gstin", "has_udyam", "needs")}
    for ex in examples:
        lab = ex["labels"]
        h["business"][lab["business"] or "null"] += 1
        h["city"][lab["city"] or "null"] += 1
        h["has_gstin"][json.dumps(lab["has_gstin"])] += 1
        h["has_udyam"][json.dumps(lab["has_udyam"])] += 1
        for t in lab["needs"] or ["(none)"]:
            h["needs"][t] += 1
    return {k: dict(sorted(v.items())) for k, v in h.items()}


def _display_path(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(BACKEND))
    except ValueError:
        return str(p)


def build(out: Path, *, seed: int = 13, langs: list[str] | None = None, target_per_lang: int = 2500,
          fixture: Path = DEFAULT_FIXTURE, allow_invalid: bool = False, teacher: Teacher | None = None,
          distill_n: int = 0) -> dict[str, Any]:
    out = out if out.is_absolute() else BACKEND / out
    fixture_abs = fixture if fixture.is_absolute() else BACKEND / fixture
    codes = [code_of(c) for c in (langs or list(schema.LANG_CODES))]
    codes = [c for c in schema.LANG_CODES if c in codes] + [c for c in codes if c not in schema.LANG_CODES]
    mods, mod_report = load_modules(codes, allow_invalid)
    if not mods:
        raise SystemExit("no usable content module (see messages above)")

    fx_texts, fx_status = load_fixture_texts(fixture_abs)
    guard = LeakGuard(fx_texts)
    col = Collector(guard)
    made: dict[str, dict[str, int]] = {}
    holdout: dict[str, dict[str, int]] = {}
    for mod in mods:
        try:
            ld = LangData(mod)
        except Exception as exc:  # only reachable with --allow-invalid
            mod_report[mod.LANG] = {"status": "refused", "note": f"unusable: {type(exc).__name__}: {exc}"}
            continue
        made[ld.tag] = generate_lang(ld, col, target_per_lang, seed)
        holdout[ld.tag] = ld.holdout_stats()

    distill_stats = None
    if teacher is not None and distill_n > 0:
        distill_stats = distill(col.examples, teacher, n_per_lang=distill_n, seed=seed,
                                cache_dir=out / "teacher_cache", col=col)

    # Ids per language in generation order, then a seeded shuffle inside each split.
    per_lang: Counter[str] = Counter()
    for ex in col.examples:
        per_lang[ex["lang"]] += 1
        ex["id"] = f"{ex['lang']}-{per_lang[ex['lang']]:06d}"
    splits: dict[str, list[dict[str, Any]]] = {s: [e for e in col.examples if e["split"] == s] for s in SPLITS}
    for s in SPLITS:
        rng_for(seed, "shuffle", s).shuffle(splits[s])

    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, Any] = {}
    for s in SPLITS:
        body = "".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n" for e in splits[s]).encode("utf-8")
        (out / f"{s}.jsonl").write_bytes(body)
        files[f"{s}.jsonl"] = {"sha256": hashlib.sha256(body).hexdigest(), "lines": len(splits[s])}

    counts: dict[str, dict[str, dict[str, int]]] = {}
    for s in SPLITS:
        c: dict[str, Counter] = defaultdict(Counter)
        for e in splits[s]:
            c[e["lang"]][e["source"]] += 1
        counts[s] = {lang: dict(sorted(v.items())) for lang, v in sorted(c.items())}
    total = len(col.examples)
    abst = [e for e in col.examples if is_abstain(e["labels"])]
    by_lang_total = Counter(e["lang"] for e in col.examples)
    by_lang_abst = Counter(e["lang"] for e in abst)
    families = {s: len({e["family"] for e in splits[s]}) for s in SPLITS}
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "target_per_lang": target_per_lang,
        "mix": MIX,
        "label_spec_hash": L.label_spec_hash(),
        "modules": dict(sorted(mod_report.items())),
        "fixture": {"path": _display_path(fixture_abs), "status": fx_status, "texts": len(guard)},
        "totals": {"all": total, **{s: len(splits[s]) for s in SPLITS}},
        "by_lang": dict(sorted(by_lang_total.items())),
        "families": families,
        "counts": counts,
        "generated_per_lang": dict(sorted(made.items())),
        "abstain": {"count": len(abst), "share": round(len(abst) / total, 4) if total else 0.0,
                    "by_lang": {k: round(by_lang_abst[k] / v, 4) for k, v in sorted(by_lang_total.items())}},
        "leak_drops": {"total": sum(col.leak_drops.values()), "by_lang": dict(sorted(col.leak_drops.items())),
                       "threshold_jaccard": LEAK_JACCARD},
        "dup_drops": {"total": sum(col.dup_drops.values()), "by_lang": dict(sorted(col.dup_drops.items()))},
        "lexical_holdout": {"pct": HOLDOUT_PCT, "by_lang": dict(sorted(holdout.items()))},
        "label_histograms": {"all": _hist(col.examples), **{s: _hist(splits[s]) for s in SPLITS}},
        "distill": distill_stats,
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=1) + "\n",
                                       encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--langs", nargs="+", default=None, help=f"subset of {' '.join(schema.LANG_CODES)}")
    ap.add_argument("--target-per-lang", type=int, default=2500)
    ap.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    ap.add_argument("--distill", action="store_true")
    ap.add_argument("--teacher", choices=("gemini", "anthropic"), default="gemini")
    ap.add_argument("--distill-n", type=int, default=150, help="seed examples paraphrased per language")
    ap.add_argument("--allow-invalid", action="store_true")
    a = ap.parse_args(argv)
    teacher = make_teacher(a.teacher) if a.distill else None  # fail fast without a key
    m = build(a.out, seed=a.seed, langs=a.langs, target_per_lang=a.target_per_lang, fixture=a.fixture,
              allow_invalid=a.allow_invalid, teacher=teacher, distill_n=a.distill_n if a.distill else 0)
    used = [k for k, v in m["modules"].items() if v["status"].startswith("used")]
    print(f"wrote {m['totals']['all']} examples ({', '.join(f'{s} {m['totals'][s]}' for s in SPLITS)}) "
          f"for {len(used)} languages: {' '.join(used)}")
    print(f"abstain share {m['abstain']['share']:.3f}; leak drops {m['leak_drops']['total']} "
          f"(fixture {m['fixture']['status']}, {m['fixture']['texts']} texts); dup drops {m['dup_drops']['total']}")
    for k, v in m["modules"].items():
        if not v["status"].startswith("used"):
            print(f"  {k}: {v['status']} ({v['note']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
