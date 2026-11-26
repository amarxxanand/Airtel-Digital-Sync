"""Advisor dialog state machine. OWNERSHIP: advisor agent.

GREETING -> ASK_BUSINESS (Q1) -> ASK_SCALE (Q2) -> ASK_CONNECTIVITY (Q3) ->
ASK_BUDGET_REG (Q4) -> RECOMMENDED -> REFINE.

Only missing question groups are asked, each at most once (so <= 4
questions); a message that already carries the critical slots goes straight
to a recommendation. Small talk ("hello", "can you hear me", "who are you",
"thanks") is answered in kind and the open question repeated; it is never
taken as an answer or a skip. Product choice always comes from
``catalogue.service.recommend``; the LLM (optional) only fills slot gaps and
polishes wording.
"""

from __future__ import annotations

import copy
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

from app.advisor import nlg, nlu
from app.advisor.schemas import ChatMessage, QuickReply
from app.catalogue import service as catalogue_service
from app.catalogue.recommender import plan_for, spend_comparison
from app.core.data import products
from app.quote import service as quote_service
from app.schemas.commerce import QuoteOut, Recommendation
from app.schemas.common import BusinessProfile, CartLine

log = logging.getLogger("app.advisor.dialog")

GROUPS = ("business", "scale", "connectivity", "budget_reg")
STATE_OF = {"business": "ASK_BUSINESS", "scale": "ASK_SCALE", "connectivity": "ASK_CONNECTIVITY",
            "budget_reg": "ASK_BUDGET_REG"}
GROUP_OF_STATE = {v: k for k, v in STATE_OF.items()}
EXPECTING = {
    "business": ["business_type"],
    "scale": ["employee_count", "num_sites", "city"],
    "connectivity": [],
    "budget_reg": ["monthly_budget_inr", "has_gstin"],
}
CRITICAL = ("business_type", "employee_count", "city", "has_gstin")
# Staff counts this large are checked with the owner before use: speech-to-text hears "4 to 6" as "426".
EMP_CONFIRM_AT = 100
# Large hosted models: trusted to rephrase replies and to infer needs. Local 3B models are not.
HOSTED_PROVIDERS = ("anthropic", "bedrock", "gemini")
# On-host encoders: extract slots only (no text generation). Trusted for needs only when the model card says the
# model passed the needs-precision gate on held-out data (LocalNluProvider.trusts_needs).
ENCODER_PROVIDERS = ("local_nlu",)

NEED_PRODUCTS: dict[str, tuple[str, ...]] = {
    "upi_pos": ("P19",), "cctv": ("P23",), "whatsapp": ("P15",), "email": ("P16",), "backup": ("P17",),
    "wifi_guest": ("P22",), "failover": ("P09",), "calling": ("P12",), "tollfree": ("P13",), "sms": ("P14",),
    "website": ("P18",), "fleet": ("P25",), "iot": ("P24",), "security": ("P20",), "firewall": ("P21",),
    "static_ip": ("P11",), "multi_site_network": ("P10",), "high_speed": ("P02", "P03"),
    "dedicated_line": ("P05", "P06"), "mobile": ("P07", "P08"),
}
PRODUCT_NEED = {pid: tag for tag, pids in NEED_PRODUCTS.items() for pid in pids}
BASES = ("P01", "P02", "P03", "P04", "P05", "P06")
QTY_SLOT_OF = {"P23": "cameras", "P19": "pos_counters", "P25": "vehicles", "P24": "machines",
               "P16": "email_users", "P20": "devices", "P07": "mobile_lines", "P08": "mobile_lines"}

