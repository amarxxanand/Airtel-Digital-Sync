"""Deterministic multilingual NLU (no LLM)."""

from __future__ import annotations

import pytest

from app.advisor import nlu


@pytest.mark.parametrize("text,expected", [
    ("I run a kirana store in Indore with 3 staff, need UPI billing, budget Rs 2000, no GST",
     {"business_type": "Kirana store", "city": "Indore", "employee_count": 3, "monthly_budget_inr": 2000,
      "has_gstin": False}),
    ("Dental clinic in Pune, 6 employees, we have GST, budget 5k per month",
     {"business_type": "Dental clinic", "city": "Pune", "employee_count": 6, "has_gstin": True,
      "monthly_budget_inr": 5000}),
    # Hinglish
    ("meri dawa ki dukaan hai Lucknow mein, teen log kaam karte hain, GST nahi hai, budget 1500 tak",
     {"business_type": "Pharmacy", "city": "Lucknow", "employee_count": 3, "has_gstin": False,
      "monthly_budget_inr": 1500}),
    ("Mere 3 salon hain Jaipur mein, total 5 staff, GST registered hai",
     {"num_sites": 3, "employee_count": 5, "city": "Jaipur", "has_gstin": True}),
    # Hindi (Devanagari digits + words)
    ("मेरी इंदौर में किराना की दुकान है, ५ कर्मचारी, जीएसटी है, बजट ३ हजार",
     {"business_type": "Kirana store", "city": "Indore", "employee_count": 5, "has_gstin": True,
      "monthly_budget_inr": 3000}),
    ("मेरी लखनऊ में किराने की दुकान है, दो लोग काम करते हैं। GST नंबर नहीं है, महीने का बजट 2000 रुपये है।",
     {"city": "Lucknow", "employee_count": 2, "has_gstin": False, "monthly_budget_inr": 2000}),
    # Tamil (native digit ௫ = 5)
    ("சென்னையில் மளிகை கடை, ௫ ஊழியர்கள், ஜிஎஸ்டி இல்லை",
     {"business_type": "Kirana store", "city": "Chennai", "employee_count": 5, "has_gstin": False}),
    ("சென்னையில் என் மருந்தகம் உள்ளது, மூன்று பேர் வேலை செய்கிறார்கள்.",
     {"business_type": "Pharmacy", "city": "Chennai", "employee_count": 3}),
    # Bengali (native digits)
    ("কলকাতায় আমার ওষুধের দোকান, ৪ জন কর্মী, জিএসটি আছে",
     {"business_type": "Pharmacy", "city": "Kolkata", "employee_count": 4, "has_gstin": True}),
])
def test_extract_slots(text, expected):
    out = nlu.extract(text)
    for k, v in expected.items():
        assert out.get(k) == v, (k, out)


def test_needs_and_quantities():
    out = nlu.extract("Restaurant chain with 4 outlets in Bengaluru, need 4 cameras and SD-WAN, backup internet")
    assert out["business_type"] == "Restaurant chain"
    assert out["num_sites"] == 4
    assert out["quantities"]["cameras"] == 4
    assert {"cctv", "multi_site_network", "failover"} <= set(out["needs"])
    assert "backup" not in out["needs"]
    assert "backup" in nlu.extract("we need cloud backup of our data")["needs"]
    assert "wifi_guest" in nlu.extract("customers ke liye alag wifi chahiye")["needs"]
    assert "iot" in nlu.extract("20 machines monitoring")["needs"]


def test_native_city_aliases_and_stems():
    assert nlu.find_city("ಮೈಸೂರಿನಲ್ಲಿ ನಮ್ಮ ಕೋಚಿಂಗ್ ಸೆಂಟರ್")["city"] == "Mysuru"
    assert nlu.find_city("ਲੁਧਿਆਣਾ ਵਿੱਚ")["city"] == "Ludhiana"
    assert nlu.find_city("We are in Bombay")["city"] == "Mumbai"
    assert nlu.find_city("software company in Hosur")["city"] == "Hosur"


def test_numbers_and_multipliers():
    assert nlu.normalize("Rs 3,000") == "rs 3000"
    assert "3000" in nlu.normalize("3k")
    assert "300000" in nlu.normalize("3 lakh")
    assert nlu.to_int("paanch") == 5 and nlu.to_int("das") == 10


def test_bare_answers_use_expected_slot():
    assert nlu.extract("5", ["employee_count", "num_sites", "city"]) == {"employee_count": 5}
    assert nlu.extract("haan", ["has_gstin"]) == {"has_gstin": True}
    assert nlu.extract("नहीं", ["monthly_budget_inr", "has_gstin"]) == {"has_gstin": False}
    assert nlu.extract("3000, no", ["monthly_budget_inr", "has_gstin"]) == {"monthly_budget_inr": 3000,
                                                                         "has_gstin": False}


