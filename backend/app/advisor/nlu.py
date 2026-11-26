"""Deterministic multilingual slot extractor. OWNERSHIP: advisor agent.

Runs before (and wins over) any LLM extraction for numbers, cities and
yes/no answers. Handles ASCII + 8 Indic digit sets, number words (English,
Hinglish, native), "3k" / "3 hazaar" multipliers, unit patterns
("5 staff", "3 dukaan", "4 कैमरे"), GSTIN/Udyam yes/no in 10 languages,
native-script city aliases, business-type keywords (via catalogue.segments)
and need tags.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.catalogue import segments as seg

NEED_TAGS: tuple[str, ...] = (
    "upi_pos", "cctv", "whatsapp", "email", "backup", "wifi_guest", "failover", "calling", "tollfree",
    "sms", "website", "fleet", "iot", "security", "firewall", "static_ip", "multi_site_network",
    "high_speed", "dedicated_line", "mobile",
)

# ---------------------------------------------------------------------------
# Digits + numbers
# ---------------------------------------------------------------------------
_DIGIT_BLOCKS = (0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66, 0x0BE6, 0x0C66, 0x0CE6, 0x0D66)
_DIGIT_MAP = {base + i: str(i) for base in _DIGIT_BLOCKS for i in range(10)}

NUMBER_WORDS: dict[str, int] = {
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30,
    "forty": 40, "fifty": 50, "hundred": 100, "a dozen": 12, "dozen": 12, "a couple of": 2, "couple of": 2,
    "single": 1,
    # Hinglish (romanised Hindi)
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "panchh": 5,
    "chhe": 6, "chhah": 6, "chah": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "aat": 8, "nau": 9,
    "das": 10, "dus": 10, "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15, "bees": 20, "pachees": 25,
    "pachchis": 25, "tees": 30, "chalis": 40, "pachas": 50, "pachaas": 50, "sau": 100,
    # Devanagari (hi/mr)
    "एक": 1, "दो": 2, "दोन": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "पाच": 5, "छह": 6, "छः": 6, "सहा": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "नऊ": 9, "दस": 10, "दहा": 10, "बारह": 12, "बारा": 12, "पंद्रह": 15,
    "बीस": 20, "वीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "सौ": 100,
    # Tamil
    "ஒன்று": 1, "ஒரு": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6, "ஏழு": 7,
    "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10, "இருபது": 20,
    # Bengali
    "এক": 1, "দুই": 2, "দু": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9,
    "দশ": 10, "বারো": 12, "কুড়ি": 20,
    # Gujarati
    "બે": 2, "ત્રણ": 3, "ચાર": 4, "પાંચ": 5, "છ": 6, "સાત": 7, "આઠ": 8, "દસ": 10, "વીસ": 20,
    # Gurmukhi
    "ਦੋ": 2, "ਤਿੰਨ": 3, "ਚਾਰ": 4, "ਪੰਜ": 5, "ਛੇ": 6, "ਸੱਤ": 7, "ਅੱਠ": 8, "ਦਸ": 10, "ਵੀਹ": 20,
    # Telugu
    "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "పది": 10, "ఇరవై": 20,
    # Kannada
    "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5, "ಆರು": 6, "ಹತ್ತು": 10, "ಇಪ್ಪತ್ತು": 20,
    # Malayalam
    "രണ്ട്": 2, "മൂന്ന്": 3, "നാല്": 4, "അഞ്ച്": 5, "ആറ്": 6, "പത്ത്": 10, "ഇരുപത്": 20,
}

NUMBER_WORDS = {unicodedata.normalize("NFC", k): v for k, v in NUMBER_WORDS.items()}

_THOUSAND = ("thousand", "hazaar", "hazar", "hajar", "hazzar", "हज़ार", "हजार", "ஆயிரம்", "হাজার", "હજાર",
             "వేలు", "వేల", "ಸಾವಿರ", "ਹਜ਼ਾਰ", "ਹਜਾਰ", "ആയിരം")
_LAKH = ("lakh", "lac", "लाख", "லட்சம்", "লাখ", "લાખ", "లక్ష", "ಲಕ್ಷ", "ਲੱਖ", "ലക്ഷം")


def _is_latin(s: str) -> bool:
    return all(ord(c) < 0x0900 for c in s)


def _alt(words: list[str] | tuple[str, ...]) -> str:
    """Regex alternation; Latin words get word boundaries, Indic words don't."""
    parts = []
    for w in sorted({unicodedata.normalize("NFC", x).lower() for x in words}, key=len, reverse=True):
        e = re.escape(w).replace(r"\ ", r"\s+")
        parts.append(rf"(?<![a-z]){e}(?![a-z])" if _is_latin(w) else e)
    return "(?:" + "|".join(parts) + ")"


_NUMW_RE = _alt(list(NUMBER_WORDS))
NUM = rf"(?P<n>\d+(?:\.\d+)?|{_NUMW_RE})"


def normalize(text: str) -> str:
    """NFC, lowercase, native digits -> ASCII, '3,000' -> '3000', '3k'/'3 hazaar' -> 3000."""
    t = unicodedata.normalize("NFC", text or "").translate(_DIGIT_MAP).lower()
    t = t.replace("₹", " rs ").replace("’", "'").replace("–", "-")
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", t)
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", t)

    def _mult(m: re.Match, k: int) -> str:
        return str(int(round(float(m.group(1)) * k)))

    t = re.sub(r"(\d+(?:\.\d+)?)\s*k\b", lambda m: _mult(m, 1000), t)
    t = re.sub(rf"(\d+(?:\.\d+)?)\s*{_alt(_THOUSAND)}", lambda m: _mult(m, 1000), t)
    t = re.sub(rf"(\d+(?:\.\d+)?)\s*{_alt(_LAKH)}", lambda m: _mult(m, 100000), t)
    return re.sub(r"[ \t]+", " ", t).strip()


def to_int(token: str | None) -> int | None:
    if token is None:
        return None
    tok = re.sub(r"\s+", " ", token.strip().lower())
    if re.fullmatch(r"\d+(?:\.\d+)?", tok):
        return int(float(tok))
    return NUMBER_WORDS.get(tok)


# ---------------------------------------------------------------------------
# Language detection (script based)
# ---------------------------------------------------------------------------
_SCRIPTS = (
    ("hi", 0x0900, 0x097F), ("bn", 0x0980, 0x09FF), ("pa", 0x0A00, 0x0A7F), ("gu", 0x0A80, 0x0AFF),
    ("ta", 0x0B80, 0x0BFF), ("te", 0x0C00, 0x0C7F), ("kn", 0x0C80, 0x0CFF), ("ml", 0x0D00, 0x0D7F),
)
_MARATHI_MARKERS = ("आहे", "आहेत", "आम्ही", "आमच", "माझ", "मध्ये", "नाही", "पाहिजे", "हवं", "हवे", "करतो",
                    "आमचा", "आमची", "दुकाने", "लोक आहेत")
_HINGLISH = ("hai", "hain", "nahi", "nahin", "mera", "meri", "hamara", "hamari", "humara", "chahiye",
             "dukaan", "dukan", "kitna", "kya", "aur", "log", "wala", "wali", "karta", "karte", "mujhe")


