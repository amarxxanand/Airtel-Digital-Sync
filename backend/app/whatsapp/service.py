"""WhatsApp Business simulator backend. OWNERSHIP: advisor agent.

Inbound {wa_id, text?, reply_id?} -> outbound payloads shaped like the
WhatsApp Cloud API (text | interactive.button | interactive.list | document).
Reuses the advisor dialog (channel='whatsapp'); product choice and prices
come from the deterministic catalogue/quote services.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advisor import nlg, nlu
from app.advisor import service as advisor_service
from app.advisor.models import AdvisorSession
from app.advisor.schemas import AdvisorTurn, QuickReply
from app.core.config import get_settings
from app.core.events import get_journey
from app.core.ids import new_id
from app.core.privacy import hash_pii, mask_phone, redact_text
from app.orders import service as orders_service
from app.quote import service as quote_service
from app.schemas.commerce import Recommendation
from app.schemas.common import LANGUAGES, BusinessProfile, CartLine
from app.whatsapp.models import WhatsAppConversation

log = logging.getLogger("app.whatsapp")

MAX_BUTTONS, BUTTON_TITLE, ROW_TITLE, ROW_DESC, MAX_ROWS, BODY_MAX = 3, 20, 24, 72, 10, 1024
_GREETING = re.compile(r"^\s*(?:hi+|hello|hey|namaste|namaskar|start|restart|menu|hii+|vanakkam|नमस्ते|नमस्कार|"
                       r"வணக்கம்|নমস্কার|નમસ્તે|నమస్తే|ನಮಸ್ಕಾರ|ਸਤ ਸ੍ਰੀ ਅਕਾਲ|നമസ്കാരം)\s*[!.]*\s*$", re.I)
_LANG_CMD = re.compile(r"^\s*(?:language|lang|bhasha|भाषा)\s*$", re.I)
_TRACK = re.compile(r"\b(?:track|status|where is my order|order status)\b|ट्रैक|स्थिति", re.I)
_KYC = re.compile(r"\bkyc\b", re.I)


# ---------------------------------------------------------------------------
# Payload builders (Cloud API shapes)
# ---------------------------------------------------------------------------
def _clip(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def text_msg(body: str) -> dict:
    return {"type": "text", "text": {"body": _clip(body, 4096)}}


def buttons_msg(body: str, buttons: list[tuple[str, str]]) -> dict:
    return {"type": "interactive", "interactive": {
        "type": "button", "body": {"text": _clip(body, BODY_MAX)},
        "action": {"buttons": [{"type": "reply", "reply": {"id": bid, "title": _clip(title, BUTTON_TITLE)}}
                               for bid, title in buttons[:MAX_BUTTONS]]}}}


def list_msg(body: str, button: str, section: str, rows: list[tuple[str, str, str]]) -> dict:
    return {"type": "interactive", "interactive": {
        "type": "list", "body": {"text": _clip(body, BODY_MAX)},
        "action": {"button": _clip(button, BUTTON_TITLE), "sections": [{
            "title": _clip(section, ROW_TITLE),
            "rows": [{"id": rid, "title": _clip(title, ROW_TITLE), "description": _clip(desc, ROW_DESC)}
                     for rid, title, desc in rows[:MAX_ROWS]]}]}}}


def document_msg(link: str, filename: str, caption: str) -> dict:
    return {"type": "document", "document": {"link": link, "filename": filename, "caption": _clip(caption, 1024)}}


def _chips_msg(body: str, chips: list[QuickReply], lang: str) -> dict:
    if len(chips) <= MAX_BUTTONS and all(len(c.label) <= BUTTON_TITLE for c in chips):
        return buttons_msg(body, [(c.id, c.label) for c in chips])
    rows = [(c.id, c.label, c.label if len(c.label) > ROW_TITLE else "") for c in chips]
    return list_msg(body, nlg.t(lang, "wa.choose"), nlg.t(lang, "wa.options"), rows)


def _language_list(lang: str = "en") -> dict:
    rows = [(f"lang:{code}", v["native"], v["name"]) for code, v in LANGUAGES.items()]
    return list_msg(nlg.t(lang, "wa.welcome"), nlg.t(lang, "wa.choose_lang"), nlg.t(lang, "wa.lang_section"), rows)


# ---------------------------------------------------------------------------
# Conversation storage
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wa_hash(wa_id: str) -> str:
    return hash_pii(re.sub(r"\D", "", wa_id or "") or wa_id) or ""


def _get_conv(db: Session, wa_id: str) -> WhatsAppConversation | None:
    return db.scalars(select(WhatsAppConversation).where(WhatsAppConversation.wa_hash == _wa_hash(wa_id))).first()


def _get_or_create(db: Session, wa_id: str, partner_code: str | None = None) -> tuple[WhatsAppConversation, bool]:
    conv = _get_conv(db, wa_id)
    if conv is not None:
        return conv, False
    digits = re.sub(r"\D", "", wa_id or "")
    masked = mask_phone(digits[-10:]) if len(digits) >= 10 else ("****" + digits[-2:] if digits else "****")
    conv = WhatsAppConversation(id=new_id("WA"), wa_hash=_wa_hash(wa_id), wa_masked=masked or "****",
                                language="en", stage="lang", history=[], partner_code=partner_code)
    db.add(conv)
    db.flush()
    return conv, True


def _log(conv: WhatsAppConversation, direction: str, payload: dict) -> None:
    conv.history = [*(conv.history or []), {"dir": direction, "ts": _now(), "payload": payload}]


# ---------------------------------------------------------------------------
# Turn -> outbound messages
# ---------------------------------------------------------------------------
def _turn_messages(turn: AdvisorTurn, lang: str) -> list[dict]:
    out: list[dict] = []
    msgs = list(turn.messages)
    has_rec = turn.recommendation is not None and turn.state in ("RECOMMENDED", "REFINE") and not turn.done
    if has_rec:
        for m in msgs:
            out.append(text_msg(m.text))
        out.append(buttons_msg(nlg.t(lang, "wa.rec_buttons"), [
            ("wa:quote", nlg.t(lang, "wa.btn_quote")), ("wa:change", nlg.t(lang, "wa.btn_change")),
            ("wa:expert", nlg.t(lang, "wa.btn_expert"))]))
        return out
    chips = list(turn.quick_replies)
    if chips and msgs and msgs[-1].kind == "question" and len(msgs[-1].text) <= BODY_MAX:
        for m in msgs[:-1]:
            out.append(text_msg(m.text))
        out.append(_chips_msg(msgs[-1].text, chips, lang))
    else:
        for m in msgs:
            out.append(text_msg(m.text))
        if chips and not turn.done:
            out.append(_chips_msg(nlg.t(lang, "wa.rec_buttons"), chips, lang))
    return out


# ---------------------------------------------------------------------------
# Flow
# ---------------------------------------------------------------------------
def inbound(db: Session, wa_id: str, text: str | None = None, reply_id: str | None = None,
            partner_code: str | None = None) -> list[dict]:
    if not (wa_id or "").strip():
        raise HTTPException(status_code=422, detail="wa_id is required")
    conv, created = _get_or_create(db, wa_id, partner_code)
    _log(conv, "in", {"text": redact_text(text)} if text else {"reply_id": reply_id})
    try:
        out = _route(db, conv, created, (text or "").strip(), (reply_id or "").strip())
    except HTTPException:
        raise
    except Exception:
        log.exception("whatsapp turn failed")
        out = [text_msg(nlg.t(conv.language, "error"))]
    for m in out:
        _log(conv, "out", m)
    db.commit()
    return out


def _route(db: Session, conv: WhatsAppConversation, created: bool, text: str, reply_id: str) -> list[dict]:
    lang = conv.language
    if reply_id.startswith("lang:"):
        code = nlg.norm_lang(reply_id[5:])
        return _start_advisor(db, conv, code, None)
    if (created and (not text or _GREETING.match(text))) or (text and (_GREETING.match(text) or _LANG_CMD.match(text))
                                                            and conv.stage == "lang"):
        return [_language_list(lang)]
    if text and _LANG_CMD.match(text):
        return [_language_list(lang)]
    if conv.stage == "lang" or not conv.session_id:
        detected = nlu.detect_language(text) if text else None
        code = detected if detected and detected != "en" else lang
        return _start_advisor(db, conv, code, text or None)
    if reply_id == "wa:quote" or (text and conv.stage == "advisor" and _quote_word(text) and _has_rec(db, conv)):
        return _send_quote(db, conv)
    if reply_id == "wa:change":
        return _change(db, conv)
    if reply_id == "wa:expert":
        return _advisor_turn(db, conv, quick_reply_id="act:expert")
    if reply_id == "wa:kyc" or (text and _KYC.search(text) and conv.quote_id):
        return _send_kyc(db, conv)
    if reply_id == "wa:track" or (text and _TRACK.search(text)):
        return _track(db, conv)
    if text and _GREETING.match(text):
        return [_language_list(lang)]
    if reply_id:
        return _advisor_turn(db, conv, quick_reply_id=reply_id)
    return _advisor_turn(db, conv, text=text)


def _quote_word(text: str) -> bool:
    from app.advisor.dialog import _PROCEED

    return bool(_PROCEED.search(nlu.normalize(text)))


def _start_advisor(db: Session, conv: WhatsAppConversation, lang: str, text: str | None) -> list[dict]:
    conv.language = lang
    turn = advisor_service.start_session(db, language=lang, channel="whatsapp", partner_code=conv.partner_code)
    conv.session_id, conv.journey_id, conv.stage, conv.quote_id = turn.session_id, turn.journey_id, "advisor", None
    out = _turn_messages(turn, lang)
    if text:
        turn = advisor_service.handle_message(db, turn.session_id, text=text)
        conv.language = turn.language
        out = [out[0]] if out and out[0]["type"] == "text" else []
        out += _turn_messages(turn, turn.language)
    return out


def _advisor_turn(db: Session, conv: WhatsAppConversation, text: str | None = None,
                  quick_reply_id: str | None = None) -> list[dict]:
    turn = advisor_service.handle_message(db, conv.session_id, text=text or None, quick_reply_id=quick_reply_id)
    conv.language = turn.language
    if turn.done and turn.recommendation is not None:
        # "proceed / get quote" typed in chat: create the real quote right away
        return _turn_messages(turn, turn.language)[:1] + _send_quote(db, conv)
    return _turn_messages(turn, turn.language)


def _session(db: Session, conv: WhatsAppConversation) -> AdvisorSession | None:
    return advisor_service.get_session(db, conv.session_id) if conv.session_id else None


def _has_rec(db: Session, conv: WhatsAppConversation) -> bool:
    s = _session(db, conv)
    return bool(s and s.last_recommendation)


def _send_quote(db: Session, conv: WhatsAppConversation) -> list[dict]:
    lang = conv.language
    s = _session(db, conv)
    if s is None or not s.last_recommendation:
        return [text_msg(nlg.t(lang, "wa.no_rec"))]
    rec = Recommendation.model_validate(s.last_recommendation)
    profile = BusinessProfile.model_validate(s.profile or {})
    q = quote_service.create_quote(
        db, journey_id=conv.journey_id, profile=profile,
        lines=[CartLine(product_id=ln.product_id, quantity=ln.quantity) for ln in rec.lines],
        contract_months=rec.contract_months, partner_code=s.partner_code or conv.partner_code)
    conv.quote_id, conv.stage = q.quote_id, "quoted"
    base = get_settings().public_base_url.rstrip("/")
    pdf_path = f"/api/v1/quotes/{q.quote_id}/pdf" + (f"?lang={lang}" if lang != "en" else "")
    web = f"{base}/quote/?id={q.quote_id}"
    caption = nlg.t(lang, "wa.quote_caption", quote_id=q.quote_id, monthly=nlg.inr(q.monthly_total_inr),
                    first_bill=nlg.inr(q.first_bill_inr), valid_until=q.valid_until.isoformat())
    return [
        document_msg(f"{base}{pdf_path}", f"Accel-Business-Quote-{q.quote_id}.pdf", caption),
        buttons_msg(nlg.t(lang, "wa.quote_links", url=web), [
            ("wa:kyc", nlg.t(lang, "wa.btn_kyc")), ("wa:change", nlg.t(lang, "wa.btn_change")),
            ("wa:expert", nlg.t(lang, "wa.btn_expert"))]),
    ]


def _change(db: Session, conv: WhatsAppConversation) -> list[dict]:
    from app.advisor.dialog import chips_for

    lang = conv.language
    s = _session(db, conv)
    if s is None or not s.last_recommendation:
        return [text_msg(nlg.t(lang, "wa.no_rec"))]
    conv.stage = "advisor"
    rec = Recommendation.model_validate(s.last_recommendation)
    chips = chips_for("recommended", BusinessProfile.model_validate(s.profile or {}), lang, rec)
    chips = [c for c in chips if c.id != "act:quote"]
    return [_chips_msg(nlg.t(lang, "wa.change"), chips, lang)]


def _send_kyc(db: Session, conv: WhatsAppConversation) -> list[dict]:
    lang = conv.language
    if not conv.quote_id:
        return _send_quote(db, conv)
    try:
        quote_service.accept_quote(db, conv.quote_id)
    except Exception as exc:  # already accepted / invalid: the KYC page will show the state
        log.info("accept_quote skipped: %s", type(exc).__name__)
    conv.stage = "kyc"
    base = get_settings().public_base_url.rstrip("/")
    url = f"{base}/kyc/?journey={conv.journey_id}&quote={conv.quote_id}"
    return [buttons_msg(nlg.t(lang, "wa.kyc", url=url), [("wa:track", nlg.t(lang, "wa.btn_track"))])]


def _track(db: Session, conv: WhatsAppConversation) -> list[dict]:
    lang = conv.language
    j = get_journey(db, conv.journey_id)
    order_id = getattr(j, "order_id", None) if j else None
    if not order_id:
        return [text_msg(nlg.t(lang, "wa.no_order"))]
    try:
        o = orders_service.get_order(db, order_id)
        summary = orders_service.get_order_summary_by_token(db, o.tracking_token) if o else None
    except Exception:
        log.exception("order lookup failed")
        summary = None
    if summary is None:
        return [text_msg(nlg.t(lang, "wa.no_order"))]
    return [text_msg(nlg.t(lang, "wa.order", order_id=summary.order_id, status=summary.status.replace("_", " "),
                           eta=summary.eta_date.isoformat(), url=summary.tracking_url))]


def conversation(db: Session, wa_id: str) -> dict[str, Any]:
    conv = _get_conv(db, wa_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {
        "conversation_id": conv.id, "wa_id_masked": conv.wa_masked, "session_id": conv.session_id,
        "journey_id": conv.journey_id, "language": conv.language, "stage": conv.stage, "quote_id": conv.quote_id,
        "messages": conv.history or [],
    }