# --- refine intents ---------------------------------------------------------------------
_PROCEED = re.compile(
    r"\b(?:proceed|get (?:a |the |my )?quote|quote|quotation|go ahead|book it|book now|confirm|let'?s do it|"
    r"finali[sz]e|sign me up|buy|order now|aage badho|kotation|kotesan)\b|कोटेशन|आगे बढ़|बुक कर|ठीक है आगे|"
    r"கோட்|விலைப்புள்ளி|কোট|কোটেশন|ક્વોટ|કોટેશન|కోట్|కొటేషన్|ಕೋಟ್|ಕೊಟೇಶನ್|ਕੋਟ|ਕੋਟੇਸ਼ਨ|ക്വോട്ട്|ക്വട്ടേഷൻ"
)
_CHEAPER = re.compile(
    r"\b(?:cheaper|too (?:expensive|costly|much)|expensive|costly|reduce (?:the )?(?:cost|price|bill)|lower (?:the )?"
    r"(?:cost|price)|less money|save money|budget (?:is )?(?:less|low|tight)|sasta|saste|mehenga|mehnga|kam karo)\b|"
    r"सस्ता|महंगा|महँगा|कम करो|स्वस्त|महाग|மலிவு|விலை அதிகம்|সস্তা|দাম বেশি|સસ્તું|મોંઘું|తక్కువ ధర|ఖరీదు|"
    r"ಕಡಿಮೆ ಬೆಲೆ|ದುಬಾರಿ|ਸਸਤਾ|ਮਹਿੰਗਾ|വില കുറഞ്ഞ|വില കൂടുതൽ"
)
_EXPLAIN = re.compile(
    r"\b(?:why|what is|what's|whats|what does|explain|meaning of|tell me about|how does|kya hai|kyu|kyon|matlab)\b|"
    r"क्या है|क्यों|मतलब|का\?|काय आहे|का हवे|என்ன|ஏன்|কী|কেন|શું છે|કેમ|ఏమిటి|ఎందుకు|ಏನು|ಏಕೆ|ਕੀ ਹੈ|ਕਿਉਂ|എന്താണ്|എന്തിന്|\?$"
)
_REMOVE = re.compile(
    r"\b(?:remove|drop|delete|without|no need|don'?t need|do not need|dont want|don'?t want|skip|exclude|take out|"
    r"hatao|hata do|nahi chahiye|nahin chahiye|mat do)\b|हटा|नहीं चाहिए|नको|काढ|வேண்டாம்|நீக்கு|বাদ|চাই না|"
    r"કાઢ|નથી જોઈતું|తీసే|వద్దు|ತೆಗೆ|ಬೇಡ|ਹਟਾ|ਨਹੀਂ ਚਾਹੀਦਾ|ഒഴിവാക്ക|വേണ്ട"
)
_ADD = re.compile(
    r"\b(?:add|include|also need|also want|plus|want|need|put|jodo|jod do|chahiye|daalo|dal do|lagao)\b|जोड़|जोडा|"
    r"चाहिए|हवा|हवे|சேர்|வேண்டும்|যোগ|চাই|ઉમેર|જોઈએ|జోడించు|కావాలి|ಸೇರಿಸ|ಬೇಕು|ਜੋੜ|ਚਾਹੀਦ|ചേർക്ക|വേണം"
)
_EXPERT = re.compile(r"\b(?:expert|human|agent|call me|talk to (?:someone|a person)|representative|salesman)\b|"
                     r"विशेषज्ञ|कॉल करो|बात करनी")
_SKIP = re.compile(r"\b(?:skip|don'?t know|not sure|just show|show (?:me )?(?:the )?plan|recommend now|pata nahi)\b|"
                   r"पता नहीं|छोड़ो|प्लान दिखाओ")
_EXTRA_REFS: dict[str, tuple[str, ...]] = {
    "P10": ("sd-wan", "sdwan", "sd wan"), "P04": ("airfiber", "air fiber", "air fibre", "5g"),
    "P05": ("leased line", "ill"), "P09": ("failover", "backup internet", "backup connection"),
    "P11": ("static ip", "fixed ip"), "P12": ("sip", "telephony", "ivr"), "P13": ("toll free", "toll-free", "1800"),
    "P14": ("sms",), "P15": ("whatsapp",), "P16": ("email", "e-mail"), "P17": ("data backup", "cloud backup"),
    "P18": ("website", "domain"), "P19": ("pos", "billing", "upi"), "P20": ("antivirus", "endpoint"),
    "P21": ("firewall",), "P22": ("wifi", "wi-fi", "guest network"), "P23": ("cctv", "camera", "cameras"),
    "P24": ("iot", "machine monitoring", "sensors"), "P25": ("fleet", "gps"),
    "P07": ("postpaid", "mobile line", "mobile lines", "sim"), "P01": ("fibre", "fiber", "broadband"),
}


def _mode(env_var: str, setting: str) -> str:
    """'on' | 'off' | 'auto' from an environment variable (read live, so it can be flipped without a restart and in
    tests), else from the setting."""
    raw = os.getenv(env_var)
    if raw is None or not raw.strip():
        from app.core.config import get_settings

        raw = getattr(get_settings(), setting, "auto")
    raw = str(raw).strip().lower()
    if raw in ("off", "0", "false", "no"):
        return "off"
    if raw in ("on", "1", "true", "yes"):
        return "on"
    return "auto"


def _polish_enabled(provider: Any) -> bool:
    """UDYAM_ADVISOR_POLISH (or the advisor_polish_mode setting) = auto (default: hosted Claude/Gemini only; small
    local models tend to echo or mangle long replies) | on | off. Encoders (local_nlu) cannot write text, so the
    10-language templates are always used with them."""
    name = getattr(provider, "name", "")
    if name in ENCODER_PROVIDERS:
        return False
    mode = _mode("UDYAM_ADVISOR_POLISH", "advisor_polish_mode")
    if mode != "auto":
        return mode == "on"
    return name in HOSTED_PROVIDERS


def _trust_needs(provider: Any) -> bool:
    """Accept needs the model inferred (beyond the keyword matches)? UDYAM_ADVISOR_TRUST_NEEDS (or the
    advisor_trust_needs setting) = auto | on | off. auto: hosted providers, and a local_nlu model that passed the
    needs-precision gate. Small local LLMs invent needs, so they are not trusted."""
    mode = _mode("UDYAM_ADVISOR_TRUST_NEEDS", "advisor_trust_needs")
    if mode != "auto":
        return mode == "on"
    from app.core.config import get_settings

    name = getattr(provider, "name", "")
    if name in HOSTED_PROVIDERS or get_settings().llm_provider in HOSTED_PROVIDERS:
        return True
    if name in ENCODER_PROVIDERS:
        try:
            return bool(provider.trusts_needs())
        except Exception:  # an unreadable card is never trusted
            return False
    return False