def detect_language(text: str | None) -> str | None:
    """Return a language code for Indic-script text, 'en' for Latin text, None if empty."""
    if not text or not text.strip():
        return None
    counts: dict[str, int] = {}
    latin = 0
    for ch in text:
        o = ord(ch)
        if ch.isascii() and ch.isalpha():
            latin += 1
            continue
        for code, lo, hi in _SCRIPTS:
            if lo <= o <= hi:
                counts[code] = counts.get(code, 0) + 1
                break
    if counts:
        code = max(counts, key=lambda k: counts[k])
        if counts[code] >= max(2, latin // 3):
            if code == "hi" and any(m in text for m in _MARATHI_MARKERS):
                return "mr"
            return code
    return "en" if latin else None


def is_hinglish(text: str | None) -> bool:
    t = normalize(text or "")
    return sum(1 for w in _HINGLISH if re.search(rf"\b{w}\b", t)) >= 2


# ---------------------------------------------------------------------------
# Cities: native-script / colloquial aliases for every dataset city
# ---------------------------------------------------------------------------
CITY_ALIASES_EXTRA: dict[str, str] = {
    # Devanagari (hi/mr)
    "अहमदाबाद": "Ahmedabad", "बेंगलुरू": "Bengaluru", "बंगलौर": "Bengaluru", "बंगलुरु": "Bengaluru",
    "चेन्नै": "Chennai", "मद्रास": "Chennai", "देहली": "Delhi", "दिल्ली": "Delhi", "कलकत्ता": "Kolkata",
    "मुंबई": "Mumbai", "बम्बई": "Mumbai", "बंबई": "Mumbai", "पुणे": "Pune", "पूना": "Pune",
    "हैदराबाद": "Hyderabad", "भोपाल": "Bhopal", "कोयंबटूर": "Coimbatore", "कोयम्बटूर": "Coimbatore",
    "इंदौर": "Indore", "इन्दौर": "Indore", "इंदूर": "Indore", "जयपुर": "Jaipur", "कोच्चि": "Kochi",
    "कोचीन": "Kochi", "लखनऊ": "Lucknow", "लुधियाना": "Ludhiana", "मैसूर": "Mysuru", "मैसूरु": "Mysuru",
    "नागपुर": "Nagpur", "नागपूर": "Nagpur", "नाशिक": "Nashik", "नासिक": "Nashik", "पटना": "Patna",
    "सूरत": "Surat", "वडोदरा": "Vadodara", "बड़ौदा": "Vadodara", "विशाखापत्तनम": "Visakhapatnam",
    "विशाखापट्टणम": "Visakhapatnam", "विजाग": "Visakhapatnam",
    # Tamil
    "அகமதாபாத்": "Ahmedabad", "பெங்களூரு": "Bengaluru", "பெங்களூர்": "Bengaluru", "சென்னை": "Chennai",
    "டெல்லி": "Delhi", "தில்லி": "Delhi", "ஹைதராபாத்": "Hyderabad", "கொல்கத்தா": "Kolkata",
    "மும்பை": "Mumbai", "புனே": "Pune", "கோயம்புத்தூர்": "Coimbatore", "கோவை": "Coimbatore",
    "கொச்சி": "Kochi", "மைசூர்": "Mysuru", "இந்தூர்": "Indore", "ஜெய்ப்பூர்": "Jaipur",
    "விசாகப்பட்டினம்": "Visakhapatnam", "சூரத்": "Surat", "லக்னோ": "Lucknow", "பாட்னா": "Patna",
    # Bengali
    "কলকাতা": "Kolkata", "কলিকাতা": "Kolkata", "দিল্লি": "Delhi", "মুম্বাই": "Mumbai", "চেন্নাই": "Chennai",
    "বেঙ্গালুরু": "Bengaluru", "হায়দরাবাদ": "Hyderabad", "পুনে": "Pune", "আহমেদাবাদ": "Ahmedabad",
    "পাটনা": "Patna", "লখনউ": "Lucknow", "জয়পুর": "Jaipur", "ইন্দোর": "Indore", "সুরাট": "Surat",
    # Gujarati
    "અમદાવાદ": "Ahmedabad", "સુરત": "Surat", "વડોદરા": "Vadodara", "બરોડા": "Vadodara", "મુંબઈ": "Mumbai",
    "દિલ્હી": "Delhi", "પુણે": "Pune", "ઇન્દોર": "Indore", "જયપુર": "Jaipur", "બેંગલુરુ": "Bengaluru",
    "નાશિક": "Nashik",
    # Gurmukhi
    "ਲੁਧਿਆਣਾ": "Ludhiana", "ਦਿੱਲੀ": "Delhi", "ਮੁੰਬਈ": "Mumbai", "ਜੈਪੁਰ": "Jaipur", "ਪਟਨਾ": "Patna",
    "ਲਖਨਊ": "Lucknow", "ਬੰਗਲੌਰ": "Bengaluru", "ਪੁਣੇ": "Pune",
    # Telugu
    "హైదరాబాద్": "Hyderabad", "విశాఖపట్నం": "Visakhapatnam", "విశాఖ": "Visakhapatnam", "వైజాగ్": "Visakhapatnam",
    "చెన్నై": "Chennai", "బెంగళూరు": "Bengaluru", "ముంబై": "Mumbai", "ఢిల్లీ": "Delhi", "పూణే": "Pune",
    "కోల్‌కతా": "Kolkata", "కోయంబత్తూరు": "Coimbatore", "నాగ్‌పూర్": "Nagpur",
    # Kannada
    "ಬೆಂಗಳೂರು": "Bengaluru", "ಮೈಸೂರು": "Mysuru", "ಚೆನ್ನೈ": "Chennai", "ಹೈದರಾಬಾದ್": "Hyderabad",
    "ಮುಂಬೈ": "Mumbai", "ದೆಹಲಿ": "Delhi", "ಪುಣೆ": "Pune", "ಕೊಚ್ಚಿ": "Kochi",
    # Malayalam
    "കൊച്ചി": "Kochi", "എറണാകുളം": "Kochi", "കൊച്ചിൻ": "Kochi", "ചെന്നൈ": "Chennai", "ബെംഗളൂരു": "Bengaluru",
    "ബാംഗ്ലൂർ": "Bengaluru", "മുംബൈ": "Mumbai", "ഡൽഹി": "Delhi", "കോയമ്പത്തൂർ": "Coimbatore",
    "മൈസൂർ": "Mysuru", "ഹൈദരാബാദ്": "Hyderabad",
    # colloquial Latin
    "indaur": "Indore", "lucknow city": "Lucknow", "ludhiyana": "Ludhiana", "jaipur city": "Jaipur",
    "banglore": "Bengaluru", "bengalore": "Bengaluru", "hyd": "Hyderabad", "kolkatta": "Kolkata",
    "ahmadabad": "Ahmedabad", "vishakapatnam": "Visakhapatnam", "visakhapatanam": "Visakhapatnam",
    "coimbtore": "Coimbatore", "mysuru city": "Mysuru", "पुण्यात": "Pune", "पुण्याला": "Pune", "पुण्यामध्ये": "Pune",
    "नागपूरमध्ये": "Nagpur", "नाशिकमध्ये": "Nashik", "मुंबईत": "Mumbai",
}


def _stem_aliases() -> dict[str, str]:
    out: dict[str, str] = {}
    allc = {**seg.CITY_ALIASES, **CITY_ALIASES_EXTRA}
    for alias, name in allc.items():
        a = unicodedata.normalize("NFC", alias).lower()
        out[a] = name
        if not _is_latin(a) and len(a) >= 4:
            stem = a
            while stem and unicodedata.category(stem[-1]) in ("Mn", "Mc"):
                stem = stem[:-1]
            if len(stem) >= 3 and stem != a:
                out.setdefault(stem, name)
    return out


_STEMS: dict[str, str] = {}
_NOT_CITY = {"india", "my", "our", "the", "a", "an", "business", "shop", "office", "town", "city", "market"}


def find_city(text: str) -> dict | None:
    hit = _find_city_known(text)
    if hit:
        return hit
    m = re.search(r"\b(?:in|at|from|near)\s+([A-Z][a-z]{2,}(?:\s[A-Z][a-z]{2,})?)\b", text or "")
    if m and m.group(1).split()[0].lower() not in _NOT_CITY:
        name = m.group(1)
        return {"city": name, "tier": None, "state": None, "in_dataset": False}
    return None


def _find_city_known(text: str) -> dict | None:
    """-> {city, tier, state, in_dataset} for the longest known city mention."""
    t = normalize(text)
    best: tuple[int, str] | None = None
    if not _STEMS:
        _STEMS.update(_stem_aliases())
    for alias, name in _STEMS.items():
        if _contains(t, alias) and (best is None or len(alias) > best[0]):
            best = (len(alias), name)
    found = None
    try:
        found = seg.find_city_in_text(t)
    except Exception:  # pragma: no cover - defensive
        found = None
    if best and (found is None or found.get("city") != best[1]):
        # prefer the longer match between our alias and the catalogue's own
        hit = seg.lookup_city(best[1])
        if hit and (found is None or best[0] >= len(found.get("city", ""))):
            return hit
    return found


def _contains(text: str, kw: str) -> bool:
    if _is_latin(kw):
        return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text) is not None
    return kw in text


# ---------------------------------------------------------------------------
# Unit patterns
# ---------------------------------------------------------------------------
_U_EMP = ("employees", "employee", "staff members", "staff", "people", "persons", "person", "workers", "worker",
          "members", "team members", "log", "logon", "logo", "aadmi", "bande", "karmachari", "naukar",
          "doctors", "teachers", "accountants", "lawyers",
          "कर्मचारी", "लोग", "लोक", "स्टाफ", "आदमी", "माणसे", "जण", "ஊழியர்கள்", "ஊழியர்", "பணியாளர்கள்", "பேர்",
          "কর্মী", "কর্মচারী", "জন", "লোক", "કર્મચારી", "કર્મચારીઓ", "લોકો", "માણસ", "ఉద్యోగులు", "మంది",
          "సిబ్బంది", "ಉದ್ಯೋಗಿಗಳು", "ಉದ್ಯೋಗಿ", "ನೌಕರರು", "ಜನ", "ਮੁਲਾਜ਼ਮ", "ਕਰਮਚਾਰੀ", "ਲੋਕ", "ਬੰਦੇ",
          "ജീവനക്കാർ", "പേർ", "ജോലിക്കാർ", "engineers", "developers", "karigar", "kaarigar", "workers",
          "कारीगर", "कामगार", "मज़दूर", "मजदूर", "ਕਾਮੇ", "ਕਾਰੀਗਰ", "ਸਟਾਫ", "ਸਟਾਫ਼", "કામદારો", "કામદાર", "સ્ટાફ",
          "ಸಿಬ್ಬಂದಿ", "ಸ್ಟಾಫ್", "ಕಾರ್ಮಿಕರು", "తొഴിലാളികൾ", "തൊഴിലാളികൾ", "സ്റ്റാഫ്", "தொழிலாளர்கள்", "ஸ்டாஃப்",
          "শ্রমিক", "স্টাফ", "కార్మికులు", "స్టాఫ్", "उद्योगी")
_U_SITE = ("sites", "site", "branches", "branch", "outlets", "outlet", "locations", "location", "stores",
           "shops", "clinics", "offices", "centres", "centers", "factories", "warehouses", "godowns", "showrooms",
           "dukaan", "dukaane", "dukane", "dukan", "dukanein", "shakha",
           "दुकानें", "दुकाने", "दुकान", "शाखाएं", "शाखाएँ", "शाखा", "ब्रांच", "आउटलेट", "கிளைகள்", "கடைகள்",
           "শাখা", "দোকান", "શાખા", "શાખાઓ", "દુકાન", "બ્રાન્ચ", "శాఖలు", "బ్రాంచ్", "షాపులు", "ಶಾಖೆಗಳು", "ಶಾಖೆ",
           "ಅಂಗಡಿಗಳು", "ਸ਼ਾਖਾਵਾਂ", "ਸ਼ਾਖਾ", "ਦੁਕਾਨਾਂ", "ਬ੍ਰਾਂਚ", "ശാഖകൾ", "ശാഖ", "കടകൾ",
           "salons", "salon", "gyms", "gym", "hotels", "hotel", "restaurants", "restaurant", "bakeries", "bakery",
           "pharmacies", "pharmacy stores", "cafes", "kitchens", "schools", "pre-schools", "centres", "units",
           "शाखाओं", "होटल", "जिम", "सैलून", "बेकरी", "ಹೋಟೆಲ್", "ಶಾಖೆ", "జిమ్", "హోటళ్లు", "హోటల్", "જિમ", "હોટલ",
           "জিম", "হোটেল", "ஹோட்டல்", "ஜிம்", "ਹੋਟਲ", "ਜਿਮ", "ഹോട്ടൽ", "ജിം")