@pytest.mark.parametrize("text,lang", [
    ("Hello", "en"), ("मेरी दुकान है", "hi"), ("आमची CA फर्म आहे", "mr"), ("என் கடை", "ta"),
    ("আমার দোকান", "bn"), ("મારી દુકાન", "gu"), ("ਮੇਰੀ ਦੁਕਾਨ", "pa"), ("నా షాపు", "te"),
    ("ನನ್ನ ಅಂಗಡಿ", "kn"), ("എന്റെ കട", "ml"),
])
def test_language_detection(text, lang):
    assert nlu.detect_language(text) == lang


def test_merge_deterministic_wins():
    det = {"city": "Indore", "employee_count": 3}
    llm = {"city": "Mheri Indaur", "employee_count": 30, "business_type": "Kirana store", "has_gstin": None,
           "needs": ["upi_pos", "not_a_tag"], "monthly_budget_inr": "lots"}
    out = nlu.merge(det, llm)
    assert out["city"] == "Indore" and out["employee_count"] == 3
    assert out["business_type"] == "Kirana store"
    assert out["needs"] == ["upi_pos"]
    assert "monthly_budget_inr" not in out


def test_filler_is_not_a_slot_value():
    assert nlu.extract("hmm", ["business_type"]) == {}
    assert nlu.extract("ok", ["employee_count", "num_sites", "city"]) == {}
    assert nlu.extract("no", ["monthly_budget_inr", "has_gstin"]) == {"has_gstin": False}
    assert nlu.extract("yes", ["has_gstin"]) == {"has_gstin": True}


# --- free-text business types (spoken input) ---------------------------------------------
@pytest.mark.parametrize("text", ["i am audible", "can you hear me", "hello hello testing", "Hi, I want internet for my business.",
                                  "no", "hmm"])
def test_chatter_is_not_a_business_type(text):
    assert "business_type" not in nlu.extract(text, ["business_type"])


@pytest.mark.parametrize(("text", "expected"), [
    ("kite seller", "kite seller"), ("i am a priest", "priest"), ("we run a flower decoration", "flower decoration"),
    ("tent house", "tent house"),
])
def test_unknown_business_is_kept_but_marked_free(text, expected):
    out = nlu.extract(text, ["business_type"])
    assert out["business_type"] == expected and out["_bt_free"] is True


def test_llm_reading_replaces_a_free_business_phrase():
    det = nlu.extract("kite seller", ["business_type"])
    assert nlu.merge(det, {"business_type": "Kite shop"}, text="kite seller")["business_type"] == "Kite shop"
    assert "business_type" not in nlu.merge(det, {"business_type": None}, text="kite seller")  # model: not a business
    no_llm = nlu.merge(det, None, text="kite seller")
    assert no_llm["business_type"] == "kite seller" and "_bt_free" not in no_llm
    # A business the catalogue knows is never replaced by the model.
    known = nlu.extract("kirana store", ["business_type"])
    assert nlu.merge(known, {"business_type": None}, text="kirana store")["business_type"] == "Kirana store"


@pytest.mark.parametrize(("text", "kind"), [
    ("HELLO", "greeting"), ("Hi there!", "greeting"), ("good morning", "greeting"), ("नमस्ते", "greeting"), ("வணக்கம்", "greeting"),
    ("am i audible?", "mic_check"), ("i am audible", "mic_check"), ("Hello, can you hear me?", "mic_check"),
    ("hello hello testing", "mic_check"), ("is my voice clear?", "mic_check"), ("kya aap mujhe sun pa rahe ho", "mic_check"),
    ("क्या आप मुझे सुन सकते हैं", "mic_check"), ("मेरी आवाज़ आ रही है?", "mic_check"),
    ("who are you?", "identity"), ("what can you do?", "identity"), ("are you a bot?", "identity"), ("आप कौन हैं?", "identity"),
    ("thanks", "thanks"), ("Thank you so much!", "thanks"), ("ok thanks", "thanks"), ("धन्यवाद", "thanks"), ("ধন্যবাদ", "thanks"),
])
def test_small_talk_is_recognised(text, kind):
    assert nlu.small_talk(text) == kind


@pytest.mark.parametrize("text", [
    "ok", "yes", "no", "hmm", "no thanks", "kirana store", "411001", "this is a clinic", "hi-tech electronics shop",
    "software testing company", "thanks, we need cctv", "Hello, I run a pharmacy in Lucknow", "Hi, I want internet for my business.",
    "नमस्ते, मेरी किराने की दुकान है", "who will install it?",
])
def test_answers_that_mention_a_greeting_are_not_small_talk(text):
    assert nlu.small_talk(text) is None


@pytest.mark.parametrize("text", ["UPI billing", "no", "i am audible", "kirana store"])
def test_other_answers_are_not_taken_as_a_city(text):
    assert "city" not in nlu.extract(text, ["employee_count", "num_sites", "city"])


def test_unknown_town_is_still_taken_as_a_city():
    assert nlu.extract("Mheri", ["employee_count", "num_sites", "city"])["city"] == "Mheri"


@pytest.mark.parametrize(("text", "filler"), [("no", True), ("nahi", True), ("नहीं", True), ("nothing", True),
                                              ("hmm", True), ("jio fiber", False), ("need cctv", False)])
def test_is_filler(text, filler):
    assert nlu.is_filler(text) is filler