def _llm_gap_fill(text: str, det: dict[str, Any], expecting: list[str], provider: Any,
                  profile: BusinessProfile) -> dict[str, Any] | None:
    """Ask the provider for slots the deterministic pass left open. None = not asked or failed."""
    if provider is None or len(text.strip()) < 6:
        return None
    # A raw phrase the catalogue does not know (det["_bt_free"]) still counts as a gap: the model decides.
    gaps = [s for s in (expecting or CRITICAL)
            if (s not in det or (s == "business_type" and det.get("_bt_free")))
            and getattr(profile, s, None) in (None, "", [])]
    if not gaps and det.get("needs"):
        return None
    try:
        if not provider.available():
            return None
        return provider.complete_json(nlu.LLM_EXTRACT_SYSTEM, [{"role": "user", "content": text}],
                                      nlu.LLM_EXTRACT_SCHEMA)
    except Exception as exc:
        log.info("LLM extraction fallback: %s", type(exc).__name__)
        return None


def extract_slots(text: str, expecting: list[str] | tuple[str, ...] | None, provider: Any = None,
                  profile: BusinessProfile | None = None) -> tuple[dict[str, Any], bool]:
    """One turn's slot extraction -> (slots, llm_used).

    Deterministic extraction first, then the provider fills the gaps, then ``nlu.merge`` (deterministic values
    win, GST/Udyam booleans need evidence in the text, inferred needs only from trusted providers). The dialog
    and scripts/eval_advisor_nlu.py both call this, so the benchmark measures exactly the production path.
    """
    expecting = list(expecting or [])
    det = nlu.extract(text, expecting)
    llm = _llm_gap_fill(text, det, expecting, provider, profile or BusinessProfile())
    return nlu.merge(det, llm, text=text, trust_llm_needs=_trust_needs(provider)), llm is not None


@dataclass
class TurnResult:
    state: str
    messages: list[ChatMessage] = field(default_factory=list)
    quick_replies: list[QuickReply] = field(default_factory=list)
    recommendation: Recommendation | None = None
    reasons: dict[str, str] = field(default_factory=dict)
    quote_preview: QuoteOut | None = None
    done: bool = False
    llm_used: bool = False
    events: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Profile helpers
# ---------------------------------------------------------------------------
def apply_slots(profile: BusinessProfile, slots: dict[str, Any], *, replace_needs: bool = False) -> BusinessProfile:
    data = profile.model_dump()
    for k, v in slots.items():
        if v is None or k not in data:
            continue
        if k == "needs":
            data["needs"] = list(v) if replace_needs else list(dict.fromkeys([*data.get("needs", []), *v]))
        elif k == "pain_points":
            data["pain_points"] = list(dict.fromkeys([*data.get("pain_points", []), *v]))
        elif k == "quantities":
            q = dict(data.get("quantities") or {})
            q.update({qk: int(qv) for qk, qv in v.items() if isinstance(qv, (int, float)) and qv >= 0})
            data["quantities"] = q
        else:
            data[k] = v
    if "city" in slots and "city_tier" not in slots:
        hit = nlu.find_city(str(slots["city"]))
        data["state"] = hit.get("state") if hit else None
        data["city_tier"] = hit.get("tier") if hit else None
    if "business_type" in slots and "segment" not in slots:
        data["segment"] = None  # let the engine classify the new business type
    try:
        return BusinessProfile.model_validate(data)
    except Exception:  # invalid numbers etc.: keep the old profile
        return profile


def group_missing(profile: BusinessProfile, group: str) -> bool:
    if group == "business":
        return not (profile.business_type or profile.segment)
    if group == "scale":
        return profile.employee_count is None or not profile.city
    if group == "connectivity":
        return not (profile.needs or profile.current_internet or profile.pain_points)
    if group == "budget_reg":
        return profile.has_gstin is None
    return False


def critical_complete(profile: BusinessProfile) -> bool:
    return bool((profile.business_type or profile.segment) and profile.employee_count and profile.city
                and profile.has_gstin is not None)


def missing_slots(profile: BusinessProfile) -> list[str]:
    out = []
    if not (profile.business_type or profile.segment):
        out.append("business_type")
    for k in ("employee_count", "num_sites", "city"):
        if getattr(profile, k) in (None, ""):
            out.append(k)
    if not (profile.needs or profile.current_internet or profile.pain_points):
        out.append("needs")
    for k in ("monthly_budget_inr", "has_gstin"):
        if getattr(profile, k) is None:
            out.append(k)
    return out


# ---------------------------------------------------------------------------
# Quick replies
# ---------------------------------------------------------------------------
_BT_CHIPS = (("Kirana store", "bt.kirana"), ("Pharmacy", "bt.pharmacy"), ("Salon", "bt.salon"),
             ("Restaurant", "bt.restaurant"), ("Dental clinic", "bt.clinic"), ("CA firm", "bt.ca"),
             ("Coaching centre", "bt.coaching"), ("Retail chain", "bt.chain"), ("Factory", "bt.factory"))