_U_CAM = ("cctv cameras", "cctv camera", "cameras", "camera", "cctvs", "cctv", "कैमरे", "कैमरा", "कॅमेरे",
          "கேமராக்கள்", "கேமரா", "ক্যামেরা", "કેમેરા", "కెమెరాలు", "కెమెరా", "ಕ್ಯಾಮೆರಾ", "ਕੈਮਰੇ", "ക്യാമറ")
_U_POS = ("billing counters", "billing counter", "counters", "counter", "pos machines", "pos terminals", "tills",
          "billing desks", "काउंटर", "கவுண்டர்", "কাউন্টার", "કાઉન્ટર", "కౌంటర్", "ಕೌಂಟರ್", "ਕਾਊਂਟਰ", "കൗണ്ടർ")
_U_VEH = ("vehicles", "vehicle", "trucks", "truck", "vans", "van", "delivery bikes", "bikes", "tempos", "tempo",
          "cabs", "gaadi", "gaadiyan", "gadi", "गाड़ियां", "गाड़ियाँ", "गाड़ी", "गाडी", "वाहन", "வாகனங்கள்",
          "গাড়ি", "વાહન", "వాహనాలు", "ವಾಹನ", "ਗੱਡੀਆਂ", "വാഹനങ്ങൾ")
_U_MACH = ("machines", "machine", "looms", "मशीनें", "मशीन", "இயந்திரங்கள்", "மெஷின்", "মেশিন",
           "મશીન", "యంత్రాలు", "ಯಂತ್ರ", "ਮਸ਼ੀਨਾਂ", "മെഷീൻ")
_U_LINES = ("mobile lines", "mobile connections", "phone lines", "sim cards", "sims", "sim", "postpaid lines",
            "mobile numbers", "phone connections", "सिम", "मोबाइल कनेक्शन")
_U_EMAIL = ("email ids", "email accounts", "email users", "mailboxes", "email addresses", "emails")
_U_DEV = ("laptops", "computers", "pcs", "desktops", "devices", "systems", "कंप्यूटर", "लैपटॉप")


def _unit_re(units: tuple[str, ...]) -> re.Pattern:
    return re.compile(rf"{NUM}\s*(?:\+\s*)?(?:[^\s\d,.;]+\s+)?{_alt(units)}")


def _unit_re_strict(units: tuple[str, ...]) -> re.Pattern:
    return re.compile(rf"{NUM}\s*(?:\+\s*)?{_alt(units)}")


_RX = {
    "employee_count": _unit_re_strict(_U_EMP),
    "num_sites": _unit_re(_U_SITE),
    "cameras": _unit_re(_U_CAM),
    "pos_counters": _unit_re(_U_POS),
    "vehicles": _unit_re(_U_VEH),
    "machines": _unit_re(_U_MACH),
    "mobile_lines": _unit_re(_U_LINES),
    "email_users": _unit_re_strict(_U_EMAIL),
    "devices": _unit_re_strict(_U_DEV),
}
_RX_EMP_REV = re.compile(
    rf"(?:{_alt(('employees', 'staff', 'team', 'staff strength', 'headcount', 'karmachari', 'कर्मचारी', 'स्टाफ'))})"
    rf"\s*(?:of|is|are|:|=|-|size)?\s*(?:about|around|approx\.?|~)?\s*{NUM}(?![\d])"
)
_RX_EMP_ALONE = re.compile(r"\b(?:just me|only me|myself only|i work alone|akela|sirf main|one-man|one man)\b|अकेला|सिर्फ मैं")
_RX_SITE_ONE = re.compile(r"\b(?:single|one|1|ek)\s+(?:shop|store|outlet|location|site|office|clinic|branch|dukaan|dukan)\b|एक दुकान|एक ही दुकान")

_CURRENCY = r"(?:rs\.?|inr|rupees?|rupaye|rupay|रुपये|रुपए|रु\.?|ரூ\.?|ரூபாய்|টাকা|রুপি|રૂ\.?|રૂપિયા|రూ\.?|రూపాయలు|ರೂ\.?|ರೂಪಾಯಿ|ਰੁਪਏ|രൂപ)"
_BUDGET_WORDS = r"(?:budget|bajat|बजट|बजेट|பட்ஜெட்|বাজেট|બજેટ|బడ్జెట్|ಬಜೆಟ್|ਬਜਟ|ബജറ്റ്)"
_RX_BUDGET = [
    re.compile(rf"{_BUDGET_WORDS}[^\d]{{0,25}}?(?:{_CURRENCY}\s*)?(?P<n>\d{{3,7}})"),
    re.compile(rf"(?:{_CURRENCY}\s*)?(?P<n>\d{{3,7}})\s*(?:{_CURRENCY}\s*)?(?:(?:per|a|/|every)\s*month\s*)?{_BUDGET_WORDS}"),
    re.compile(rf"(?:under|within|upto|up to|below|less than|max(?:imum)?|not more than|around|about)\s*{_CURRENCY}?\s*(?P<n>\d{{3,7}})"),
    re.compile(rf"(?P<n>\d{{3,7}})\s*{_CURRENCY}?\s*(?:tak|तक|வரை|পর্যন্ত|સુધી|వరకు|ವರೆಗೆ|ਤੱਕ|വരെ)"),
    re.compile(rf"(?P<n>\d{{3,7}})\s*(?:{_CURRENCY}\s*)?(?:per month|a month|/month|/mo|pm|monthly|mahina|mahine|प्रति माह|महीना|महीने|मासिक)"),
    re.compile(rf"{_CURRENCY}\s*(?P<n>\d{{3,7}})"),
    re.compile(rf"(?P<n>\d{{3,7}})\s*{_CURRENCY}"),
]
_RX_SPEND = re.compile(
    rf"(?:currently|right now|abhi|at present)?\s*(?:pay|paying|spend|spending|bill is|kharcha|खर्च)[^\d]{{0,20}}?{_CURRENCY}?\s*(?P<n>\d{{3,7}})"
)
# Indian-language "currently ... Rs N" (the amount must carry a currency word; budget phrases are excluded in extract)
_NOW_WORDS = r"(?:अभी|सध्या|এখন|હાલ|இப்போது|ప్రస్తుతం|ಈಗ|ഇപ്പോൾ|ਹੁਣ)"
_RX_SPEND_NOW = re.compile(
    rf"{_NOW_WORDS}[^\d]{{0,30}}?(?:{_CURRENCY}\s*(?P<n>\d{{3,7}})|(?P<m>\d{{3,7}})\s*{_CURRENCY})"
)
# Site pincode for the fibre feasibility check: a keyword in any of the 10 languages, then 6 digits ("226 101" too)
_PIN_WORDS = (r"(?:pin\s*-?\s*code|pincode|postal\s*code|zip\s*code|pin|zip|पिन\s*कोड|पिनकोड|पिन|পিন\s*কোড|পিন|"
              r"પિન\s*કોડ|પિન|பின்\s*கோடு|பின்கோடு|பின்\s*கோட்|పిన్\s*కోడ్|పిన్|ಪಿನ್\s*ಕೋಡ್|ಪಿನ್|പിൻ\s*കോഡ്|പിൻ|"
              r"ਪਿੰਨ\s*ਕੋਡ|ਪਿਨ\s*ਕੋਡ|ਪਿੰਨ|ਪਿਨ)")
_PIN_DIGITS = r"[1-9]\d{2} ?\d{3}"
_RX_PINCODE = re.compile(rf"(?<![a-z]){_PIN_WORDS}(?![a-z])\D{{0,12}}?(?P<pin>{_PIN_DIGITS})(?!\d)")
_RX_PIN_BARE = re.compile(rf"(?<!\d)(?P<pin>{_PIN_DIGITS})(?!\d)")

# ---------------------------------------------------------------------------
# Yes / no (GSTIN, Udyam)
# ---------------------------------------------------------------------------
_GST_KW = ("gstin", "gst number", "gst registration", "gst", "g.s.t", "जीएसटी", "जी.एस.टी", "ஜிஎஸ்டி",
           "জিএসটি", "জি এস টি", "જીએસટી", "జీఎస్టీ", "ಜಿಎಸ್‌ಟಿ", "ಜಿಎಸ್ಟಿ", "ਜੀਐਸਟੀ", "ਜੀ.ਐਸ.ਟੀ", "ജിഎസ്ടി")
_UDYAM_KW = ("udyam", "udyog aadhaar", "udyog aadhar", "msme registration", "msme certificate", "msme",
             "उद्यम", "उद्योग आधार", "उद्यम पंजीकरण", "உத்யம்", "உதயம்", "উদ্যম", "ઉદ્યમ", "ఉద్యమ్", "ಉದ್ಯಮ್",
             "ਉਦਯਮ", "ഉദ്യം")
_NEG = ("no", "not", "don't", "dont", "do not", "doesn't", "without", "never", "nope", "yet to", "unregistered",
        "not registered", "nahi", "nahin", "nai", "nahi hai", "na", "illa", "illai", "nei", "nathi", "ledu",
        "nahi hain", "pending", "applied", "apply",
        "नहीं", "नही", "ना", "नाही", "नको", "இல்லை", "இல்ல", "নেই", "না", "নাই", "નથી", "ના", "లేదు", "లేవు",
        "ಇಲ್ಲ", "ਨਹੀਂ", "ਨਹੀ", "ഇല്ല")
