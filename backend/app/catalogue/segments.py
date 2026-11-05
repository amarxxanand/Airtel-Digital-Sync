"""Business type -> segment classification and city -> tier/state lookup.

Pure, dictionary-driven. See docs/ADVISOR_RULES.md sections 3-4.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# ---------------------------------------------------------------------------
# Business types in smb_leads.csv (exact match -> confidence 1.0)
# ---------------------------------------------------------------------------
DATASET_TYPES: dict[str, str] = {
    # micro
    "Bakery": "micro", "Boutique": "micro", "Hardware store": "micro", "Kirana store": "micro",
    "Mobile repair shop": "micro", "Optician": "micro", "Pharmacy": "micro", "Salon": "micro",
    "Stationery shop": "micro", "Sweet shop": "micro",
    # prof
    "Architecture studio": "prof", "CA firm": "prof", "Coaching centre": "prof", "Dental clinic": "prof",
    "Diagnostic lab": "prof", "Insurance agency": "prof", "Law office": "prof",
    "Physiotherapy clinic": "prof", "Real estate agency": "prof", "Travel agency": "prof",
    # multi
    "Apparel retail chain": "multi", "Bakery chain": "multi", "Budget hotel group": "multi",
    "Electronics retail chain": "multi", "Gym chain": "multi", "Pharmacy chain": "multi",
    "Pre-school chain": "multi", "Restaurant chain": "multi",
    # mfg
    "Auto-parts unit": "mfg", "Food processing unit": "mfg", "Furniture workshop": "mfg",
    "Packaging unit": "mfg", "Plastic moulding unit": "mfg", "Printing press": "mfg", "Textile unit": "mfg",
}

# keyword -> (segment, canonical dataset business type or None)
KEYWORDS: dict[str, tuple[str, str | None]] = {}


def _add(segment: str, canonical: str | None, *words: str) -> None:
    for w in words:
        KEYWORDS[w.lower()] = (segment, canonical)


# --- micro retail & services ----------------------------------------------
_add("micro", "Kirana store", "kirana", "kiryana", "grocery", "grocer", "general store", "provision store",
     "provisions", "departmental store", "supermarket", "mini mart", "किराना", "किराने", "किराणा", "परचून",
     "மளிகை", "মুদি", "মুদিখানা", "કરિયાણા", "કરિયાણું", "కిరాణా", "ಕಿರಾಣಿ", "ದಿನಸಿ", "ਕਰਿਆਨਾ", "പലചരക്ക്")
_add("micro", "Pharmacy", "pharmacy", "chemist", "medical store", "medical shop", "druggist", "dawa",
     "dawai", "दवा", "दवाई", "मेडिकल", "औषध", "மருந்தகம்", "மருந்து கடை", "ওষুধ", "দাওয়াই", "દવા",
     "మందుల", "ಔಷಧ", "ਦਵਾਈ", "മരുന്ന്")
_add("micro", "Salon", "salon", "parlour", "parlor", "beauty", "barber", "spa", "nai", "सैलून", "पार्लर",
     "நாவிதர்", "சலூன்", "সেলুন", "પાર્લર", "సెలూన్", "ಸಲೂನ್", "ਸੈਲੂਨ", "സലൂൺ")
_add("micro", "Bakery", "bakery", "bakers", "cake shop", "बेकरी", "பேக்கரி", "বেকারি", "બેકરી", "బేకరీ",
     "ಬೇಕರಿ", "ਬੇਕਰੀ", "ബേക്കറി")
_add("micro", "Sweet shop", "sweet shop", "sweets", "mithai", "halwai", "मिठाई", "हलवाई", "मिठाईवाला",
     "இனிப்பு", "মিষ্টি", "মিষ্টির", "મીઠાઈ", "ಸಿಹಿ", "ਮਿਠਾਈ", "മധുരം")
_add("micro", "Boutique", "boutique", "tailor", "garment shop", "garments", "clothing", "clothes shop",
     "cloth shop", "saree", "kapde", "kapda", "बुटीक", "कपड़े", "कपड़ा", "दर्जी", "துணிக்கடை", "জামাকাপড়",
     "কাপড়", "કપડાં", "బట్టల", "ಬಟ್ಟೆ", "ਕੱਪੜੇ", "തുണിക്കട")
_add("micro", "Hardware store", "hardware", "paint shop", "sanitary", "electrical shop", "हार्डवेयर")
_add("micro", "Mobile repair shop", "mobile repair", "phone repair", "mobile shop", "mobile store",
     "मोबाइल रिपेयर", "मोबाइल की दुकान", "மொபைல்")
_add("micro", "Optician", "optician", "optical", "spectacles", "chashma", "चश्मा", "ऑप्टिकल")
_add("micro", "Stationery shop", "stationery", "stationary", "book shop", "bookstore", "xerox",
     "photocopy", "स्टेशनरी")
_add("micro", None, "shop", "store", "dukaan", "dukan", "retail", "restaurant", "cafe", "dhaba", "eatery",
     "tea stall", "chai", "dairy", "florist", "laundry", "dry cleaner", "hotel", "lodge", "gym",
     "दुकान", "दूकान", "होटल", "ढाबा", "रेस्टोरेंट", "कडई", "கடை", "உணவகம்", "দোকান", "রেস্টুরেন্ট",
     "દુકાન", "హోటల్", "దుకాణం", "షాపు", "ಅಂಗಡಿ", "ಹೋಟೆಲ್", "ਦੁਕਾਨ", "ਢਾਬਾ", "കട", "ഹോട്ടൽ", "दुकान्")
# --- professional offices ---------------------------------------------------
_add("prof", "Dental clinic", "dental", "dentist", "दांत", "डेंटल", "பல் மருத்துவ", "দাঁতের", "ದಂತ")
_add("prof", "Physiotherapy clinic", "physiotherapy", "physio", "फिजियोथेरेपी")
_add("prof", "Diagnostic lab", "diagnostic", "pathology", "path lab", "lab", "laboratory", "scan centre",
     "लैब", "पैथोलॉजी", "ஆய்வகம்")
_add("prof", "CA firm", "ca firm", "chartered accountant", "accountant", "accounting", "tax consultant",
     "auditor", "ca office", "सीए", "चार्टर्ड अकाउंटेंट", "मुनीम")
_add("prof", "Coaching centre", "coaching", "tuition", "tutorial", "classes", "institute", "academy",
     "कोचिंग", "ट्यूशन", "क्लासेस", "பயிற்சி மையம்", "டியூஷன்", "কোচিং", "ટ્યુશન", "કોચિંગ", "కోచింగ్",
     "ಕೋಚಿಂಗ್", "ਕੋਚਿੰਗ", "ട്യൂഷൻ")
_add("prof", "Law office", "law office", "law firm", "lawyer", "advocate", "legal", "vakil", "वकील",
     "वकालत", "வழக்கறிஞர்", "উকিল", "વકીલ", "లాయర్", "ವಕೀಲ", "ਵਕੀਲ", "വക്കീൽ")
_add("prof", "Architecture studio", "architect", "architecture", "interior design", "interior designer")
_add("prof", "Insurance agency", "insurance", "बीमा", "இன்சூரன்ஸ்", "বিমা")
_add("prof", "Real estate agency", "real estate", "property dealer", "estate agent", "broker", "प्रॉपर्टी")
_add("prof", "Travel agency", "travel agency", "travel agent", "tour operator", "travels", "ट्रैवल")
_add("prof", None, "clinic", "doctor", "hospital", "nursing home", "office", "consultant", "consultancy",
     "agency", "firm", "studio", "it company", "software", "startup", "practice", "क्लिनिक", "दवाखाना",
     "डॉक्टर", "ऑफिस", "दफ्तर", "दवाखान", "மருத்துவமனை", "கிளினிக்", "அலுவலகம்", "ক্লিনিক", "ডাক্তার",
     "অফিস", "ક્લિનિક", "ઓફિસ", "దవాఖానా", "క్లినిక్", "ఆఫీసు", "ಕ್ಲಿನಿಕ್", "ದವಾಖಾನೆ", "ಕಚೇರಿ",
     "ਕਲੀਨਿਕ", "ਦਫ਼ਤਰ", "ക്ലിനിക്", "ഓഫീസ്")
# --- small manufacturers ----------------------------------------------------
_add("mfg", "Auto-parts unit", "auto parts", "auto-parts", "auto component", "spare parts manufactur")
_add("mfg", "Textile unit", "textile", "weaving", "spinning", "powerloom", "handloom", "dyeing",
     "कपड़ा मिल", "टेक्सटाइल", "ஜவுளி", "টেক্সটাইল", "ટેક્સટાઇલ", "કાપડ")
_add("mfg", "Printing press", "printing press", "printing", "printers", "offset", "प्रिंटिंग")
_add("mfg", "Packaging unit", "packaging", "carton", "corrugated", "पैकेजिंग")
_add("mfg", "Plastic moulding unit", "plastic", "moulding", "molding", "injection")
_add("mfg", "Food processing unit", "food processing", "masala", "spices unit", "flour mill", "oil mill",
     "pickle", "namkeen factory")
_add("mfg", "Furniture workshop", "furniture", "carpentry", "woodwork", "फर्नीचर")
_add("mfg", None, "factory", "manufacturing", "manufacturer", "manufacture", "plant", "workshop",
     "fabrication", "foundry", "forging", "mill", "karkhana", "production unit", "unit", "industry",
     "कारखाना", "फैक्ट्री", "फ़ैक्टरी", "उत्पादन", "தொழிற்சாலை", "ஃபேக்டரி", "কারখানা", "ফ্যাক্টরি",
     "કારખાનું", "કારખાના", "ફેક્ટરી", "ఫ్యాక్టరీ", "కర్మాగారం", "ಕಾರ್ಖಾನೆ", "ಫ್ಯಾಕ್ಟರಿ", "ਫੈਕਟਰੀ",
     "ਕਾਰਖਾਨਾ", "ഫാക്ടറി", "കമ്പനി")
# --- multi-site markers -----------------------------------------------------
_add("multi", "Budget hotel group", "hotel group", "hotel chain", "hotels")
_add("multi", "Gym chain", "gym chain", "fitness chain")
_add("multi", "Restaurant chain", "restaurant chain", "restaurants", "cloud kitchens", "food chain")
_add("multi", "Pre-school chain", "pre-school", "preschool", "play school", "playschool")

CHAIN_WORDS = ("chain", "branches", "branch", "outlets", "outlet", "franchise", "stores", "shops",
               "locations", "शाखा", "शाखाएं", "ब्रांच", "आउटलेट", "चेन", "கிளைகள்", "শাখা", "શાખા",
               "శాఖలు", "ಶಾಖೆ", "ਬ੍ਰਾਂਚ", "ശാഖ")

# chain of a micro/prof type -> dataset multi type
CHAIN_OF: dict[str | None, str] = {
    "Pharmacy": "Pharmacy chain", "Bakery": "Bakery chain", "Boutique": "Apparel retail chain",
    "Mobile repair shop": "Electronics retail chain",
}

_DATASET_LOWER = {k.lower(): (v, k) for k, v in DATASET_TYPES.items()}


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").lower().strip()
    return re.sub(r"\s+", " ", t)


@lru_cache(maxsize=1)
def _sorted_keywords() -> list[tuple[str, str, str | None]]:
    return sorted(((k, s, c) for k, (s, c) in KEYWORDS.items()), key=lambda x: -len(x[0]))


def _contains(text: str, kw: str) -> bool:
    if kw.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text) is not None
    return kw in text


def _match(text: str) -> tuple[str, str | None, str] | None:
    """Longest keyword hit -> (segment, canonical, keyword)."""
    for kw, seg, canon in _sorted_keywords():
        if _contains(text, kw):
            return seg, canon, kw
    return None


def classify_detail(business_type: str | None) -> dict:
    """{segment, confidence, business_type (canonical dataset type or None), matched}."""
    t = _norm(business_type or "")
    if not t:
        return {"segment": "micro", "confidence": 0.0, "business_type": None, "matched": None}
    if t in _DATASET_LOWER:
        seg, canon = _DATASET_LOWER[t]
        return {"segment": seg, "confidence": 1.0, "business_type": canon, "matched": canon}
    hit = _match(t)
    chain = any(_contains(t, w) for w in CHAIN_WORDS)
    if hit is None:
        if chain:
            return {"segment": "multi", "confidence": 0.6, "business_type": None, "matched": None}
        return {"segment": "micro", "confidence": 0.3, "business_type": None, "matched": None}
    seg, canon, kw = hit
    if chain and seg in ("micro", "prof"):
        return {"segment": "multi", "confidence": 0.85, "business_type": CHAIN_OF.get(canon), "matched": kw}
    return {"segment": seg, "confidence": 0.8, "business_type": canon, "matched": kw}


def classify_business_type(business_type: str | None) -> tuple[str, float]:
    d = classify_detail(business_type)
    return d["segment"], d["confidence"]


# ---------------------------------------------------------------------------
# Cities (all 22 in smb_leads.csv + aliases + native script)
# ---------------------------------------------------------------------------
CITIES: dict[str, tuple[int, str]] = {
    "Ahmedabad": (1, "Gujarat"), "Bengaluru": (1, "Karnataka"), "Chennai": (1, "Tamil Nadu"),
    "Delhi": (1, "Delhi"), "Hyderabad": (1, "Telangana"), "Kolkata": (1, "West Bengal"),
    "Mumbai": (1, "Maharashtra"), "Pune": (1, "Maharashtra"),
    "Bhopal": (2, "Madhya Pradesh"), "Coimbatore": (2, "Tamil Nadu"), "Indore": (2, "Madhya Pradesh"),
    "Jaipur": (2, "Rajasthan"), "Kochi": (2, "Kerala"), "Lucknow": (2, "Uttar Pradesh"),
    "Ludhiana": (2, "Punjab"), "Mysuru": (2, "Karnataka"), "Nagpur": (2, "Maharashtra"),
    "Nashik": (2, "Maharashtra"), "Patna": (2, "Bihar"), "Surat": (2, "Gujarat"),
    "Vadodara": (2, "Gujarat"), "Visakhapatnam": (2, "Andhra Pradesh"),
}
# Extra well-known cities (not in the dataset); tiers follow the usual Tier-1 metro list.
EXTRA_CITIES: dict[str, tuple[int, str]] = {
    "Gurugram": (1, "Haryana"), "Noida": (1, "Uttar Pradesh"), "Thane": (1, "Maharashtra"),
    "Navi Mumbai": (1, "Maharashtra"), "Ghaziabad": (1, "Uttar Pradesh"), "Faridabad": (1, "Haryana"),
    "Chandigarh": (2, "Chandigarh"), "Madurai": (2, "Tamil Nadu"), "Vijayawada": (2, "Andhra Pradesh"),
    "Thiruvananthapuram": (2, "Kerala"), "Rajkot": (2, "Gujarat"), "Amritsar": (2, "Punjab"),
    "Kanpur": (2, "Uttar Pradesh"), "Bhubaneswar": (2, "Odisha"), "Guwahati": (2, "Assam"),
    "Mangaluru": (2, "Karnataka"), "Aurangabad": (2, "Maharashtra"), "Dehradun": (2, "Uttarakhand"),
}
CITY_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "bombay": "Mumbai", "calcutta": "Kolkata",
    "madras": "Chennai", "new delhi": "Delhi", "ncr": "Delhi", "dilli": "Delhi", "gurgaon": "Gurugram",
    "secunderabad": "Hyderabad", "vizag": "Visakhapatnam", "vishakhapatnam": "Visakhapatnam",
    "baroda": "Vadodara", "cochin": "Kochi", "ernakulam": "Kochi", "mysore": "Mysuru",
    "trivandrum": "Thiruvananthapuram", "mangalore": "Mangaluru", "poona": "Pune", "nasik": "Nashik",
    "amdavad": "Ahmedabad", "kovai": "Coimbatore",
    # native script
    "दिल्ली": "Delhi", "नई दिल्ली": "Delhi", "मुंबई": "Mumbai", "मुम्बई": "Mumbai", "पुणे": "Pune",
    "नागपुर": "Nagpur", "नाशिक": "Nashik", "नासिक": "Nashik", "लखनऊ": "Lucknow", "पटना": "Patna",
    "जयपुर": "Jaipur", "इंदौर": "Indore", "भोपाल": "Bhopal", "कोलकाता": "Kolkata", "चेन्नई": "Chennai",
    "बेंगलुरु": "Bengaluru", "बैंगलोर": "Bengaluru", "हैदराबाद": "Hyderabad", "अहमदाबाद": "Ahmedabad",
    "सूरत": "Surat", "वडोदरा": "Vadodara", "लुधियाना": "Ludhiana", "कोच्चि": "Kochi",
    "சென்னை": "Chennai", "கோயம்புத்தூர்": "Coimbatore", "கோவை": "Coimbatore",
    "কলকাতা": "Kolkata", "অমদাবাদ": "Ahmedabad",
    "અમદાવાદ": "Ahmedabad", "સુરત": "Surat", "વડોદરા": "Vadodara",
    "హైదరాబాద్": "Hyderabad", "విశాఖపట్నం": "Visakhapatnam", "విశాఖ": "Visakhapatnam",
    "ಬೆಂಗಳೂರು": "Bengaluru", "ಮೈಸೂರು": "Mysuru",
    "ਲੁਧਿਆਣਾ": "Ludhiana", "കൊച്ചി": "Kochi", "എറണാകുളം": "Kochi",
}


def _all_cities() -> dict[str, tuple[int, str]]:
    return {**CITIES, **EXTRA_CITIES}


def lookup_city(city: str | None) -> dict | None:
    """-> {city, tier, state, in_dataset} or None for an unknown city."""
    t = _norm(city or "")
    if not t:
        return None
    name = CITY_ALIASES.get(t)
    if name is None:
        for c in _all_cities():
            if c.lower() == t:
                name = c
                break
    if name is None:
        return None
    tier, state = _all_cities()[name]
    return {"city": name, "tier": tier, "state": state, "in_dataset": name in CITIES}


def find_city_in_text(text: str | None) -> dict | None:
    """Find a known city mentioned anywhere in free text (helper for the advisor NLU)."""
    t = _norm(text or "")
    if not t:
        return None
    names = {c.lower(): c for c in _all_cities()} | CITY_ALIASES
    for key in sorted(names, key=len, reverse=True):
        if _contains(t, key):
            return lookup_city(names[key] if key in CITY_ALIASES else key)
    return None


def list_cities() -> list[dict]:
    out = [{"city": c, "tier": t, "state": s, "in_dataset": True} for c, (t, s) in CITIES.items()]
    out += [{"city": c, "tier": t, "state": s, "in_dataset": False} for c, (t, s) in EXTRA_CITIES.items()]
    return sorted(out, key=lambda r: (r["tier"], r["city"]))
