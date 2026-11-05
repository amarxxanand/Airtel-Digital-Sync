"""Unit tests: GSTIN checksum/coercion/correction, Udyam, parsing helpers."""

from __future__ import annotations

from app.kyc import parsers, registry, validators as v


def test_checksum_valid_for_whole_registry(app):
    from app.core.data import gstin_registry

    assert all(v.gstin_checksum_valid(g) for g in gstin_registry())


def test_checksum_rejects_single_change():
    assert v.gstin_checksum_valid("37NBLXS1145E1ZU")
    assert not v.gstin_checksum_valid("37NBLXS1145E1ZV")
    assert not v.gstin_checksum_valid("08YKZXS8189L1ZO")  # K06 as printed


def test_format_and_state_code():
    assert v.gstin_format_valid("27XUIXG0767D1ZP")
    assert v.gstin_state("27XUIXG0767D1ZP") == "Maharashtra"
    assert not v.gstin_format_valid("99XUIXG0767D1ZP")  # unknown state code
    assert not v.gstin_format_valid("27XUIXGO767D1ZP")  # letter O in a digit slot


def test_positional_coercion_k03_dotted_zero():
    assert v.coerce_gstin("27XUIXGO767D1ZP") == "27XUIXG0767D1ZP"
    assert v.coerce_gstin("O8YKZXS8189L1ZO") == "08YKZXS8189L1ZO"
    assert v.coerce_gstin("24X0RXG9365M1Z3") == "24XORXG9365M1Z3"  # K08: O read as 0 in a letter slot


def test_k10_confusable_j_resolved_by_registry(app):
    res = registry.resolve_gstin("27QHIXKO658U1ZL")
    assert res.status == "ocr_corrected"
    assert res.value == "27QHJXK0658U1ZL"
    assert res.record["status"] == "Active"


def test_k03_exact_after_coercion(app):
    res = registry.resolve_gstin("27XUIXGO767D1ZP")
    assert res.status == "exact" and res.value == "27XUIXG0767D1ZP"


def test_k06_typo_correction_suggested(app):
    res = registry.resolve_gstin("O8YKZXS8189L1Z0", ["Pooja Shah (Prop. Saffron Unisex Salon)"])
    assert res.status == "typo_suspected"
    assert res.value == "08YKZXS8189L1ZO"  # check char disambiguated by the suggestion
    assert res.suggestion == "08YKZXS5189L1ZO"
    assert res.suggestion_record["status"] == "Active"


def test_length_repair_spurious_glyph(app):
    res = registry.resolve_gstin("37ITHKXV5167L1ZS")  # K01: OCR inserted a 'T'
    assert res.value == "37IHKXV5167L1ZS"


def test_unknown_gstin_not_found(app):
    assert registry.resolve_gstin("37NBLXS1145E1ZV").status in ("not_found", "typo_suspected")
    assert registry.resolve_gstin("HELLO").status == "invalid_format"


def test_udyam_coercion_and_format():
    assert v.coerce_udyam("UDYAM- AP- O0-518677Z") == "UDYAM-AP-00-5186772"
    assert v.udyam_format_valid("UDYAM-AP-00-5186772")
    assert not v.udyam_format_valid("UDYAM-XX-00-5186772")
    assert v.udyam_state("UDYAM-TS-00-8751054") == "Telangana"


def test_udyam_search_same_city_only(app):
    assert registry.suggest_udyam("Balaji Realty LLP", "Kochi", "Kerala")["udyam_number"] == "UDYAM-KL-00-5521886"
    assert registry.suggest_udyam("Vindhya Tours & Travels", "Visakhapatnam", "Andhra Pradesh") is None


def test_syn_id_and_dates():
    assert v.coerce_syn_id("SYN-ID-3655I2") == "SYN-ID-365512"
    assert v.syn_id_valid("SYN-ID-365512")
    assert parsers.normalise_date("2029-03-O3") == "2029-03-03"
    assert parsers.normalise_date("03/03/2029") == "2029-03-03"
    assert parsers.normalise_digits("25,639") == "25639"


def test_wrapped_line_joining():
    assert parsers.join_wrapped(["Shop/Unit 216, Nehru Nagar, Visakhapatnam, An", "dhra Pradesh - 762071"]) == (
        "Shop/Unit 216, Nehru Nagar, Visakhapatnam, Andhra Pradesh - 762071")
    assert parsers.join_wrapped(["Shop/Unit 71, Market Yard, Jaipur, Rajasthan", "- 194057"]) == (
        "Shop/Unit 71, Market Yard, Jaipur, Rajasthan - 194057")
    assert parsers.join_wrapped(["..., Nagpur, Mahar", "ashtra - 411231"]).endswith("Maharashtra - 411231")
    assert parsers.join_wrapped(["PIN 4112", "31"]) == "PIN 411231"


def test_address_split_and_proprietor():
    parts = parsers.split_address("Shop/Unit 1, Tech Park Road, Visakhapatnam, Andhra Pradesh - 118383")
    assert parts == {"line": "Shop/Unit 1, Tech Park Road", "city": "Visakhapatnam", "state": "Andhra Pradesh",
                     "pin": "118383"}
    assert parsers.proprietor_of("Neha Kaur (Prop. Vindhya Tours & Travels)") == ("Neha Kaur",
                                                                                 "Vindhya Tours & Travels")


def test_decision_precedence():
    from app.kyc.decision import decide, make

    info = make("DOC_ROTATED", "m", "r")
    review = make("SIGNATORY_NOT_AUTHORISED", "m", "r")
    reupload = make("ADDRESS_PROOF_EXPIRED", "m", "r")
    reject = make("GSTIN_CANCELLED", "m", "r")
    assert decide([info]) == "APPROVED"
    assert decide([info, review]) == "MANUAL_REVIEW"
    assert decide([review, reupload]) == "NEEDS_REUPLOAD"
    assert decide([review, reupload, reject]) == "REJECTED"