_NEED_CHIPS = ("upi_pos", "cctv", "whatsapp", "failover", "email", "website", "wifi_guest")


def chips_for(group: str | None, profile: BusinessProfile, lang: str, rec: Recommendation | None = None) -> list[QuickReply]:
    t = nlg.t
    q: list[QuickReply] = []
    if group == "business":
        q = [QuickReply(id=f"bt:{bt}", label=t(lang, key)) for bt, key in _BT_CHIPS]
    elif group == "scale":
        if profile.employee_count is None:
            q = [QuickReply(id=f"emp:{n}", label=lbl) for n, lbl in
                 ((1, "1"), (3, "2-4"), (7, "5-9"), (15, "10-24"), (40, "25+"))]
        elif profile.num_sites is None:
            q = [QuickReply(id=f"sites:{n}", label=str(n) if n < 5 else "5+") for n in (1, 2, 3, 5)]
    elif group == "connectivity":
        q = [QuickReply(id=f"need:{n}", label=t(lang, f"need.{n}")) for n in _NEED_CHIPS]
        q.append(QuickReply(id="need:none", label=t(lang, "need.none")))
    elif group == "budget_reg":
        if profile.has_gstin is None:
            q = [QuickReply(id="gst:yes", label=t(lang, "chip.gst_yes")),
                 QuickReply(id="gst:no", label=t(lang, "chip.gst_no"))]
        q += [QuickReply(id=f"budget:{b}", label=lbl) for b, lbl in
              ((1000, "≤ ₹1,000"), (2500, "₹2,500"), (5000, "₹5,000"), (15000, "₹15,000"), (50000, "₹50,000+"))]
    elif group == "recommended" and rec is not None:
        q = [QuickReply(id="act:quote", label=t(lang, "chip.quote")),
             QuickReply(id="act:cheaper", label=t(lang, "chip.cheaper"))]
        for ln in rec.addons[:2]:
            q.append(QuickReply(id=f"add:{ln.product_id}", label=f"+ {ln.product_name}"))
        q.append(QuickReply(id="act:why", label=t(lang, "chip.why")))
        return q
    if group in GROUPS:
        q.append(QuickReply(id="act:skip", label=t(lang, "chip.skip")))
    return q