_POS = ("yes", "yeah", "yep", "have", "has", "registered", "got", "we do", "haan", "han", "ha", "hai", "hain",
        "ji", "undi", "irukku", "ache", "chhe", "ide", "unde", "sure", "ok", "okay", "correct",
        "हाँ", "हां", "है", "हैं", "जी", "आहे", "होय", "ஆம்", "உள்ளது", "இருக்கு", "இருக்கிறது", "হ্যাঁ", "আছে",
        "હા", "છે", "అవును", "ఉంది", "ಹೌದು", "ಇದೆ", "ਹਾਂ", "ਹੈ", "ਹਨ", "അതെ", "ഉണ്ട്")
_PURE_YES = re.compile(r"^\s*(?:yes|yeah|yep|y|haan|han|ha|ji haan|ji|sure|ok|okay|correct|हाँ|हां|हा|होय|"
                       r"ஆம்|হ্যাঁ|હા|అవును|ಹೌದು|ਹਾਂ|അതെ|ഉണ്ട്|আছে|છે|ఉంది|ಇದೆ|है)\s*[.!]*\s*$")
_PURE_NO = re.compile(r"^\s*(?:no|nope|n|nahi|nahin|nai|na|not yet|नहीं|नही|ना|नाही|இல்லை|না|নেই|ના|નથી|"
                      r"లేదు|ಇಲ್ಲ|ਨਹੀਂ|ഇല്ല)\s*[.!]*\s*$")
_CLAUSE_SPLIT = re.compile(r"[.;!?\n|]|,|\bbut\b|\blekin\b|\bpar\b|\bwhile\b|\bhowever\b|लेकिन|पर |परंतु|पण |ஆனால்|কিন্তু|પણ|కానీ|ಆದರೆ|ਪਰ|പക്ഷേ")


def _clause_bool(text: str, kws: tuple[str, ...]) -> bool | None:
    kw_re = re.compile(_alt(kws))
    result: bool | None = None
    for clause in _CLAUSE_SPLIT.split(text):
        if not kw_re.search(clause):
            continue
        neg = re.search(_alt(_NEG), clause) is not None
        result = not neg
    return result


def yes_no(text: str) -> bool | None:
    t = normalize(text)
    if _PURE_YES.match(t):
        return True
    if _PURE_NO.match(t):
        return False
    return None


# ---------------------------------------------------------------------------
# Needs
# ---------------------------------------------------------------------------
NEED_KEYWORDS: dict[str, tuple[str, ...]] = {
    "upi_pos": ("upi", "pos", "billing", "billing software", "billing machine", "card payment", "card payments",
                "card machine", "swipe", "qr code", "qr payments", "payments", "inventory", "gst billing",
                "बिलिंग", "पेमेंट", "यूपीआई", "बिल", "பில்லிங்", "யுபிஐ", "বিলিং", "ইউপিআই", "બિલિંગ", "યુપીઆઈ",
                "బిల్లింగ్", "యూపీఐ", "ಬಿಲ್ಲಿಂಗ್", "ਬਿਲਿੰਗ", "ബില്ലിംഗ്"),
    "cctv": ("cctv", "camera", "cameras", "surveillance", "security camera", "कैमरा", "कैमरे", "सीसीटीवी",
             "கேமரா", "சிசிடிவி", "ক্যামেরা", "সিসিটিভি", "કેમેરા", "సీసీటీవీ", "కెమెరా", "ಕ್ಯಾಮೆರಾ", "ਕੈਮਰੇ", "ਕੈਮਰਾ",
             "ക്യാമറ"),
    "whatsapp": ("whatsapp", "whats app", "watsapp", "व्हाट्सएप", "व्हाट्सऐप", "वॉट्सऐप", "வாட்ஸ்அப்",
                 "হোয়াটসঅ্যাপ", "વોટ્સએપ", "వాట్సాప్", "ವಾಟ್ಸಾಪ್", "ਵਟਸਐਪ", "വാട്ട്‌സ്ആപ്പ്", "വാട്സ്ആപ്പ്"),
    "email": ("email", "e-mail", "emails", "mail id", "office suite", "business email", "ईमेल", "மின்னஞ்சல்",
              "ইমেল", "ઈમેલ", "ఈమెయిల్", "ಇಮೇಲ್", "ਈਮੇਲ", "ഇമെയിൽ"),
    "backup": ("data backup", "cloud backup", "backup of data", "backup our data", "file backup", "cloud storage",
               "backup files", "डेटा बैकअप", "बैकअप"),
    "wifi_guest": ("guest wifi", "guest wi-fi", "guest network", "free wifi", "customer wifi", "wifi for customers",
                   "wifi for guests", "wifi for patients", "wifi for students", "wi-fi for customers",
                   "wifi for visitors", "public wifi", "ग्राहकों के लिए वाईफाई", "गेस्ट वाईफाई"),
    "failover": ("failover", "fail-over", "backup internet", "backup connection", "backup line", "backup net",
                 "second connection", "never go down", "no downtime", "zero downtime", "always online", "redundant",
                 "redundancy", "बैकअप इंटरनेट"),
    "calling": ("sip", "cloud telephony", "ivr", "call centre", "call center", "calling", "telephony",
                "landline", "phone lines for staff", "extensions", "कॉलिंग"),
    "tollfree": ("toll-free", "toll free", "tollfree", "1800 number", "टोल फ्री"),
    "sms": ("sms", "bulk sms", "text message", "text messages", "एसएमएस"),
    "website": ("website", "web site", "online store", "domain", "online presence", "वेबसाइट", "இணையதளம்",
                "ওয়েবসাইট", "વેબસાઇટ", "వెబ్‌సైట్", "ವೆಬ್‌ಸೈಟ್", "ਵੈੱਬਸਾਈਟ", "വെബ്സൈറ്റ്"),
    "fleet": ("fleet", "gps", "vehicle tracking", "track vehicles", "track our vehicles", "track delivery",
              "delivery tracking", "गाड़ी ट्रैकिंग", "जीपीएस"),
    "iot": ("machine monitoring", "monitor machines", "monitor our machines", "iot", "sensors", "machine downtime",
            "मशीन मॉनिटरिंग"),
    "security": ("antivirus", "anti-virus", "endpoint", "virus", "malware", "ransomware", "cyber security",
                 "cybersecurity", "data security", "laptop security", "एंटीवायरस"),
    "firewall": ("firewall", "network security", "फ़ायरवॉल", "फायरवॉल"),
    "static_ip": ("static ip", "fixed ip", "public ip", "remote access", "vpn", "host a server", "cctv remote view"),
    "multi_site_network": ("sd-wan", "sdwan", "sd wan", "connect branches", "connect all branches",
                           "connect our branches", "connect all outlets", "connect our outlets", "link branches",
                           "link our branches", "inter-branch", "central server", "connect all sites", "connect our sites"),
    "high_speed": ("high speed", "high-speed", "fast internet", "faster internet", "gigabit", "1 gbps", "1gbps",
                   "1 gb", "300 mbps", "large files", "heavy uploads", "video conferencing", "video calls",
                   "4k", "तेज़ इंटरनेट", "तेज इंटरनेट", "हाई स्पीड"),
    "dedicated_line": ("leased line", "dedicated line", "dedicated internet", "ill", "guaranteed bandwidth",
                       "guaranteed speed", "symmetric", "लीज्ड लाइन"),
    "mobile": ("mobile lines", "mobile connections", "postpaid", "sim cards", "business sim", "sims",
               "mobile plan", "mobile plans", "phone connections", "मोबाइल कनेक्शन", "सिम"),
}
# native-script / colloquial additions
_NEED_EXTRA: dict[str, tuple[str, ...]] = {
    "email": ("ईमेल", "इमेल", "ई-मेल", "ఇమెయిల్", "ఈ-మెయిల్", "ಇ-ಮೇಲ್", "ಈಮೇಲ್", "ইমেইল", "ই-মেইল", "ઇમેઇલ", "ઈમેઇલ",
              "ਈ-ਮੇਲ", "ഇ-മെയിൽ", "இமெயில்", "ஈமெயில்", "mail"),
    "security": ("अँटीव्हायरस", "अॅंटीव्हायरस", "एंटीवायरस", "एंटी वायरस", "ఆంటీవైరస్", "ಆಂಟಿವೈರಸ್", "অ্যান্টিভাইরাস",
                 "એન્ટિવાયરસ", "ਐਂਟੀਵਾਇਰਸ", "ആന്റിവൈറസ്", "ஆன்டிவைரஸ்"),
    "firewall": ("फ़ायरवॉल", "फायरवॉल", "फायरवाल", "ফায়ারওয়াল", "ફાયરવોલ", "ఫైర్‌వాల్", "ఫైర్వాల్", "ಫೈರ್‌ವಾಲ್",
                 "ಫೈರ್ವಾಲ್", "ਫਾਇਰਵਾਲ", "ഫയർവാൾ", "ஃபயர்வால்", "सुरक्षा", "suraksha", "ਸੁਰੱਖਿਆ", "સુરક્ષા",
                 "নিরাপত্তা", "భద్రత", "ಭದ್ರತೆ", "സുരക്ഷ", "பாதுகாப்பு", "security"),
    "tollfree": ("टोल फ्री", "टोल-फ्री", "टोलफ्री", "டோல் ஃப்ரீ", "டோல் ப்ரீ", "টোল ফ্রি", "ટોલ ફ્રી", "టోల్ ఫ్రీ",
                 "ಟೋಲ್ ಫ್ರೀ", "ਟੋਲ ਫ੍ਰੀ", "ਟੋਲ ਫਰੀ", "ടോൾ ഫ്രീ"),
    "calling": ("phone lines", "phone line", "office phones", "फोन लाइन", "फ़ोन लाइन", "ഫോൺ ലൈൻ", "ఫోన్ లైన్",
                "ಫೋನ್ ಲೈನ್", "ফোন লাইন", "ફોન લાઇન", "ਫ਼ੋਨ ਲਾਈਨ", "ਫੋਨ ਲਾਈਨ", "போன் லைன்", "ஃபோன் லைன்", "ഫോൺ ലൈന", "ఫోన్ లైన్లు"),
    "dedicated_line": ("लीज्ड लाइन", "लीज़्ड लाइन", "लीज लाइन", "લીઝ્ડ લાઇન", "લીઝ લાઇન", "লিজড লাইন", "லீஸ்டு லைன்",
                       "லீஸ்ட் லைன்", "లీజ్డ్ లైన్", "ಲೀಸ್ಡ್ ಲೈನ್", "ਲੀਜ਼ਡ ਲਾਈਨ", "ਲੀਜ਼ ਲਾਈਨ", "ലീസ്ഡ് ലൈൻ"),
    "high_speed": ("fastest", "very fast", "huge files", "big files", "heavy files", "drawing files", "high bandwidth",
                   "जास्त स्पीड", "ज्यादा स्पीड", "ज़्यादा स्पीड", "मोठ्या फाइल", "बड़ी फाइल", "gbps", "1g",
                   "ജിബിപിഎസ്", "అధిక వేగం", "ಹೆಚ್ಚು ವೇಗ", "বেশি স্পিড", "વધુ સ્પીડ", "ਤੇਜ਼ ਇੰਟਰਨੈੱਟ"),
    "fleet": ("जीपीएस", "ਜੀਪੀਐਸ", "ജിപിഎസ്", "ஜிபிஎஸ்", "জিপিএস", "જીપીએસ", "జీపీఎస్", "ಜಿಪಿಎಸ್", "gaadi tracking"),
    "sms": ("एसएमएस", "எஸ்எம்எஸ்", "এসএমএস", "એસએમએસ", "ఎస్ఎంఎస్", "ಎಸ್‌ಎಂಎಸ್", "ਐਸਐਮਐਸ", "എസ്എംഎസ്"),
    "upi_pos": ("बिलिंग मशीन", "billing machine", "बिलिंग", "বিলিং মেশিন"),
    "multi_site_network": ("one place", "single place", "one dashboard", "centrally", "central control",
                           "ek jagah se", "ek jagah", "एक जगह से", "एका ठिकाणाहून", "ఒకే చోట", "ಒಂದೇ ಕಡೆ", "ഒരിടത്ത്",
                           "ஒரே இடத்தில்", "এক জায়গা থেকে", "એક જગ્યાએથી", "ਇੱਕ ਥਾਂ ਤੋਂ"),
    "whatsapp": ("whatsapp business", "वॉट्सअ‍ॅप", "व्हॉट्सॲप"),
}
for _tag, _kws in _NEED_EXTRA.items():
    NEED_KEYWORDS[_tag] = tuple(NEED_KEYWORDS.get(_tag, ())) + _kws
