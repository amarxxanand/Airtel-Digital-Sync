"""Deterministic NLU fixes found by the multilingual benchmark (tests/fixtures/advisor_nlu_eval.json)."""

from __future__ import annotations

import pytest

from app.advisor import nlu


@pytest.mark.parametrize("text", ["ಆಪ್ಟಿಕಲ್ ಶಾಪ್", "चाय की टपरी", "টেলারিং শপ", "ടെന്റ് ഹൗസ്", "ਕਾਰ ਗੈਰਾਜ"])
def test_free_business_type_keeps_indic_vowel_signs(text):
    # Vowel signs and viramas are combining marks, not \w; they used to be replaced by spaces ("ಆಪ ಟ ಕಲ ಶ ಪ").
    assert nlu.free_business_type(nlu.normalize(text)) == nlu.normalize(text)


def test_free_business_type_still_strips_punctuation():
    assert nlu.free_business_type(nlu.normalize("ಆಪ್ಟಿಕಲ್ ಶಾಪ್।")) == "ಆಪ್ಟಿಕಲ್ ಶಾಪ್"
    assert nlu.free_business_type("i run a tent house!") == "tent house"
    assert nlu.free_business_type("my voice is coming?") == "voice is coming"  # chatter: the model's job


def test_indic_bare_business_reply_is_kept_whole():
    out = nlu.extract("ಆಪ್ಟಿಕಲ್ ಶಾಪ್", ["business_type"])
    assert out["business_type"] == "ಆಪ್ಟಿಕಲ್ ಶಾಪ್" and out["_bt_free"] is True


@pytest.mark.parametrize("text", ["ਸਾਡੇ ਕੋਲ ਜੀਐੱਸਟੀ ਨੰਬਰ ਹੈ", "जी एस टी नंबर है", "জি এস টি আছে", "ಜಿ.ಎಸ್.ಟಿ ಇದೆ",
                                  "ജി.എസ്.ടി ഉണ്ട്", "GST hai"])
def test_gst_evidence_accepts_spaced_dotted_and_addak_spellings(text):
    merged = nlu.merge({}, {"has_gstin": True}, text=text)
    assert merged.get("has_gstin") is True


@pytest.mark.parametrize("text", ["ઉદ્યોગ આધાર છે", "ਉਦਯੋਗ ਆਧਾਰ ਹੈ", "উদ্যোগ আধার আছে", "एमएसएमई रजिस्ट्रेशन है",
                                  "ಎಂಎಸ್ಎಂಇ ನೋಂದಣಿ ಇದೆ"])
def test_udyam_evidence_accepts_more_scripts(text):
    merged = nlu.merge({}, {"has_udyam": True}, text=text)
    assert merged.get("has_udyam") is True


def test_evidence_guard_still_rejects_unsupported_claims():
    merged = nlu.merge({}, {"has_gstin": False, "has_udyam": True}, text="I run a salon in Pune with 3 staff")
    assert "has_gstin" not in merged and "has_udyam" not in merged


@pytest.mark.parametrize("text", ["एक मिनिट हां, गिऱ्हाईक आलंय, नंतर बोलतो", "ek minute bhaiya customer aaya hai",
                                  "एक मिनट रुकिए", "2 min hold karo", "এক মিনিট দাঁড়ান", "call me after 5 baje"])
def test_time_expressions_are_not_bare_numbers(text):
    out = nlu.extract(text, ["employee_count", "num_sites", "city"])
    assert "employee_count" not in out and "num_sites" not in out


def test_bare_numbers_still_work():
    assert nlu.extract("5", ["employee_count", "num_sites", "city"])["employee_count"] == 5
    assert nlu.extract("ek", ["employee_count", "num_sites", "city"])["employee_count"] == 1
    assert nlu.extract("3 log, 1 minute door hai dukaan", ["employee_count", "num_sites", "city"])["employee_count"] == 3


SCALE = ["employee_count", "num_sites", "city"]


@pytest.mark.parametrize("text", ["ek minute", "5 min", "1 second", "wait 5 mins", "ek minute ruko", "one minute"])
def test_time_phrases_are_no_answer_at_all(text):
    # Review finding: emptying the numbers let the city / business fallbacks take the whole phrase.
    assert nlu.extract(text, SCALE) == {}
    assert nlu.extract(text, ["business_type"]) == {}


def test_ambiguous_units_keep_their_numbers():
    assert nlu.extract("2 HR aur 8 sales log", SCALE)["employee_count"] == 2
    assert nlu.extract("3 மணிகண்டன்", ["employee_count"]).get("employee_count") == 3


@pytest.mark.parametrize("text", ["ਹੈਲੋ ਹੈਲੋ, ਰਿਕਾਰਡ ਹੋ ਰਿਹਾ ਹੈ?", "சார் என் குரல் கேக்குதா?", "എന്റെ ശബ്ദം കേൾക്കുന്നുണ്ടോ?",
                                  "ನನ್ನ ಧ್ವನಿ ಕೇಳಿಸುತ್ತಿದೆಯಾ?", "আমার কথা শোনা যাচ্ছে?", "ਮੇਰੀ ਆਵਾਜ਼ ਆ ਰਹੀ ਹੈ?",
                                  "ఒక్క నిమిషం ఆగండి"])
def test_native_mic_checks_are_not_business_types(text):
    # Review finding: once vowel signs were kept, native mic checks became whole-sentence business types.
    assert "business_type" not in nlu.extract(text, ["business_type"])


def test_udyam_evidence_ignores_generic_words_and_names():
    for text in ("உதயம் மெடிக்கல்ஸ் நடத்துறேன்", "আমি নতুন উদ্যোগ শুরু করেছি", "અમારો નાનો ઉદ્યોગ છે", "ਸਾਡਾ ਛੋਟਾ ਉਦਯੋਗ ਹੈ"):
        assert "has_udyam" not in nlu.merge({}, {"has_udyam": False}, text=text), text
