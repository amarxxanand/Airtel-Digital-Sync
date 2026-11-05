"""Quote PDF in all 10 languages + product explanations: coverage, fonts, HarfBuzz shaping."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf
import pytest
import uharfbuzz as hb
from reportlab.pdfbase import pdfmetrics

from app.quote import service
from app.quote.pdf import render_quote_pdf
from app.quote.pdf_text import FONT_DIR, LANG_FAMILY, font_name, runs
from app.schemas.commerce import CartLine
from app.schemas.common import BusinessProfile
from tests.test_whatsapp_flow import _ids, _send

I18N = Path(__file__).resolve().parents[1] / "app" / "advisor" / "i18n"
LANGS = ["en", "hi", "mr", "gu", "ta", "te", "kn", "bn", "pa", "ml"]
STRINGS = {lang: json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8")) for lang in LANGS}
BLOCK = {"Devanagari": (0x0900, 0x097F), "Bengali": (0x0980, 0x09FF), "Gurmukhi": (0x0A00, 0x0A7F),
         "Gujarati": (0x0A80, 0x0AFF), "Tamil": (0x0B80, 0x0BFF), "Telugu": (0x0C00, 0x0C7F),
         "Kannada": (0x0C80, 0x0CFF), "Malayalam": (0x0D00, 0x0D7F)}
PROFILE = {"business_name": "Sharma Kirana", "business_type": "Kirana store", "city": "Lucknow",
           "employee_count": 4, "num_sites": 1, "has_gstin": True}


def _placeholders(s: str) -> list[str]:
    return sorted(re.findall(r"\{(\w+)\}", s))


def _fonts(pdf: bytes) -> set[str]:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    return {f[3].split("+")[-1] for page in doc for f in page.get_fonts()}


def test_every_language_explains_every_product():
    for lang in LANGS:
        missing = [k for k in (f"explain.P{i:02d}" for i in range(1, 26)) if k not in STRINGS[lang]]
        assert not missing, (lang, missing)


def test_pdf_strings_complete_with_matching_placeholders():
    en = {k: v for k, v in STRINGS["en"].items() if k.startswith("pdf.")}
    assert len(en) > 50
    for lang in LANGS[1:]:
        for key, value in en.items():
            assert key in STRINGS[lang], (lang, key)
            assert _placeholders(STRINGS[lang][key]) == _placeholders(value), (lang, key)


def test_indian_script_strings_shape_cleanly():
    """No missing glyph (.notdef) and no dotted circle (a vowel sign or virama without a base: a typo)."""
    fonts: dict[str, tuple[hb.Font, int | None]] = {}
    for lang in LANGS[1:]:
        for key, value in STRINGS[lang].items():
            for family, chunk in runs(value):
                if not family:
                    continue
                if family not in fonts:
                    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(FONT_DIR / f"NotoSans{family}-Regular.ttf"))))
                    fonts[family] = (font, font.get_nominal_glyph(0x25CC))
                font, dotted = fonts[family]
                buf = hb.Buffer()
                buf.add_str(chunk)
                buf.guess_segment_properties()
                hb.shape(font, buf, {})
                gids = [g.codepoint for g in buf.glyph_infos]
                assert 0 not in gids and dotted not in gids, (lang, key, chunk)


def test_shaping_engine_is_installed():
    # Without uharfbuzz ReportLab silently draws unshaped (broken) Indian text.
    assert pdfmetrics.getFont(font_name("Devanagari")).shapable


def test_mixed_script_runs():
    assert runs("पहला बिल: Rs. 1,234") == [("Devanagari", "पहला बिल: "), ("", "Rs. 1,234")]
    # ZWNJ and the danda take the surrounding script's font; spaces/digits join a neighbouring run
    tel = "ఫైబర్‌"
    assert runs(f"Biz Fibre 100 {tel} (1 Gbps)।") == [
        ("", "Biz Fibre 100 "), ("Telugu", f"{tel} (1 "), ("", "Gbps)"), ("Telugu", "।")]
    assert runs("Plain English · Rs. 10") == [("", "Plain English · Rs. 10")]


@pytest.mark.parametrize("lang", LANGS)
def test_quote_pdf_in_every_language(client, lang):
    body = {"profile": PROFILE, "contract_months": 12,
            "lines": [{"product_id": "P01"}, {"product_id": "P09"}, {"product_id": "P23", "quantity": 2}]}
    qid = client.post("/api/v1/quotes", json=body).json()["quote_id"]
    r = client.get(f"/api/v1/quotes/{qid}/pdf", params={"lang": lang})
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    text = pymupdf.open(stream=r.content, filetype="pdf")[0].get_text()
    assert "Rs. " in text and qid in text
    if lang == "en":
        assert _fonts(r.content) <= {"Helvetica", "Helvetica-Bold"}
        assert "You pay every month" in text and "Biz Fibre 100" in text
    else:
        family = LANG_FAMILY[lang]
        assert {f"NotoSans{family}-Regular", f"NotoSans{family}-Bold"} <= _fonts(r.content)
        lo, hi = BLOCK[family]
        assert sum(lo <= ord(ch) <= hi for ch in text) > 200  # labels really are in the script


def test_unknown_language_falls_back_to_english(client):
    qid = client.post("/api/v1/quotes", json={"profile": PROFILE, "lines": [{"product_id": "P01"}]}).json()["quote_id"]
    r = client.get(f"/api/v1/quotes/{qid}/pdf", params={"lang": "xx"})
    assert r.status_code == 200 and _fonts(r.content) <= {"Helvetica", "Helvetica-Bold"}


def test_long_quote_spills_terms_to_a_second_page_instead_of_overlapping():
    profile = BusinessProfile(business_name="Patil Engineering Works", business_type="Manufacturing unit",
                              city="Pune", employee_count=40, num_sites=3, has_gstin=True)
    q = service.price_cart(profile, [CartLine(product_id=f"P{i:02d}") for i in range(1, 26)], 24)
    for lang in ("en", "ml", "ta"):
        doc = pymupdf.open(stream=render_quote_pdf(q, lang), filetype="pdf")
        assert doc.page_count in (1, 2)
        assert all(page.get_text().strip() for page in doc)


def test_whatsapp_quote_pdf_follows_chat_language(client):
    wa = "919800000011"
    _send(client, wa, text="Hi")
    _send(client, wa, reply_id="lang:hi")
    _send(client, wa, reply_id="bt:Kirana store")
    _send(client, wa, text="3 people, 1 shop, Indore")
    _send(client, wa, reply_id="need:upi_pos")
    msgs = _send(client, wa, reply_id="gst:no")
    assert "wa:quote" in _ids(msgs)
    doc = next(m for m in _send(client, wa, reply_id="wa:quote") if m["type"] == "document")
    link = doc["document"]["link"]
    assert link.endswith("/pdf?lang=hi")
    pdf = client.get(link[link.index("/api/v1/"):])
    assert pdf.status_code == 200 and "NotoSansDevanagari-Regular" in _fonts(pdf.content)