# ---------------------------------------------------------------------------
# Dialog engine
# ---------------------------------------------------------------------------
class Dialog:
    def __init__(self, *, state: str, profile: BusinessProfile, meta: dict, language: str,
                 last_rec: dict | None = None, provider: Any = None, partner_code: str | None = None) -> None:
        self.state = state or "GREETING"
        self.profile = profile
        self.meta = copy.deepcopy(dict(meta or {}))
        self.meta.setdefault("asked", [])
        self.meta.setdefault("excluded", [])
        self.lang = nlg.norm_lang(language)
        self.rec = Recommendation.model_validate(last_rec) if last_rec else None
        self.provider = provider
        self.partner_code = partner_code
        self.result = TurnResult(state=self.state)

    # -- public ------------------------------------------------------------------------
    def start(self) -> TurnResult:
        self._say(nlg.t(self.lang, "greet"), "text")
        self._advance()
        return self._finish()

    def handle(self, text: str | None = None, quick_reply_id: str | None = None) -> TurnResult:
        if quick_reply_id:
            self._handle_quick_reply(quick_reply_id.strip())
        elif text and text.strip():
            self._maybe_switch_language(text)
            chat = nlu.small_talk(text)
            if chat:
                self._small_talk(chat)
            elif self.state in ("RECOMMENDED", "REFINE"):
                self._refine(text)
            else:
                self._answer(text)
        else:
            self._say(nlg.t(self.lang, "not_understood"), "error")
            self.result.quick_replies = chips_for(GROUP_OF_STATE.get(self.state), self.profile, self.lang, self.rec)
        return self._finish()

    def apply_profile(self, fields: dict[str, Any], recommend_now: bool = False) -> TurnResult:
        self.meta.pop("confirm_emp", None)
        self.profile = apply_slots(self.profile, fields, replace_needs="needs" in fields)
        if self.state in ("RECOMMENDED", "REFINE") or recommend_now:
            self._recommend("updated" if self.rec else None)
        else:
            self._advance()
        return self._finish()

    # -- internals -----------------------------------------------------------------------
    def _say(self, text: str, kind: str = "text") -> None:
        self.result.messages.append(ChatMessage(role="assistant", text=text, kind=kind))  # type: ignore[arg-type]

    def _finish(self) -> TurnResult:
        self.result.state = self.state
        if self.rec is not None and self.result.recommendation is None and self.state in ("RECOMMENDED", "REFINE"):
            self.result.recommendation = self.rec
        return self.result

    def _maybe_switch_language(self, text: str) -> None:
        detected = nlu.detect_language(text)
        if detected and detected != "en" and detected != self.lang:
            self.lang = detected
            self.meta["language_switched"] = detected

    def _asked(self) -> list[str]:
        return self.meta["asked"]

    def _advance(self) -> None:
        """Ask the next missing question group, or recommend."""
        if self.state in ("RECOMMENDED", "REFINE"):
            self._recommend("updated")
            return
        if critical_complete(self.profile):
            self._recommend()
            return
        for g in GROUPS:
            if g in self._asked() or not group_missing(self.profile, g):
                continue
            self._ask(g)
            return
        self._recommend()

    def _ask(self, group: str, again: bool = False) -> None:
        """Ask a question group. ``again``: repeat it after small talk, without the "Thanks!" / "Almost done!" lead-in."""
        t, lang, p = nlg.t, self.lang, self.profile
        if group == "business":
            text = t(lang, "q_business")
        elif group == "scale":
            parts = []
            if p.employee_count is None:
                parts.append(t(lang, "q_employees"))
            if p.num_sites is None:
                parts.append(t(lang, "q_sites"))
            if not p.city:
                parts.append(t(lang, "q_city"))
            text = " ".join(parts) if again else t(lang, "q_scale", parts=" ".join(parts))
        elif group == "connectivity":
            text = t(lang, "q_connectivity")
        else:
            parts = []
            if p.monthly_budget_inr is None:
                parts.append(t(lang, "q_budget"))
            if p.has_gstin is None:
                parts.append(t(lang, "q_gst"))
            text = " ".join(parts) if again else t(lang, "q_budget_reg", parts=" ".join(parts))
        if again and not text:  # nothing left to ask in this group
            self._advance()
            return
        if group not in self._asked():
            self._asked().append(group)
        self.state = STATE_OF[group]
        self._say(text, "question")
        self.result.quick_replies = chips_for(group, p, lang)

    def _small_talk(self, kind: str) -> None:
        """Answer a greeting, mic check, "who are you" or thanks in kind, then repeat the open question.

        Small talk is not an answer: nothing is skipped or counted as asked, and no LLM call is made, so "hello" or
        "can you hear me" no longer move the owner on to the next question (or to a plan built on nothing)."""
        t, lang = nlg.t, self.lang
        self._say(t(lang, f"st_{kind}"), "text")
        if self.state in ("RECOMMENDED", "REFINE") and self.rec is not None:
            self._say(t(lang, "st_next"), "text")
            self.result.quick_replies = chips_for("recommended", self.profile, lang, self.rec)
            return
        if self.meta.get("confirm_emp") is not None:  # "Just to check: N people?" is still open
            self._ask_confirm_employees()
            return
        group = GROUP_OF_STATE.get(self.state)
        if group:
            self._ask(group, again=True)
        else:
            self._advance()

    def _extract(self, text: str, expecting: list[str]) -> dict[str, Any]:
        slots, used = extract_slots(text, expecting, self.provider, self.profile)
        if used:
            self.result.llm_used = True
        return slots

    def _answer(self, text: str) -> None:
        group = GROUP_OF_STATE.get(self.state)
        # Reply to "Just to check: N people?": "yes" keeps N, "no" asks again, a number replaces it.
        pending = self.meta.pop("confirm_emp", None)
        confirmed = False
        if pending is not None:
            yn = nlu.yes_no(text)
            if yn is False and not nlu.extract(text, ["employee_count"]).get("employee_count"):
                self._ask_again("employees")
                return
            if yn is True:
                self.profile = apply_slots(self.profile, {"employee_count": int(pending)})
                confirmed = True
        expecting = EXPECTING.get(group, []) if group else []
        slots = self._extract(text, expecting)
        old_bt = self.profile.business_type
        if slots.get("business_type") and old_bt and group != "business" and not (
                nlu.is_specific_business(slots["business_type"]) and not nlu.is_specific_business(old_bt)):
            slots.pop("business_type")
        emp = slots.get("employee_count")
        if emp and emp >= EMP_CONFIRM_AT and emp not in (self.profile.employee_count, pending):
            self.meta["confirm_emp"] = slots.pop("employee_count")
        if slots:
            self.profile = apply_slots(self.profile, slots)
        skipped = bool(_SKIP.search(nlu.normalize(text))) and not slots
        if skipped:
            if group and group not in self._asked():
                self._asked().append(group)
            if not any(g not in self._asked() and group_missing(self.profile, g) for g in GROUPS):
                self._recommend()
                return
        if group == "connectivity" and not slots and not nlu.is_filler(text):
            # free-form answer we could not map: keep it as context and move on ("no" / "nahi" is not context)
            self.profile = apply_slots(self.profile, {"pain_points": [text.strip()[:80]]})
        if self.meta.get("confirm_emp") is not None:
            self._ask_confirm_employees()
            return
        scale_info = confirmed or any(k in slots for k in ("employee_count", "num_sites", "city"))
        if not skipped and self._reask(group, text, scale_info):
            return
        self._advance()

    # -- asking again -------------------------------------------------------------------------
    def _reask(self, group: str | None, text: str | None, scale_info: bool) -> bool:
        """Ask once more for a critical fact the owner tried to give but we could not use.

        Only after a real attempt: "hmm" or "skip" moves on as before, and each fact is asked again at most once.
        """
        p, what = self.profile, None
        if group == "business" and not (p.business_type or p.segment) and not nlu.is_filler(text):
            what = "business"  # e.g. "i am audible": not a business
        elif group == "scale" and scale_info:
            if not p.city:
                what = "city"
            elif p.employee_count is None:
                what = "employees"
        if what is None or what in self.meta.setdefault("reasked", []):
            return False
        self._ask_again(what)
        return True

    def _ask_again(self, what: str) -> None:
        t, lang = nlg.t, self.lang
        reasked = self.meta.setdefault("reasked", [])
        if what not in reasked:
            reasked.append(what)
        group = "business" if what == "business" else "scale"
        if what == "city":
            chips = [QuickReply(id="act:skip", label=t(lang, "chip.skip"))]
        else:  # business-type chips, or staff-count chips (employee_count is unset here)
            chips = chips_for(group, self.profile.model_copy(update={"employee_count": None}), lang)
        self.state = STATE_OF[group]
        self._say(t(lang, f"reask_{what}"), "question")
        self.result.quick_replies = chips

    def _ask_confirm_employees(self) -> None:
        t, lang = nlg.t, self.lang
        n = int(self.meta["confirm_emp"])
        chips = [QuickReply(id=f"emp:{n}", label=f"{t(lang, 'chip.yes')}, {n}")]
        s = str(n)
        if len(s) == 3 and s[1] == "2" and 0 < int(s[0]) < int(s[2]):  # "4 to 6" heard as "426": offer 4-6
            a, b = int(s[0]), int(s[2])
            chips.append(QuickReply(id=f"emp:{(a + b) // 2}", label=f"{a}–{b}"))
        chips.append(QuickReply(id="act:emp_no", label=t(lang, "chip.no")))
        self.state = STATE_OF["scale"]
        self._say(t(lang, "confirm_employees", n=n), "question")
        self.result.quick_replies = chips

    # -- quick replies ----------------------------------------------------------------------
    def _handle_quick_reply(self, qid: str) -> None:
        kind, _, val = qid.partition(":")
        slots: dict[str, Any] = {}
        self.meta.pop("confirm_emp", None)  # a chip answers or replaces the staff-count check
        if kind == "lang" and nlg.norm_lang(val) == val:
            self.lang = val
            self._say(nlg.t(val, "lang_changed"), "text")
            if self.state in ("RECOMMENDED", "REFINE") and self.rec:
                self._recommend()
            else:
                g = GROUP_OF_STATE.get(self.state)
                if g:
                    self._asked().remove(g) if g in self._asked() else None
                self._advance()
            return
        if kind == "act":
            return self._action(val)
        if kind in ("add", "remove", "explain"):
            if kind == "explain":
                return self._explain([val])
            tag = PRODUCT_NEED.get(val)
            return self._add([tag] if tag else [], [val]) if kind == "add" else self._remove([val])
        if kind == "bt":
            slots["business_type"] = val
        elif kind == "emp" and val.isdigit():
            slots["employee_count"] = int(val)
        elif kind == "sites" and val.isdigit():
            slots["num_sites"] = int(val)
        elif kind == "city":
            slots["city"] = val
        elif kind in ("gst", "udyam"):
            slots["has_gstin" if kind == "gst" else "has_udyam"] = val == "yes"
        elif kind == "budget" and val.isdigit():
            slots["monthly_budget_inr"] = int(val)
        elif kind == "need":
            if val in nlu.NEED_TAGS:
                slots["needs"] = [val]
            else:
                slots["current_internet"] = self.profile.current_internet or "Not specified"
        elif kind == "inet":
            slots["current_internet"] = val
        else:
            self._say(nlg.t(self.lang, "not_understood"), "error")
            return
        self.profile = apply_slots(self.profile, slots)
        if self.state in ("RECOMMENDED", "REFINE"):
            self._recommend("updated")
        elif not self._reask(GROUP_OF_STATE.get(self.state), None, scale_info=kind in ("emp", "sites", "city")):
            self._advance()

    def _action(self, val: str) -> None:
        if val == "emp_no":  # "No" to "Just to check: N people?"
            self._ask_again("employees")
        elif val == "skip":
            g = GROUP_OF_STATE.get(self.state)
            if g and g not in self._asked():
                self._asked().append(g)
            self._advance()
        elif val == "recommend":
            self._recommend()
        elif val == "quote":
            self._proceed()
        elif val == "cheaper":
            self._cheaper()
        elif val == "why":
            self._explain([])
        elif val == "expert":
            self.meta["expert_requested"] = True
            self._say(nlg.t(self.lang, "talk_expert"), "text")
            self.result.events.append("expert_requested")
        else:
            self._say(nlg.t(self.lang, "not_understood"), "error")

    # -- recommendation -----------------------------------------------------------------------
    def _recommend(self, intro_key: str | None = None) -> None:
        try:
            rec = catalogue_service.recommend(self.profile)
        except Exception:
            log.exception("recommend failed")
            self._say(nlg.t(self.lang, "error"), "error")
            return
        rec = self._apply_exclusions(rec)
        preview = self._price(rec)
        text, reasons = nlg.recommendation_text(rec, self.profile, self.lang, preview)
        if intro_key:
            text = nlg.t(self.lang, intro_key) + "\n\n" + text
        if self.provider is not None and _polish_enabled(self.provider):
            amounts, prods = nlg.rec_facts(rec, preview, budget=self.profile.monthly_budget_inr)
            text, used = nlg.polish(text, self.lang, allowed_amounts=amounts, allowed_products=prods,
                                    required_amounts={rec.monthly_total_inr}, provider=self.provider)
            self.result.llm_used = self.result.llm_used or used
        if not self.meta.get("needs_assessed"):
            self.meta["needs_assessed"] = True
            self.result.events.append("needs_assessed")
        self.result.events.append("recommended")
        self.rec = rec
        self.state = "RECOMMENDED" if self.state not in ("RECOMMENDED", "REFINE") else "REFINE"
        self.result.recommendation = rec
        self.result.reasons = reasons
        self._say(text, "recommendation")
        # the text asked for the site pincode: a bare 6-digit reply next turn is that pincode
        self.meta["asked_pincode"] = nlg.needs_pincode(rec)
        self.result.quick_replies = chips_for("recommended", self.profile, self.lang, rec)

    def _apply_exclusions(self, rec: Recommendation) -> Recommendation:
        excluded = set(self.meta.get("excluded") or [])
        if not excluded:
            return rec
        keep, moved = [], []
        for ln in rec.lines:
            if ln.product_id in excluded and not ln.locked_reason and ln.product_id not in BASES:
                moved.append(ln.model_copy(update={"optional": True}))
            else:
                keep.append(ln)
        if not moved:
            return rec
        addons = [*moved, *[a for a in rec.addons if a.product_id not in {m.product_id for m in moved}]]
        monthly = sum(ln.monthly_inr for ln in keep)
        budget = self.profile.monthly_budget_inr
        contract, on_plan = plan_for([(ln.product_id, ln.quantity) for ln in keep], budget)
        upd: dict[str, Any] = {"lines": keep, "addons": addons, "monthly_total_inr": monthly,
                               "one_time_total_inr": sum(ln.one_time_inr for ln in keep),
                               "contract_months": contract, "monthly_contract_inr": on_plan,
                               "spend": spend_comparison(self.profile, on_plan, len(keep))}
        if budget:
            upd["within_budget"] = on_plan <= budget
        return rec.model_copy(update=upd)

    def _price(self, rec: Recommendation) -> QuoteOut | None:
        try:
            return quote_service.price_cart(self.profile, [CartLine(product_id=ln.product_id, quantity=ln.quantity)
                                                           for ln in rec.lines],
                                            contract_months=rec.contract_months, partner_code=self.partner_code)
        except Exception as exc:
            log.info("price_cart unavailable: %s", type(exc).__name__)
            return None

    # -- refine ----------------------------------------------------------------------------
    def _refs(self, t: str) -> tuple[list[str], list[str]]:
        """-> (need tags, product ids) referenced in normalized text."""
        tags = nlu.extract_needs(t)
        pids: list[str] = []
        for p in products().values():
            if p.product_name.lower() in t:
                pids.append(p.product_id)
        for pid, words in _EXTRA_REFS.items():
            if any(nlu._contains(t, w) for w in words) and pid not in pids:
                pids.append(pid)
        if "wifi" in t or "wi-fi" in t or "वाईफाई" in t:
            tags.append("wifi_guest")
        # resolve product refs to what is actually in the current recommendation
        if self.rec is not None:
            in_rec = {ln.product_id for ln in [*self.rec.lines, *self.rec.addons]}
            resolved = []
            for pid in pids:
                if pid in in_rec:
                    resolved.append(pid)
                    continue
                tag = PRODUCT_NEED.get(pid)
                alts = [a for a in NEED_PRODUCTS.get(tag, ()) if a in in_rec] if tag else []
                if pid == "P01":
                    alts = [b for b in BASES if b in in_rec]
                resolved.extend(alts or [pid])
            pids = resolved
        for tag in tags:
            for pid in NEED_PRODUCTS.get(tag, ()):
                if self.rec is None or pid in {ln.product_id for ln in [*self.rec.lines, *self.rec.addons]}:
                    pids.append(pid)
        return list(dict.fromkeys(tags)), list(dict.fromkeys(pids))

    def _refine(self, text: str) -> None:
        t = nlu.normalize(text)
        tags, pids = self._refs(t)
        slots = nlu.extract(text, ["pincode"] if self.meta.get("asked_pincode") else [])
        slot_updates = {k: v for k, v in slots.items() if k not in ("needs", "business_type", "pain_points")}
        if slots.get("business_type") and not tags and not pids:
            slot_updates["business_type"] = slots["business_type"]
        if _EXPERT.search(t):
            return self._action("expert")
        if _EXPLAIN.search(t) and not _REMOVE.search(t) and not slot_updates.get("quantities"):
            return self._explain(pids)
        if _REMOVE.search(t) and (pids or tags):
            return self._remove(pids, tags)
        if _CHEAPER.search(t):
            return self._cheaper()
        if _PROCEED.search(t) and not tags and not slot_updates:
            return self._proceed()
        if tags or (pids and _ADD.search(t)):
            if slot_updates:
                self.profile = apply_slots(self.profile, slot_updates)
            return self._add(tags, pids)
        if slot_updates:
            self.profile = apply_slots(self.profile, slot_updates)
            return self._recommend("updated")
        if _PROCEED.search(t):
            return self._proceed()
        self._say(nlg.t(self.lang, "not_understood"), "error")
        self.result.quick_replies = chips_for("recommended", self.profile, self.lang, self.rec)

    def _names(self, pids: list[str], tags: list[str]) -> str:
        names = [products()[p].product_name for p in pids if p in products()]
        if not names:
            names = [nlg.t(self.lang, f"need.{tg}") if nlg.has(self.lang, f"need.{tg}") else tg for tg in tags]
        return ", ".join(dict.fromkeys(names))

    def _add(self, tags: list[str], pids: list[str]) -> None:
        tags = list(tags)
        for pid in pids:
            tg = PRODUCT_NEED.get(pid)
            if tg and tg not in tags:
                tags.append(tg)
        excluded = [p for p in self.meta.get("excluded", []) if p not in pids
                    and not any(p in NEED_PRODUCTS.get(tg, ()) for tg in tags)]
        self.meta["excluded"] = excluded
        self.profile = apply_slots(self.profile, {"needs": tags})
        target = set(pids)
        for tg in tags:
            target |= set(NEED_PRODUCTS.get(tg, ()))
        self._recommend()
        after = [ln.product_id for ln in self.rec.lines] if self.rec else []
        added = [p for p in after if p in target]
        if added:
            self._prefix(nlg.t(self.lang, "added", what=self._names(added, [])))
        else:
            self._prefix(nlg.t(self.lang, "updated"))

    def _remove(self, pids: list[str], tags: list[str] | None = None) -> None:
        tags = list(tags or [])
        for pid in pids:
            tg = PRODUCT_NEED.get(pid)
            if tg and tg not in tags:
                tags.append(tg)
        removable = [p for p in pids if p not in BASES]
        if self.rec is not None:
            locked = {ln.product_id: ln.locked_reason for ln in self.rec.lines if ln.locked_reason}
            blocked_msgs = [locked[p] for p in removable if p in locked]
            removable = [p for p in removable if p not in locked]
        else:
            blocked_msgs = []
        needs = [n for n in self.profile.needs if n not in tags or any(
            p in BASES for p in NEED_PRODUCTS.get(n, ()))]
        self.profile = apply_slots(self.profile, {"needs": needs}, replace_needs=True)
        self.meta["excluded"] = list(dict.fromkeys([*self.meta.get("excluded", []), *removable]))
        self._recommend()
        if removable:
            self._prefix(nlg.t(self.lang, "removed", what=self._names(removable, [])))
        if blocked_msgs:
            self._prefix(" ".join(blocked_msgs))

    def _prefix(self, text: str) -> None:
        """Prepend a short acknowledgement to the latest recommendation message."""
        for m in reversed(self.result.messages):
            if m.kind == "recommendation":
                m.text = f"{text}\n\n{m.text}"
                return
        self._say(text, "text")

    def _cheaper(self) -> None:
        if self.rec is None:
            self._recommend()
        current = self.rec.monthly_total_inr if self.rec else 0
        before = sorted((ln.product_id, ln.quantity) for ln in self.rec.lines) if self.rec else []
        target = max(0, int(current * 0.8))
        old_budget = self.profile.monthly_budget_inr
        self.profile = apply_slots(self.profile, {"monthly_budget_inr": target})
        self._recommend()
        after = sorted((ln.product_id, ln.quantity) for ln in self.rec.lines) if self.rec else []
        if self.rec is None or after == before or self.rec.monthly_total_inr >= current:
            # nothing cheaper exists: restore the user's own budget and say so
            self.profile = apply_slots(self.profile, {"monthly_budget_inr": old_budget}) if old_budget else \
                self.profile.model_copy(update={"monthly_budget_inr": None})
            self.result.messages = [m for m in self.result.messages if m.kind != "recommendation"]
            self._recommend()
            self._prefix(nlg.t(self.lang, "cheapest_already"))
        else:
            self._prefix(nlg.t(self.lang, "cheaper"))

    def _explain(self, pids: list[str]) -> None:
        if not pids:
            if self.rec is None:
                self._say(nlg.t(self.lang, "explain_unknown"), "explanation")
                return
            lines = [f"• {ln.product_name}: {nlg.reason_for(ln, self.lang)}" for ln in self.rec.lines]
            self._say("\n".join(lines), "explanation")
        else:
            self._say("\n\n".join(nlg.explain_text(p, self.lang) for p in pids[:2]), "explanation")
        self.result.quick_replies = chips_for("recommended", self.profile, self.lang, self.rec)

    def _proceed(self) -> None:
        if self.rec is None:
            self._recommend()
            if self.rec is None:
                return
        preview = self._price(self.rec)
        self.result.quote_preview = preview
        self.result.done = True
        self.result.recommendation = self.rec
        if preview is not None:
            self._say(nlg.t(self.lang, "proceed", first_bill=nlg.inr(preview.first_bill_inr)), "text")
        else:
            self._say(nlg.t(self.lang, "proceed_noquote"), "text")
        self.result.events.append("proceed")
