"""Advisor dialog + API (provider 'none': templates only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

SCENARIOS = json.loads((Path(__file__).parent / "fixtures" / "advisor_scenarios.json").read_text(encoding="utf-8")) \
    if (Path(__file__).parent / "fixtures" / "advisor_scenarios.json").exists() else []
API = "/api/v1/advisor"


def _start(client, lang="en", **kw):
    r = client.post(f"{API}/sessions", json={"language": lang, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _say(client, sid, text=None, qr=None):
    body = {"text": text} if text is not None else {"quick_reply_id": qr}
    r = client.post(f"{API}/sessions/{sid}/messages", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _ids(turn):
    return {ln["product_id"] for ln in turn["recommendation"]["lines"]}


def test_start_session_greets_and_asks_business(client):
    t = _start(client)
    assert t["session_id"].startswith("ADV-") and t["journey_id"]
    assert t["state"] == "ASK_BUSINESS"
    assert [m["kind"] for m in t["messages"]] == ["text", "question"]
    assert any(q["id"].startswith("bt:") for q in t["quick_replies"])
    assert "business_type" in t["missing_slots"]
    assert t["llm_used"] is False


def test_one_shot_full_scenario_recommends_immediately(client):
    t = _start(client)
    t = _say(client, t["session_id"], "I run a kirana store in Indore with 3 staff. We need UPI billing. "
                                      "Budget Rs 2000 a month, no GST yet.")
    assert t["state"] == "RECOMMENDED"
    assert t["recommendation"] and "P19" in _ids(t) and "P01" in _ids(t)
    rec_msg = t["messages"][-1]
    assert rec_msg["kind"] == "recommendation"
    assert "₹" in rec_msg["text"] and "GST" in rec_msg["text"]
    assert set(t["reasons_localized"]) >= _ids(t)
    j = client.get(f"/api/v1/journeys/{t['journey_id']}").json()
    assert "recommended" in json.dumps(j)


def test_multi_turn_reaches_recommendation_within_four_questions(client):
    t = _start(client)
    sid = t["session_id"]
    questions = sum(m["kind"] == "question" for m in t["messages"])
    for text in ["We are a dental clinic", "6 people, one clinic, in Pune", "Need WhatsApp for appointments",
                 "budget 4000, yes we have GST"]:
        t = _say(client, sid, text)
        questions += sum(m["kind"] == "question" for m in t["messages"])
        if t["recommendation"]:
            break
    assert t["recommendation"] is not None
    assert questions <= 4
    assert "P15" in _ids(t)


def test_unanswered_questions_are_not_repeated(client):
    t = _start(client)
    sid = t["session_id"]
    asked = 1
    for _ in range(6):
        t = _say(client, sid, "hmm")
        asked += sum(m["kind"] == "question" for m in t["messages"])
        if t["recommendation"]:
            break
    assert t["recommendation"] is not None and asked <= 4


def test_hindi_session_replies_in_devanagari(client):
    t = _start(client, "hi")
    t = _say(client, t["session_id"], "मेरी लखनऊ में किराने की दुकान है, दो लोग काम करते हैं। GST नंबर नहीं है, "
                                      "बजट 2000 रुपये है। UPI बिलिंग चाहिए।")
    assert t["language"] == "hi" and t["recommendation"]
    assert "महीना" in t["messages"][-1]["text"]


def test_script_switches_language(client):
    t = _start(client, "en")
    t = _say(client, t["session_id"], "சென்னையில் என் மருந்தகம் உள்ளது, மூன்று பேர் வேலை செய்கிறார்கள். GST உள்ளது.")
    assert t["language"] == "ta"


@pytest.fixture()
def rec_session(client):
    t = _start(client)
    t = _say(client, t["session_id"], "Pharmacy in Delhi, 4 staff, GST registered, need UPI billing and WhatsApp")
    assert t["recommendation"]
    return t


def test_refine_add_remove(client, rec_session):
    sid = rec_session["session_id"]
    t = _say(client, sid, "add 4 cameras")
    assert "P23" in _ids(t)
    cctv = next(ln for ln in t["recommendation"]["lines"] if ln["product_id"] == "P23")
    assert cctv["quantity"] == 4
    assert "added" in t["messages"][-1]["text"].lower()
    t = _say(client, sid, "remove WhatsApp")
    assert "P15" not in _ids(t)
    t = _say(client, sid, "actually add whatsapp back")
    assert "P15" in _ids(t)


def test_refine_cheaper_and_correction(client, rec_session):
    sid = rec_session["session_id"]
    before = rec_session["recommendation"]["monthly_total_inr"]
    t = _say(client, sid, "too expensive")
    assert t["recommendation"]["monthly_total_inr"] <= before
    t = _say(client, sid, "actually we have 12 employees")
    assert t["profile"]["employee_count"] == 12


def test_refine_explain_and_proceed(client, rec_session):
    sid = rec_session["session_id"]
    t = _say(client, sid, "what is SD-WAN?")
    assert t["messages"][-1]["kind"] == "explanation" and "branch" in t["messages"][-1]["text"].lower()
    t = _say(client, sid, qr="act:why")
    assert t["messages"][-1]["kind"] == "explanation"
    t = _say(client, sid, "get quote")
    assert t["done"] is True
    assert t["quote_preview"] is not None
    assert t["quote_preview"]["monthly_total_inr"] > 0
    assert {ln["product_id"] for ln in t["quote_preview"]["lines"]} == _ids(t)


def test_quick_replies_drive_the_flow(client):
    t = _start(client, "en")
    sid = t["session_id"]
    for qr in ["bt:Salon", "emp:3", "sites:1"]:
        t = _say(client, sid, qr=qr)
    t = _say(client, sid, "Mumbai")
    assert t["profile"]["city"] == "Mumbai"
    t = _say(client, sid, qr="need:wifi_guest")
    t = _say(client, sid, qr="gst:yes")
    assert t["recommendation"] and "P22" in _ids(t)


def test_patch_profile_and_resume(client):
    t = _start(client)
    sid = t["session_id"]
    r = client.patch(f"{API}/sessions/{sid}/profile", json={"business_type": "CA firm", "employee_count": 12,
                                                             "city": "Pune", "has_gstin": True})
    assert r.status_code == 200
    t = r.json()
    assert t["recommendation"] is not None and t["state"] == "RECOMMENDED"
    g = client.get(f"{API}/sessions/{sid}").json()
    assert g["recommendation"] is not None and len(g["messages"]) >= 3
    assert client.get(f"{API}/sessions/ADV-NOPE").status_code == 404


def test_explain_endpoint_and_languages(client):
    r = client.post(f"{API}/explain", json={"product_id": "P10", "language": "hi"})
    assert r.status_code == 200 and "SD-WAN" in r.json()["text"]
    r = client.post(f"{API}/explain", json={"product_id": "P23", "language": "ta"})
    assert r.status_code == 200 and r.json()["text"]
    assert client.post(f"{API}/explain", json={"product_id": "P99", "language": "en"}).status_code == 404
    langs = client.get(f"{API}/languages").json()
    assert len(langs) == 10


def test_transcript_is_redacted(client, db):
    from app.advisor.models import AdvisorSession

    t = _start(client)
    _say(client, t["session_id"], "My GSTIN is 27AAPFU0939F1ZV and phone 9876543210")
    s = db.get(AdvisorSession, t["session_id"])
    dump = json.dumps(s.transcript)
    assert "27AAPFU0939F1ZV" not in dump and "9876543210" not in dump


def test_partner_attribution_is_safe(client):
    t = _start(client, partner_code="UNKNOWN-PARTNER", assisted=True)
    assert t["session_id"]


def _check(rec, expect):
    ids = {ln["product_id"] for ln in rec["lines"]}
    blocked = {b["product_id"] for b in rec["blocked"]}
    for p in expect.get("must_include", []):
        assert p in ids, (p, ids)
    for p in expect.get("must_exclude", []):
        assert p not in ids, (p, ids)
    for p in expect.get("must_block", []):
        assert p in blocked, (p, blocked)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenarios_multi_turn(client, scenario):
    lang = scenario.get("language", "en").split("-")[0]
    t = _start(client, lang)
    for u in scenario["utterances"]:
        t = _say(client, t["session_id"], u)
    if not t["recommendation"]:
        t = _say(client, t["session_id"], qr="act:recommend")
    _check(t["recommendation"], scenario["expect"])


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenarios_one_shot(client, scenario):
    lang = scenario.get("language", "en").split("-")[0]
    t = _start(client, lang)
    t = _say(client, t["session_id"], " ".join(scenario["utterances"]))
    if not t["recommendation"]:
        t = _say(client, t["session_id"], qr="act:recommend")
    _check(t["recommendation"], scenario["expect"])


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenarios_structured_profile(client, scenario):
    """Quick-reply / chip path: the structured profile via PATCH gives the same result."""
    t = _start(client, scenario.get("language", "en").split("-")[0])
    body = {k: v for k, v in scenario["profile"].items()}
    body["recommend_now"] = True
    t = client.patch(f"{API}/sessions/{t['session_id']}/profile", json=body).json()
    _check(t["recommendation"], scenario["expect"])


# --- asking again / checking implausible answers -----------------------------------------------
def _questions(turn):
    return [m["text"] for m in turn["messages"] if m["kind"] == "question"]


def _texts(turn):
    return [m["text"] for m in turn["messages"]]


def test_mic_check_is_answered_and_the_business_question_repeated(client):
    sid = _start(client)["session_id"]
    for said in ("i am audible", "can you hear me", "Am I audible?"):  # never a business, never moves the flow on
        t = _say(client, sid, said)
        assert t["profile"]["business_type"] is None and t["state"] == "ASK_BUSINESS"
        assert "I can hear you clearly" in _texts(t)[0]
        assert "what kind of business" in _questions(t)[-1]
        assert any(q["id"].startswith("bt:") for q in t["quick_replies"])
        assert t["recommendation"] is None and t["llm_used"] is False


# --- small talk: greetings, mic checks, "who are you", thanks --------------------------------------
def test_greetings_and_questions_about_the_advisor_never_skip_a_question(client):
    sid = _start(client)["session_id"]
    for said, reply in [("HELLO", "Hello! Nice to meet you."), ("hello?", "Hello!"), ("who are you?", "I'm Udyam Sathi"),
                        ("what can you do", "I'm Udyam Sathi"), ("thanks", "You're welcome!")]:
        t = _say(client, sid, said)
        assert reply in _texts(t)[0], (said, _texts(t))
        assert t["state"] == "ASK_BUSINESS" and t["recommendation"] is None, said
        assert "what kind of business" in _questions(t)[-1]
    t = _say(client, sid, "I run a kirana store in Indore with 3 staff")  # the conversation carries on normally
    assert t["profile"]["business_type"] == "Kirana store" and t["profile"]["city"] == "Indore"


def test_small_talk_mid_flow_repeats_the_open_question_without_its_lead_in(client):
    sid = _start(client)["session_id"]
    t = _say(client, sid, "kirana store")
    assert t["state"] == "ASK_SCALE"
    t = _say(client, sid, "hello, can you hear me?")
    assert t["state"] == "ASK_SCALE" and "I can hear you clearly" in _texts(t)[0]
    assert "How many people" in _questions(t)[-1] and not _questions(t)[-1].startswith("Thanks!")
    assert any(q["id"].startswith("emp:") for q in t["quick_replies"])


def test_small_talk_during_the_staff_count_check_keeps_the_check_open(client):
    sid = _start(client)["session_id"]
    _say(client, sid, "kirana store")
    _say(client, sid, "426 people")
    t = _say(client, sid, "hello")
    assert "426 people" in _questions(t)[-1]
    assert [q["id"] for q in t["quick_replies"]] == ["emp:426", "emp:5", "act:emp_no"]
    assert _say(client, sid, qr="emp:5")["profile"]["employee_count"] == 5


def test_thanks_after_a_plan_keeps_the_plan(client, rec_session):
    sid = rec_session["session_id"]
    t = _say(client, sid, "thank you so much!")
    assert _texts(t)[:2] == ["You're welcome!", "Whenever you're ready, tap Get quote, or tell me what to change in the plan."]
    assert _ids(t) == _ids(rec_session) and any(q["id"] == "act:quote" for q in t["quick_replies"])
    t = _say(client, sid, "who are you?")  # used to be read as "explain the plan"
    assert "I'm Udyam Sathi" in _texts(t)[0] and _ids(t) == _ids(rec_session)


def test_small_talk_is_answered_in_the_chat_language(client):
    sid = _start(client, "hi")["session_id"]
    t = _say(client, sid, "क्या आप मुझे सुन सकते हैं?")
    assert "सुन पा रहा हूँ" in _texts(t)[0] and t["state"] == "ASK_BUSINESS"
    t = _say(client, sid, "namaste ji")
    assert _texts(t)[0].startswith("नमस्ते!")


def test_a_greeting_with_business_details_is_a_normal_answer(client):
    sid = _start(client)["session_id"]
    t = _say(client, sid, "Hello, I run a pharmacy in Lucknow with 4 staff")
    assert t["profile"]["business_type"] == "Pharmacy" and t["profile"]["city"] == "Lucknow"
    assert not any("Nice to meet you" in x for x in _texts(t))


def test_large_staff_count_is_checked_and_a_misheard_range_is_offered(client):
    sid = _start(client)["session_id"]
    _say(client, sid, "kirana store")
    t = _say(client, sid, "426 people")
    assert t["profile"]["employee_count"] is None
    assert "426 people" in _questions(t)[-1]
    assert [q["id"] for q in t["quick_replies"]] == ["emp:426", "emp:5", "act:emp_no"]
    assert t["quick_replies"][1]["label"] == "4–6"
    t = _say(client, sid, qr="emp:5")
    assert t["profile"]["employee_count"] == 5
    assert "Which city" in _questions(t)[-1]  # the city was never given: asked once more


def test_staff_check_yes_no_and_correction(client):
    sid = _start(client)["session_id"]
    _say(client, sid, "textile factory in Surat")
    t = _say(client, sid, "250 workers")
    assert t["profile"]["employee_count"] is None
    t = _say(client, sid, "yes")
    assert t["profile"]["employee_count"] == 250

    sid = _start(client)["session_id"]
    _say(client, sid, "kirana store in Indore")
    _say(client, sid, "426 people")
    t = _say(client, sid, "no")
    assert t["profile"]["employee_count"] is None and "how many people" in _questions(t)[-1].lower()
    t = _say(client, sid, "5")
    assert t["profile"]["employee_count"] == 5

    sid = _start(client)["session_id"]
    _say(client, sid, "kirana store in Indore")
    _say(client, sid, "426 people")
    t = _say(client, sid, "sorry, 6 people")
    assert t["profile"]["employee_count"] == 6


def test_small_staff_counts_are_not_checked(client):
    sid = _start(client)["session_id"]
    _say(client, sid, "dental clinic")
    t = _say(client, sid, "6 people, one clinic, in Pune")
    assert t["profile"]["employee_count"] == 6 and t["state"] == "ASK_CONNECTIVITY"


def test_no_is_not_saved_as_a_need(client):
    sid = _start(client)["session_id"]
    _say(client, sid, "salon in Delhi, 4 people")
    t = _say(client, sid, "no")
    assert t["profile"]["pain_points"] == [] and t["state"] == "ASK_BUDGET_REG"


def test_hindi_staff_check(client):
    sid = _start(client, "hi")["session_id"]
    _say(client, sid, "किराना दुकान")
    t = _say(client, sid, "426 लोग")
    assert "426" in _questions(t)[-1] and "पक्का" in _questions(t)[-1]
    t = _say(client, sid, "हाँ")
    assert t["profile"]["employee_count"] == 426