_NEED_RX = {tag: re.compile(_alt(kws)) for tag, kws in NEED_KEYWORDS.items()}

_WIFI = _alt(("wifi", "wi-fi", "wi fi", "वाईफाई", "वायफाय", "वाई-फाई", "வைஃபை", "ওয়াইফাই", "વાઇફાઇ", "వైఫై", "ವೈಫೈ",
              "ਵਾਈਫਾਈ", "വൈഫൈ"))
_GUESTS = _alt(("customer", "customers", "guest", "guests", "patients", "students", "visitors", "members", "clients",
                "alag", "ग्राहक", "ग्राहकों", "ग्राहकां", "मेहमान", "अतिथि", "मरीज", "வாடிக்கையாளர்", "விருந்தினர்",
                "গ্রাহক", "অতিথি", "રાહક", "ગ્રાહકો", "మెంబర్స్", "అతిథు", "కస్టమర్", "ಅತಿಥಿ", "ಗ್ರಾಹಕ", "ਗਾਹਕ",
                "ഉപഭോക്താ", "അതിഥി"))
_BACKUP_NATIVE = _alt(("backup", "back-up", "बैकअप", "बॅकअप", "બેકઅપ", "ব্যাকআপ", "பேக்அப்", "பேக்கப்", "ಬ್ಯಾಕಪ್",
                       "బ్యాకప్", "ਬੈਕਅੱਪ", "ਬੈਕਅਪ", "ബാക്കപ്പ്"))
_NET = _alt(("net", "internet", "line", "connection", "नेट", "इंटरनेट", "నెట్", "ఇంటర్నెట్", "ನೆಟ್", "ಇಂಟರ್ನೆಟ್",
             "നെറ്റ്", "ഇന്റർനെറ്റ്", "নেট", "ইন্টারনেট", "નેટ", "ઇન્ટરનેટ", "ਨੈੱਟ", "ਇੰਟਰਨੈੱਟ", "நெட்", "இணைய",
             "இன்டர்நெட்"))
_DATA = _alt(("data", "files", "file", "डेटा", "डाटा", "फाइल", "ডেটা", "ડેટા", "డేటా", "ಡೇಟಾ", "ਡਾਟਾ", "ഡാറ്റ", "தரவு"))
_MACHINE = _alt(("machine", "machines", "मशीन", "ਮਸ਼ੀਨ", "મશીન", "இயந்திர", "মেশিন", "యంత్ర", "ಯಂತ್ರ", "മെഷീൻ",
                 "യന്ത്ര", "మెషిన్"))
_MONITOR = _alt(("monitor", "monitoring", "track", "tracking", "मॉनिटरिंग", "मॉनिटर", "निगरानी", "ਨਿਗਰਾਨੀ",
                 "મોનિટરિંગ", "કણ્ટ્રોલ", "கண்காணிப்பு", "கண்காணி", "পর্যবেক্ষণ", "মনিটরিং", "మానిటరింగ్", "పర్యవేక్షణ",
                 "ನಿಗಾ", "ಮಾನಿಟರಿಂಗ್", "നിരീക്ഷണ", "മോണിറ്ററിംഗ്"))

_INTERNET = (
    (r"\b(?:no internet|without internet|don't have internet|dont have internet|internet nahi)\b|इंटरनेट नहीं", "No internet"),
    (r"hotspot|phone data|mobile data|jio ?fi|dongle|data card|4g data|हॉटस्पॉट|मोबाइल डेटा", "Mobile hotspot"),
    (r"airfiber|air fiber|air fibre|5g", "5G / AirFiber"),
    (r"home broadband|home wifi|home connection", "Home broadband"),
    (r"leased line", "Leased line"),
    (r"broadband|fibre|fiber|ब्रॉडबैंड", "Broadband"),
)
_PAIN = (
    (r"no fib(?:re|er)|fib(?:re|er) (?:is )?not available|fib(?:re|er) nahi|can't get fib|cannot get fib|fibre not reach", "no fibre available"),
    (r"slow|lag|buffer|धीमा|स्लो", "slow internet"),
    (r"(?:goes|going|keeps going) down|outage|disconnect|drops|net (?:jata|chala jata)|band ho jata|frequent cuts|unreliable|बंद हो", "frequent outages"),
    (r"payment(?:s)? fail|upi fail|transaction(?:s)? fail", "payment failures"),
    (r"expensive|too costly|high bill|महंगा", "high cost"),
)


def extract_needs(t: str) -> list[str]:
    out = [tag for tag, rx in _NEED_RX.items() if rx.search(t)]
    if re.search(_WIFI, t) and re.search(_GUESTS, t) and "wifi_guest" not in out:
        out.append("wifi_guest")
    if re.search(_BACKUP_NATIVE, t) and "failover" not in out and "backup" not in out:
        if re.search(_DATA, t) and not re.search(rf"{_NET}\s*\S*\s*{_BACKUP_NATIVE}", t):
            out.append("backup")
        elif re.search(_NET, t):
            out.append("failover")
    if re.search(_MACHINE, t) and re.search(_MONITOR, t) and "iot" not in out:
        out.append("iot")
    if "firewall" in out and "security" in out and re.search(r"antivirus|anti-virus|एंटीवायरस|अँटीव्हायरस", t) \
            and not re.search(r"firewall|फ़ायरवॉल|फायरवॉल", t):
        out.remove("firewall")
    # "backup" alone: internet backup vs data backup
    if "backup" in t and "failover" not in out and "backup" not in out:
        if re.search(r"backup\s+(?:internet|connection|line|net|link)|internet\s+backup", t):
            out.append("failover")
        else:
            out.append("backup")
    if "failover" in out and "backup" in out and not re.search(r"data backup|cloud backup|backup of data|backup files|cloud storage", t):
        out.remove("backup")
    if "cctv" in out and "static_ip" in out and "remote view" in t:
        out.remove("static_ip")
    return out


def _first_int(rx: re.Pattern, t: str) -> int | None:
    m = rx.search(t)
    return to_int(m.group("n")) if m else None


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def extract(text: str | None, expecting: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    """Extract BusinessProfile-shaped slots found in ``text``.

    ``expecting`` lists the slots the advisor just asked for, so a bare answer
    ("5", "haan", "3000") can be assigned. Only found keys are returned.
    """
    out: dict[str, Any] = {}
    if not text or not text.strip():
        return out
    t = normalize(text)
    quantities: dict[str, int] = {}

    # --- numbers with units ---------------------------------------------------
    emp = _first_int(_RX["employee_count"], t) or _first_int(_RX_EMP_REV, t)
    if emp is None and _RX_EMP_ALONE.search(t):
        emp = 1
    if emp:
        out["employee_count"] = emp
    sites = _first_int(_RX["num_sites"], t)
    if sites is None and _RX_SITE_ONE.search(t):
        sites = 1
    if sites:
        out["num_sites"] = min(sites, 1000)
    for slot in ("cameras", "pos_counters", "vehicles", "machines", "mobile_lines", "email_users", "devices"):
        v = _first_int(_RX[slot], t)
        if v:
            quantities[slot] = v

    # --- money ------------------------------------------------------------------
    pin_m = _RX_PINCODE.search(t)
    if pin_m:
        out["pincode"] = pin_m.group("pin").replace(" ", "")
    spend_m = _RX_SPEND.search(t)
    spend_at: int | None = None
    if spend_m:
        out["current_monthly_spend_inr"] = int(spend_m.group("n"))
        spend_at = spend_m.start("n")
    else:
        now_m = _RX_SPEND_NOW.search(t)
        if now_m and not re.search(_BUDGET_WORDS, now_m.group(0)):
            g = "n" if now_m.group("n") else "m"
            out["current_monthly_spend_inr"] = int(now_m.group(g))
            spend_at = now_m.start(g)
    for rx in _RX_BUDGET:
        m = rx.search(t)
        if m and m.start("n") != spend_at and not (pin_m and pin_m.start("pin") <= m.start("n") < pin_m.end("pin")):
            out["monthly_budget_inr"] = int(m.group("n"))
            break

    # --- GSTIN / Udyam --------------------------------------------------------
    if re.search(r"\b\d{2}[a-z]{5}\d{4}[a-z][a-z0-9]z[a-z0-9]\b", t):
        out["has_gstin"] = True
    else:
        g = _clause_bool(t, _GST_KW)
        if g is not None:
            out["has_gstin"] = g
    u = _clause_bool(t, _UDYAM_KW)
    if re.search(r"udyam-[a-z]{2}-\d{2}-\d{7}", t):
        u = True
    if u is not None:
        out["has_udyam"] = u

    # --- city ---------------------------------------------------------------------
    city = find_city(text)
    if city:
        out["city"] = city["city"]
        out["state"] = city.get("state")
        out["city_tier"] = city.get("tier")

    # --- business type ------------------------------------------------------------
    bt = business_type_of(t)
    if bt:
        out["business_type"] = bt

    # --- needs / internet / pains -----------------------------------------------
    needs = extract_needs(t)
    if quantities.get("cameras") and "cctv" not in needs:
        needs.append("cctv")
    if quantities.get("pos_counters") and "upi_pos" not in needs:
        needs.append("upi_pos")
    if quantities.get("machines") and "monitor" in t and "iot" not in needs:
        needs.append("iot")
    if needs:
        out["needs"] = needs
    for rx, label in _INTERNET:
        if re.search(rx, t):
            out["current_internet"] = label
            break
    pains = [label for rx, label in _PAIN if re.search(rx, t)]
    if pains:
        out["pain_points"] = pains
    if quantities:
        out["quantities"] = quantities

    # --- bare answers to the question just asked ---------------------------------
    _bare_answers(t, out, expecting)
    return out


BUSINESS_EXTRA: dict[str, str] = {
    "ca फर्म": "CA firm", "सीए फर्म": "CA firm", "ca firm": "CA firm", "ca office": "CA firm",
    "law firm": "Law office", "लॉ फर्म": "Law office",
    "रेस्टोरेंट": "Restaurant", "रेस्टॉरंट": "Restaurant", "రెస్టారెంట్": "Restaurant", "ರೆಸ್ಟೋರೆಂಟ್": "Restaurant",
    "রেস্টুরেন্ট": "Restaurant", "રેસ્ટોરન્ટ": "Restaurant", "ਰੈਸਟੋਰੈਂਟ": "Restaurant", "റെസ്റ്റോറന്റ്": "Restaurant",
    "உணவகம்": "Restaurant", "restaurant": "Restaurant",
    "जिम": "Gym", "જિમ": "Gym", "জিম": "Gym", "ஜிம்": "Gym", "జిమ్": "Gym", "ಜಿಮ್": "Gym", "ਜਿਮ": "Gym", "ജിം": "Gym",
    "gym": "Gym",
    "बजट होटल": "Budget hotel group", "ಬಜೆಟ್ ಹೋಟೆಲ್": "Budget hotel group", "budget hotel": "Budget hotel group",
    "डायग्नोस्टिक": "Diagnostic lab", "डायग्नोस्टिक लैब": "Diagnostic lab", "డయాగ్నొస్టిక్": "Diagnostic lab",
    "డయాగ్నోస్టిక్": "Diagnostic lab", "ల్యాబ్": "Diagnostic lab", "ಲ್ಯಾಬ್": "Diagnostic lab", "ലാബ്": "Diagnostic lab",
    "ল্যাব": "Diagnostic lab", "લેબ": "Diagnostic lab", "ਲੈਬ": "Diagnostic lab", "லேப்": "Diagnostic lab",
    "ट्रैवल एजेंसी": "Travel agency", "ട്രാവൽ ഏജൻസി": "Travel agency", "ട്രാവൽ": "Travel agency",
    "ট্রাভেল এজেন্সি": "Travel agency", "ટ્રાવેલ": "Travel agency", "ட்ராவல்": "Travel agency", "ట్రావెల్": "Travel agency",
    "ಟ್ರಾವೆಲ್": "Travel agency", "ਟਰੈਵਲ": "Travel agency",
    "आटो पार्ट्स": "Auto-parts unit", "ऑटो पार्ट्स": "Auto-parts unit", "ਆਟੋ ਪਾਰਟਸ": "Auto-parts unit",
    "ઓટો પાર્ટ્સ": "Auto-parts unit", "ஆட்டோ பார்ட்ஸ்": "Auto-parts unit",
    "उணவு பதப்படுத்த": "Food processing unit", "உணவு பதப்படுத்த": "Food processing unit",
    "फूड प्रोसेसिंग": "Food processing unit", "खाद्य प्रसंस्करण": "Food processing unit",
    "प्रिंटिंग प्रेस": "Printing press", "छपाई": "Printing press", "ટેક્સટાઇલ યુનિટ": "Textile unit",
    "फर्नीचर वर्कशॉप": "Furniture workshop", "फर्निचर": "Furniture workshop",
    "मेडिकल स्टोर": "Pharmacy", "മെഡിക്കൽ": "Pharmacy", "মেডিকেল": "Pharmacy", "મેડિકલ": "Pharmacy",
    "మెడికల్": "Pharmacy", "ಮೆಡಿಕಲ್": "Pharmacy", "ਮੈਡੀਕਲ": "Pharmacy", "மெடிக்கல்": "Pharmacy",
    "ওষুধ": "Pharmacy", "मरुन्दகம்": "Pharmacy", "மருந்தகம்": "Pharmacy",
    "जनरल स्टोर": "Kirana store", "general store": "Kirana store", "किराने": "Kirana store",
    "दांतों का क्लिनिक": "Dental clinic", "দাঁতের": "Dental clinic", "দাঁতের ক্লিনিক": "Dental clinic",
    "कोचिंग सेंटर": "Coaching centre", "ಕೋಚಿಂಗ್ ಸೆಂಟರ್": "Coaching centre",
    "software company": "IT services office", "it company": "IT services office",
}
_SEGMENT_OF_EXTRA = {"Restaurant": "micro", "Gym": "micro", "IT services office": "prof"}
_CHAIN_EXTRA = {"Restaurant": "Restaurant chain", "Gym": "Gym chain", "Pharmacy": "Pharmacy chain",
                "Bakery": "Bakery chain"}


def is_specific_business(bt: str | None) -> bool:
    return bool(bt) and (bt in seg.DATASET_TYPES or bt in BUSINESS_EXTRA.values())


def business_type_of(t: str) -> str | None:
    extra = None
    for kw in sorted(BUSINESS_EXTRA, key=len, reverse=True):
        if _contains(t, unicodedata.normalize("NFC", kw).lower()):
            extra = BUSINESS_EXTRA[kw]
            break
    if extra:
        chain = any(_contains(t, w) for w in seg.CHAIN_WORDS) or bool(
            re.search(rf"\d+\s*(?:[^\s\d]+\s+)?{extra.lower().split()[0]}s?\b", t) and
            (m := re.search(r"(\d+)", t)) and int(m.group(1)) >= 2 and extra in _CHAIN_EXTRA)
        if chain and extra in _CHAIN_EXTRA:
            return _CHAIN_EXTRA[extra]
        return extra
    return _business_type_catalogue(t)


def _business_type_catalogue(t: str) -> str | None:
    """Business type phrase (canonical dataset type when recognised).

    Specific keywords (with a canonical dataset type, e.g. 'dawa' -> Pharmacy)
    beat generic ones ('dukaan', 'shop', 'office') regardless of length.
    """
    try:
        exact = seg._DATASET_LOWER.get(t.strip())  # type: ignore[attr-defined]
        if exact:
            return exact[1]
        best_spec: tuple[int, str, str] | None = None
        best_gen: tuple[int, str, str] | None = None
        for kw, (segment, canon) in seg.KEYWORDS.items():
            if not _contains(t, kw):
                continue
            if canon:
                if best_spec is None or len(kw) > best_spec[0]:
                    best_spec = (len(kw), segment, canon)
            elif best_gen is None or len(kw) > best_gen[0]:
                best_gen = (len(kw), segment, kw)
        chain = any(_contains(t, w) for w in seg.CHAIN_WORDS)
    except Exception:  # pragma: no cover - defensive
        return None
    if best_spec:
        _, segment, canon = best_spec
        if chain and segment in ("micro", "prof") and "chain" not in canon.lower():
            return seg.CHAIN_OF.get(canon) or f"{canon} chain"
        return canon
    if best_gen:
        _, segment, kw = best_gen
        if chain and segment in ("micro", "prof"):
            return f"{kw} chain"
        return kw
    if chain:
        return "Retail chain"
    return None


_FILLER = re.compile(r"^(?:h+m+|um+|ok(?:ay)?|yes|no|hi|hello|hey|thanks?|thank you|sure|what|why|skip|idk|"
                     r"dont know|don't know|not sure|nothing|none|na|n/a|\W*)$")


def is_filler(text: str | None) -> bool:
    """A non-answer: "hmm", "ok", "no", "nahi", "नहीं", "nothing", punctuation."""
    t = normalize(text or "")
    return bool(_FILLER.match(t)) or yes_no(t) is False


# --- small talk ----------------------------------------------------------------------------
# Greetings, mic checks, "who are you" and thanks get a short reply in kind, and then the open question is asked
# again. Before this, they counted as "skip this question" and moved the flow on. Latin phrases match whole words
# only; Indic phrases match anywhere. A message counts as small talk only if nothing else is left once these
# phrases and a few filler words are removed, so "hello, I run a pharmacy in Lucknow" is still a normal answer.
def _latin(*alts: str) -> str:
    return r"(?<![a-z0-9])(?:" + "|".join(alts) + r")(?![a-z0-9])"


_SMALL_TALK: tuple[tuple[str, re.Pattern], ...] = (
    ("mic_check", re.compile(
        _latin(r"(?:am i|is my (?:voice|mic|sound)|is (?:the |this |my )?(?:mic|microphone|sound)|is this|is it)"
               r"\s+(?:audible|working|clear|coming(?: through)?|okay|ok|fine)",
               r"i am audible|i'm audible|audible", r"(?:can|could|do) you (?:hear|listen to) me(?: (?:clearly|now|properly|well))?",
               r"are you (?:able to )?(?:hear(?:ing)?|listening to) me", r"(?:you )?hear me", r"mic (?:check|test(?:ing)?)",
               r"testing(?: testing)?(?: (?:1 2 3|123|one two three))?", r"(?:are|r) (?:you|u) there", r"(?:is )?any(?:one|body) there",
               r"(?:kya )?(?:aap|tum|ap) (?:mujhe |muje )?sun (?:pa )?(?:rahe|sakte|rhe) (?:ho|hai|hain|hon)",
               r"(?:meri )?aa?wa?a?z (?:aa|a) rahi (?:hai|he)?", r"sunai de (?:raha|rahi) (?:hai|he)?")
        + r"|(?:क्या )?(?:आप |तुम )?(?:मुझे )?सुन (?:पा )?(?:रहे|सकते) (?:हो|हैं|है)|(?:मेरी )?आवाज आ रही(?: है)?"
          r"|सुनाई दे (?:रहा|रही)(?: है)?|माझा आवाज येत आहे का|ऐकू येत (?:आहे|आहेत)")),
    ("identity", re.compile(
        _latin(r"who (?:are|r) (?:you|u)", r"who is this", r"what are you", r"what (?:can|do) you do",
               r"how (?:can|will) you help(?: me)?", r"are you (?:a |an )?(?:bot|robot|human|real(?: person)?|ai|machine|person)",
               r"(?:what is|what's|whats) your name", r"your name", r"who am i (?:talking|speaking) to",
               r"(?:aap|tum|ap) kaun (?:ho|hai|hain)", r"kaun (?:ho|hai) (?:aap|tum)", r"(?:aapka|tumhara) naam(?: kya hai)?")
        + r"|(?:आप|तुम) कौन (?:हो|हैं|है)|आपका नाम(?: क्या है)?|तुम्हारा नाम|तुम्ही कोण आहात")),
    ("thanks", re.compile(
        _latin(r"thanks?(?: (?:you|u))?(?: (?:so much|very much|a lot|again))?", r"thank (?:you|u)(?: (?:so much|very much|a lot))?",
               r"thx", r"tysm", r"many thanks", r"dhanyavaa?d", r"dhanyawaa?d", r"shukriya")
        + r"|धन्यवाद|शुक्रिया|थैंक (?:यू|यु)|थैंक्स|आभार|நன்றி|ধন্যবাদ|આભાર|ధన్యవాదాలు|ధన్యవాదం|ಧನ್ಯವಾದಗಳು|ಧನ್ಯವಾದ|"
          r"ਧੰਨਵਾਦ|ਸੁਕਰੀਆ|നന്ദി")),
    ("greeting", re.compile(
        _latin(r"hel+o+", r"helo", r"hlo", r"hi+", r"hey+", r"hiya", r"namaste", r"namaskar(?:am)?", r"vanakkam",
               r"sat sri akal", r"ram ram", r"good (?:morning|afternoon|evening|day)")
        + r"|नमस्ते|नमस्कार|हेलो|हैलो|हाय|राम राम|வணக்கம்|নমস্কার|নমস্তে|হ্যালো|નમસ્તે|હેલો|నమస్తే|నమస్కారం|హలో|"
          r"ನಮಸ್ಕಾರ|ಹಲೋ|ਸਤ ਸ੍ਰੀ ਅਕਾਲ|ਹੈਲੋ|നമസ്കാരം|ഹലോ")),
)
# Words that may surround small talk without making it an answer: "hello sir", "ok thanks", "hi there again".
_SMALL_TALK_LEFTOVER = frozenset(
    "ok okay so please pls plz sir madam maam ma'am ji jee bhai bro dear there again everyone all oh um umm hmm hm yes "
    "yeah yep haan han ha and just now friend buddy sathi udyam accel the to you me now hello hi hey "
    "जी भाई सर हाँ हां ओके अच्छा".split())
_SMALL_TALK_ORDER = ("mic_check", "identity", "thanks", "greeting")
# Nukta signs (Devanagari, Bengali, Gurmukhi, Gujarati): "आवाज़" can arrive with or without one; patterns omit them.
_NUKTA = dict.fromkeys(map(ord, "़়਼઼"))
_PUNCT_SPLIT = re.compile(r"[\s.,!?;:\"“”‘’()\[\]\-–—…।॥/]+")


def small_talk(text: str | None) -> str | None:
    """'mic_check' | 'identity' | 'thanks' | 'greeting' when the whole message is small talk, else None."""
    t = normalize(text or "").translate(_NUKTA)
    if not t or len(t) > 120:
        return None
    found: set[str] = set()
    for kind, rx in _SMALL_TALK:
        t, n = rx.subn(" ", t)
        if n:
            found.add(kind)
    if not found:
        return None
    # Split on spaces and punctuation, not \W: Indic vowel signs are not \w and would cut words apart.
    words = [w.strip("'") for w in _PUNCT_SPLIT.split(t)]
    leftover = [w for w in words if any(ch.isalpha() for ch in w) and w not in _SMALL_TALK_LEFTOVER]
    return None if leftover else next(k for k in _SMALL_TALK_ORDER if k in found)


# Free text given as a business type. "i am a tailor" / "we run a chai stall" / "my boutique" -> the business part.
_BT_LEAD_IN = re.compile(r"^(?:(?:i|we)\s*(?:am|are|'m|'re)\s+(?:a|an)\s+|i'?m\s+(?:a|an)\s+|we'?re\s+(?:a|an)\s+|"
                         r"(?:i|we)\s+(?:run|own|have|operate|manage)\s+(?:a|an|the|my|our)?\s*|(?:my|our)\s+)")
# Talk that is not a business: mic checks ("i am audible", "can you hear me"), greetings, questions, sentences
# about the speaker. Spoken input produces these often; they used to become the business type.
_BT_CHATTER = re.compile(
    r"\b(?:audible|hear(?:ing)? me|can you hear|testing|test|mic|microphone|hello|helo|hi+|hey)\b|"
    r"^(?:i|i'm|im|me|we|we're|you|your|he|she|they|this|that|can|could|would|will|shall|are|is|am|was|"
    r"do|does|did|what|who|how|where|when|why|which|please|pls|plz|ok|okay|yes|no|haan|han|nahi|nahin)\b")


# Indic vowel signs and viramas are combining marks, not \w: keep the Indic blocks (minus the dandas) and ZWNJ/ZWJ,
# or a reply like "ಆಪ್ಟಿಕಲ್ ಶಾಪ್" is cut into "ಆಪ ಟ ಕಲ ಶ ಪ".
_BT_PUNCT = re.compile("[^\\w\\s&/'\u0900-\u0963\u0966-\u0DFF\u200c\u200d-]")


# Native-script chatter that is not a business (mic checks, "one minute"): a question, or voice / hearing /
# recording / hello / time words. Latin text is screened by _BT_CHATTER.
_BT_CHATTER_NATIVE = re.compile(
    "आवाज|सुन|सुनाई|रिकॉर्ड|ऐकू|हेलो|हैलो|मिनट|मिनिट|குரல்|கேக்குதா|கேட்கிறதா|கேட்குதா|ஹலோ|நிமிட|நிமிஷ|"
    "వినిపి|వినబడ|గొంతు|హలో|నిమిష|ಧ್ವನಿ|ಕೇಳಿಸ|ಹಲೋ|ನಿಮಿಷ|ശബ്ദം|കേൾക്കു|ഹലോ|മിനിറ്റ|শোনা|শুনতে|আওয়াজ|"
    "হ্যালো|মিনিট|અવાજ|સંભળા|હેલો|મિનિટ|ਆਵਾਜ|ਸੁਣ|ਰਿਕਾਰਡ|ਹੈਲੋ|ਮਿੰਟ")


def free_business_type(t: str) -> str | None:
    """The business named in free text the catalogue does not know, or None when it is not a business."""
    raw = _BT_PUNCT.sub(" ", t).strip()
    raw = re.sub(r"\s+", " ", _BT_LEAD_IN.sub("", raw, count=1)).strip(" '")
    if not (2 <= len(raw) <= 60) or len(raw.split()) > 6 or (_is_latin(raw) and _BT_CHATTER.search(raw)):
        return None
    if not _is_latin(raw) and ("?" in t or _BT_CHATTER_NATIVE.search(t)):
        return None
    return raw


# "One minute, a customer came" / "call me at 5 o'clock": a number with a time unit is never a bare answer (voice
# owners say "ek minute" all the time; it used to become a staff count of 1).
_TIME_UNITS = _alt(("minute", "minutes", "min", "mins", "minat", "mint", "second", "seconds", "sec", "secs", "hour",
                    "hours", "baje", "मिनट", "मिनिट", "मिनिटं", "सेकंड", "घंटा", "घंटे", "तास", "बजे", "वाजता",
                    "நிமிடம்", "நிமிஷம்", "நிமிடங்கள்", "মিনিট", "সেকেন্ড", "ঘণ্টা", "মিনিটের", "મિનિટ", "કલાક",
                    "ਮਿੰਟ", "ਘੰਟਾ", "ਘੰਟੇ", "నిమిషం", "నిమిషాలు", "గంట", "ನಿಮಿಷ", "ಗಂಟೆ", "മിനിറ്റ്", "മണിക്കൂർ"))
_RX_TIME = re.compile(rf"{NUM}\s*{_TIME_UNITS}")


def _bare_answers(t: str, out: dict[str, Any], expecting: list[str] | tuple[str, ...]) -> None:
    if not expecting:
        return
    filler = bool(_FILLER.match(t.strip())) or bool(_RX_TIME.search(t))
    nums = [to_int(n) for n in re.findall(rf"\d+(?:\.\d+)?|{_NUMW_RE}", _RX_TIME.sub(" ", t))]
    nums = [n for n in nums if n is not None]
    if "pincode" in expecting and "pincode" not in out:
        bare_pin = _RX_PIN_BARE.search(t)
        if bare_pin:
            out["pincode"] = bare_pin.group("pin").replace(" ", "")
    used = {out.get("employee_count"), out.get("num_sites"), out.get("monthly_budget_inr"),
            int(out["pincode"]) if "pincode" in out else None, *out.get("quantities", {}).values()}
    free = [n for n in nums if n not in used]
    yn = yes_no(t)
    if yn is None and len(t) <= 40:
        if re.search(_alt(_NEG), t):
            yn = False
        elif re.search(_alt(_POS), t):
            yn = True
    for slot in expecting:
        if slot in out:
            continue
        if slot == "employee_count" and free and free[0] < 5000:
            out["employee_count"] = free.pop(0)
        elif slot == "num_sites" and free and free[0] <= 200 and "employee_count" not in expecting:
            out["num_sites"] = free.pop(0)
        elif slot == "monthly_budget_inr" and free and free[0] >= 100:
            out["monthly_budget_inr"] = free.pop(0)
        elif slot in ("has_gstin", "has_udyam") and yn is not None and "has_gstin" not in out and "has_udyam" not in out:
            out[slot] = yn
        elif slot == "business_type" and "business_type" not in out and not filler and not nums:
            bt = free_business_type(t)
            if bt:
                out["business_type"] = bt
                out["_bt_free"] = True  # unrecognised phrase: merge() lets the LLM's reading replace it
        elif slot == "city" and "city" not in out and not filler and not _recognised_other(out):
            raw = re.sub(r"[^\w\s-]", " ", t).strip()
            if (_is_latin(raw) and 2 <= len(raw) <= 30 and not nums and len(raw.split()) <= 3
                    and not _BT_CHATTER.search(raw)):
                out["city"] = raw.title()


def _recognised_other(out: dict[str, Any]) -> bool:
    """The text already matched something else ("UPI billing", "kirana store"), so it is not a city name."""
    return any(k in out for k in ("business_type", "needs", "current_internet", "pain_points", "quantities"))


# ---------------------------------------------------------------------------
# Merge with LLM output (deterministic wins for numbers / booleans / city)
# ---------------------------------------------------------------------------
_INT_SLOTS = ("employee_count", "num_sites", "monthly_budget_inr")
_BOOL_SLOTS = ("has_gstin", "has_udyam")


def sanitize_llm(llm: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only well-typed, plausible values from an LLM extraction."""
    out: dict[str, Any] = {}
    if not isinstance(llm, dict):
        return out
    for k in _INT_SLOTS:
        v = llm.get(k)
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) and v > 0:
            v = int(v)
            if (k == "employee_count" and v <= 100_000) or (k == "num_sites" and v <= 1000) or (
                k == "monthly_budget_inr" and 100 <= v <= 10_000_000
            ):
                out[k] = v
    for k in _BOOL_SLOTS:
        if isinstance(llm.get(k), bool):
            out[k] = llm[k]
    bt = llm.get("business_type")
    if isinstance(bt, str) and 2 <= len(bt.strip()) <= 60:
        out["business_type"] = bt.strip()
    city = llm.get("city")
    if isinstance(city, str) and city.strip():
        hit = seg.lookup_city(city.strip()) or find_city(city)
        if hit:
            out.update(city=hit["city"], state=hit.get("state"), city_tier=hit.get("tier"))
        elif _is_latin(city) and re.fullmatch(r"[A-Za-z .-]{3,30}", city.strip()):
            out["city"] = city.strip().title()
    needs = llm.get("needs")
    if isinstance(needs, list):
        tags = [n for n in needs if isinstance(n, str) and n in NEED_TAGS]
        if tags:
            out["needs"] = list(dict.fromkeys(tags))
    ci = llm.get("current_internet")
    if isinstance(ci, str) and 2 <= len(ci) <= 60 and _is_latin(ci):
        out["current_internet"] = ci.strip()
    return out


# Evidence that a message talks about GST / Udyam at all; an LLM's yes/no is only accepted with it. Letter groups may
# be written together, spaced or dotted ("जीएसटी", "जी एस टी", "जी.एस.टी"); Punjabi often writes ਜੀਐੱਸਟੀ with an addak.
_SEP = "[\\s.\u200c]?"
_GST_EVIDENCE = re.compile(
    rf"gst|जी{_SEP}एस{_SEP}टी|ஜி{_SEP}எஸ்{_SEP}டி|జీ{_SEP}ఎస్{_SEP}టీ|జి{_SEP}ఎస్{_SEP}టి|ಜಿ{_SEP}ಎಸ್{_SEP}ಟಿ|"
    rf"জি{_SEP}এস{_SEP}টি|ਜੀ{_SEP}ਐੱ?ਸ{_SEP}ਟੀ|ജി{_SEP}എസ്{_SEP}ടി|જી{_SEP}એસ{_SEP}ટી|tax\s*regist", re.IGNORECASE)
_UDYAM_EVIDENCE = re.compile(
    r"udyam|udyog|msme|उद्यम|उद्योग|एमएसएमई|உத்யம்|உத்யோக்|எம்எஸ்எம்இ|ఉద్యమ్|ఉద్యోగ్|ఎంఎస్ఎంఈ|ಉದ್ಯಮ|"
    r"ಉದ್ಯೋಗ್|ಎಂಎಸ್ಎಂಇ|উদ্যম|উদ্যোগ\s*আধার|এমএসএমই|ਉਦਯਮ|ਉਦਯੋਗ\s*ਆਧਾਰ|ਐਮਐਸਐਮਈ|ഉദ്യം|ഉദ്യോഗ്|എംഎസ്എംഇ|ઉદ્યમ|ઉદ્યોગ\s*આધાર|એમએસએમઈ",
    re.IGNORECASE)


def merge(
    det: dict[str, Any],
    llm: dict[str, Any] | None,
    text: str | None = None,
    trust_llm_needs: bool = True,
) -> dict[str, Any]:
    """Deterministic values win; LLM fills gaps only.

    Small local models (3B) tend to *invent* facts the user never stated, so an
    LLM boolean for GSTIN/Udyam is accepted only when the message actually
    mentions GST/Udyam (any script), and LLM-inferred needs are accepted only
    from providers we trust to follow "never guess" (Claude, Gemini), via
    ``trust_llm_needs``.
    """
    clean = sanitize_llm(llm)
    if text is not None:
        if "has_gstin" in clean and not _GST_EVIDENCE.search(text):
            clean.pop("has_gstin")
        if "has_udyam" in clean and not _UDYAM_EVIDENCE.search(text):
            clean.pop("has_udyam")
    if not trust_llm_needs:
        clean.pop("needs", None)
    out = dict(det)
    if out.pop("_bt_free", False) and isinstance(llm, dict):
        # The business type is raw text the catalogue does not know. The model read the whole message: its
        # business type replaces the raw phrase, and its null means "not a business" ("i am audible").
        out.pop("business_type", None)
    for k, v in clean.items():
        if k == "needs":
            out["needs"] = list(dict.fromkeys([*det.get("needs", []), *v]))
        elif k in ("state", "city_tier"):
            if "city" not in det:
                out[k] = v
        elif k not in out:
            out[k] = v
    return out


LLM_EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "business_type": {"type": ["string", "null"]},
        "city": {"type": ["string", "null"]},
        "employee_count": {"type": ["integer", "null"]},
        "num_sites": {"type": ["integer", "null"]},
        "has_gstin": {"type": ["boolean", "null"]},
        "has_udyam": {"type": ["boolean", "null"]},
        "monthly_budget_inr": {"type": ["integer", "null"]},
        "current_internet": {"type": ["string", "null"]},
        "needs": {"type": "array", "items": {"type": "string", "enum": list(NEED_TAGS)}},
    },
    "required": ["business_type", "city", "employee_count", "num_sites", "has_gstin", "has_udyam",
                 "monthly_budget_inr", "current_internet", "needs"],
    "additionalProperties": False,
}

LLM_EXTRACT_SYSTEM = (
    "Extract facts about a small Indian business from the user's message (any language). "
    "Reply with JSON only. Write business_type in ENGLISH (e.g. 'Kirana store', 'Dental clinic') and city "
    "in ENGLISH spelling (e.g. 'Indore'). Use null when not stated; never guess. needs: only tags from "
    "the list that the user asks for."
)
