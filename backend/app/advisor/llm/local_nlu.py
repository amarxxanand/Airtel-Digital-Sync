"""On-host multilingual NLU (``UDYAM_LLM_PROVIDER=local_nlu``): a fine-tuned encoder, INT8 ONNX on the CPU.

Slot extraction only. The model reads one owner message and fills the gaps the deterministic extractor
(``advisor.nlu``) leaves open: business type (or "not a business"), city, GSTIN / Udyam status and needs.
It never writes text (``complete_text`` raises, so the 10-language templates are always used), never sees
numbers it could invent (employee_count / num_sites / monthly_budget_inr / current_internet stay null), and
makes no network call. ``nlu.merge`` still applies the usual guards to its output.

Artifacts (built by scripts/train_advisor_nlu.py, contract in nlu_labels.py): ``model.onnx``,
``tokenizer.json`` and ``nlu_model_card.json`` in ``settings.local_nlu_dir`` (default
``<var_dir>/ml/nlu_onnx``). Without them the provider reports ``available: false`` and the advisor behaves
exactly like provider ``none``.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from app.advisor import nlu, nlu_labels
from app.advisor.llm.base import BaseProvider, LLMError
from app.core.config import get_settings

log = logging.getLogger("app.advisor.local_nlu")

MODEL_FILE = "model.onnx"
TOKENIZER_FILE = "tokenizer.json"
CARD_FILE = "nlu_model_card.json"
FILES = (MODEL_FILE, TOKENIZER_FILE, CARD_FILE)

_SCHEMA_KEYS = tuple(nlu.LLM_EXTRACT_SCHEMA["required"])
_SOFTMAX_HEADS = ("bt", "gst", "udyam", "city")
_DEFAULT_THRESHOLD = 0.5

# Trailing copulas of a short reply ("kirana shop hai", "medical store chhe", "ಬೇಕರಿ ಇದೆ"): not part of the business.
_COPULAS = frozenset({
    "hai", "hain", "he", "h", "chhe", "che", "aahe", "ahe", "aahet", "undi", "ide", "irukku", "achhe", "ache",
    "hoy",
    "है", "हैं", "हे", "आहे", "आहेत", "છે", "ਹੈ", "ਹਨ", "আছে", "হয়", "ఉంది", "ಇದೆ", "இருக்கு", "ഉണ്ട്",
})
# Leading possessives / articles of a short reply ("mera tent house hai", "our brick kiln").
_LEADS = frozenset({"mera", "meri", "mere", "hamara", "hamari", "humara", "humari", "apna", "apni", "my", "our",
                    "a", "an", "the", "मेरा", "मेरी", "हमारा", "हमारी", "माझे", "माझा", "माझी", "અમારી", "અમારું", "મારી"})
_PHRASE_MAX_WORDS = 6
_PHRASE_MAX_WORDS_INDIC = 4  # a longer native-script "phrase" is a sentence (possessives, locatives, verbs)
# Load failures worth retrying (memory / I/O pressure next to Tesseract on a 2 GB host). Anything else - missing
# or invalid files, wrong output widths - is permanent until reset_provider() or a restart.
_TRANSIENT = (MemoryError, OSError)


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _softmax(xs: list[float]) -> list[float]:
    m = max(xs)
    es = [math.exp(x - m) for x in xs]
    s = sum(es)
    return [e / s for e in es]


def _argmax(xs: list[float]) -> int:
    return max(range(len(xs)), key=xs.__getitem__)


def validate_card(card: Any) -> dict[str, Any]:
    """Check a parsed model card against the runtime label space. Returns the card; raises LLMError."""
    if not isinstance(card, dict):
        raise LLMError("invalid model card: not a JSON object")
    labels = card.get("labels")
    if not isinstance(labels, dict) or not labels:
        raise LLMError("invalid model card: no labels")
    if card.get("label_spec_hash") != nlu_labels.label_spec_hash(labels):
        raise LLMError("invalid model card: label_spec_hash does not match its labels")
    needs, bt = labels.get("needs"), labels.get("bt")
    if not isinstance(needs, list) or not needs or not set(needs) <= set(nlu.NEED_TAGS):
        raise LLMError("invalid model card: need tags are not a subset of NEED_TAGS")
    if not isinstance(bt, list) or not bt or not set(bt) <= set(nlu_labels.BT_LABELS):
        raise LLMError("invalid model card: bt labels are not a subset of BT_LABELS")
    for head in ("gst", "udyam"):
        if not isinstance(labels.get(head), list) or "unknown" not in labels[head] \
                or not set(labels[head]) <= set(nlu_labels.REG_LABELS):
            raise LLMError(f"invalid model card: bad {head} labels")
    city = labels.get("city")
    if not isinstance(city, list) or "none" not in city or not set(city) <= set(nlu_labels.CITY_LABELS):
        raise LLMError("invalid model card: bad city labels")
    seg_of = labels.get("segment_of", {})
    if not isinstance(seg_of, dict) or not set(seg_of.values()) <= set(nlu_labels.SEGMENTS):
        raise LLMError("invalid model card: segment_of maps to an unknown segment")
    if not isinstance(labels.get("max_length", nlu_labels.MAX_LENGTH), int):
        raise LLMError("invalid model card: max_length is not an integer")
    th = card.get("thresholds", {})
    if not isinstance(th, dict) or not isinstance(th.get("needs", {}), dict):
        raise LLMError("invalid model card: thresholds must be an object")
    return card


class LocalNluProvider(BaseProvider):
    name = "local_nlu"

    def __init__(self, model_dir: str | Path | None = None, threads: int | None = None) -> None:
        super().__init__()
        s = get_settings()
        d = model_dir or s.local_nlu_dir or (Path(s.var_dir) / "ml" / "nlu_onnx")
        self.model_dir = Path(d)
        self.threads = max(1, int(threads if threads is not None else (s.local_nlu_threads or 1)))
        # complete_json only returns the model's city when enabled (settings.local_nlu_city; see config.py)
        self.fill_city = bool(getattr(s, "local_nlu_city", False))
        self.model = None
        self.load_count = 0  # successful loads (tests check the double-checked lock)
        self._lock = threading.Lock()
        self._session: Any = None
        self._tokenizer: Any = None
        self._card: dict[str, Any] | None = None
        self._load_error: str | None = None
        self._retry_at = 0.0  # after a transient load failure: no new attempt before this (monotonic) time
        self._out_names: list[str] = []
        self._widths: dict[str, int] = {}
        self._prefix = nlu_labels.TEXT_PREFIX

    # -- card / availability -------------------------------------------------------------
    def _read_card(self) -> dict[str, Any]:
        """Parse + validate the card (cached). Raises LLMError with a readable reason."""
        if self._card is not None:
            return self._card
        if not self.model_dir.is_dir():
            raise LLMError(f"model not found: {self.model_dir}")
        for f in FILES:
            if not (self.model_dir / f).is_file():
                raise LLMError(f"model file missing: {self.model_dir / f}")
        try:
            card = json.loads((self.model_dir / CARD_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LLMError(f"invalid model card: {type(exc).__name__}") from None
        self._card = validate_card(card)
        # name:version (an "@" would look like an e-mail address to the PII log filter and be redacted)
        self.model = f"{card.get('model_name') or 'udyam-nlu'}:{card.get('version') or '?'}"
        return self._card

    def _probe(self) -> bool:
        """Files present and the card valid. Never loads the model."""
        if self._load_error:
            self.last_error = self._load_error
            return False
        if time.monotonic() < self._retry_at:
            return False
        try:
            self._read_card()
        except LLMError as exc:
            self.last_error = str(exc)
            return False
        return True

    def trusts_needs(self) -> bool:
        """The card says the needs head passed the held-out precision gate (trust_needs: true)."""
        try:
            return self._read_card().get("trust_needs") is True
        except LLMError:
            return False

    @property
    def loaded(self) -> bool:
        return self._session is not None

    # -- loading -------------------------------------------------------------------------
    def _fail_load(self, msg: str, transient: bool = False) -> LLMError:
        if transient:
            self._retry_at = time.monotonic() + self.availability_ttl_s
        else:
            self._load_error = msg
        self.last_error = msg
        self._avail, self._avail_at = False, time.monotonic()
        log.warning("local_nlu unavailable: %s", msg)
        return LLMError(msg)

    def _ensure_loaded(self) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            if self._load_error:
                raise LLMError(self._load_error)
            if time.monotonic() < self._retry_at:
                raise LLMError(self.last_error or "load failed; retrying later")
            try:
                card = self._read_card()
            except LLMError as exc:
                raise self._fail_load(str(exc)) from None
            try:
                self._load(card)
            except LLMError as exc:
                raise self._fail_load(str(exc)) from None
            except Exception as exc:  # onnxruntime / tokenizers raise their own types
                raise self._fail_load(f"load failed: {type(exc).__name__}: {str(exc)[:160]}",
                                      transient=isinstance(exc, _TRANSIENT)) from None

    def _load(self, card: dict[str, Any]) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        labels = card["labels"]
        widths = {"needs": len(labels["needs"]), "biz": 1, "bt": len(labels["bt"]),
                  "gst": len(labels["gst"]), "udyam": len(labels["udyam"]), "city": len(labels["city"])}
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = self.threads
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.log_severity_level = 3
        # Do not busy-spin idle worker threads on a 2-vCPU burstable host (t3.small CPU credits).
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        session = ort.InferenceSession(str(self.model_dir / MODEL_FILE), sess_options=opts,
                                       providers=["CPUExecutionProvider"])
        in_names = {i.name for i in session.get_inputs()}
        missing_in = [n for n in nlu_labels.ONNX_INPUTS if n not in in_names]
        if missing_in:
            raise LLMError(f"model inputs missing: {missing_in}")
        outs = {o.name: o for o in session.get_outputs()}
        missing_out = [h for h in nlu_labels.ONNX_OUTPUTS if h not in outs]
        if missing_out:
            raise LLMError(f"model outputs missing: {missing_out}")
        for head, w in widths.items():
            dim = (outs[head].shape or [None])[-1]
            if isinstance(dim, int) and dim != w:
                raise LLMError(f"output {head} has width {dim}, card says {w}")
        tok = Tokenizer.from_file(str(self.model_dir / TOKENIZER_FILE))
        tok.enable_truncation(max_length=int(labels.get("max_length", nlu_labels.MAX_LENGTH)))
        tok.no_padding()
        self._prefix = str(labels.get("text_prefix", nlu_labels.TEXT_PREFIX))
        self._widths = widths
        self._out_names = list(nlu_labels.ONNX_OUTPUTS)
        self._tokenizer = tok
        self.load_count += 1
        self._session = session  # last: other threads treat a set session as "ready"

    def warmup(self) -> None:
        """Load the model and run one dummy inference (startup hook). Raises LLMError."""
        self.predict("hello")

    # -- inference -----------------------------------------------------------------------
    def _logits(self, text: str) -> dict[str, list[float]]:
        import numpy as np

        enc = self._tokenizer.encode(self._prefix + (text or ""))
        ids = np.asarray([enc.ids], dtype=np.int64)
        mask = np.asarray([enc.attention_mask], dtype=np.int64)
        outs = self._session.run(self._out_names, {"input_ids": ids, "attention_mask": mask})
        logits: dict[str, list[float]] = {}
        for head, arr in zip(self._out_names, outs):
            row = np.asarray(arr, dtype=np.float32).reshape(-1)
            if row.shape[0] != self._widths[head]:
                raise LLMError(f"output {head} has {row.shape[0]} values, expected {self._widths[head]}")
            if not np.all(np.isfinite(row)):
                raise LLMError(f"output {head} is not finite")
            logits[head] = [float(x) for x in row]
        return logits

    def predict(self, text: str) -> dict[str, Any]:
        """Decode one message -> {business_type, city, has_gstin, has_udyam, needs, bt_label, segment, scores}."""
        self._ensure_loaded()
        card = self._card or {}
        return self._decode(text, self._logits(text), card["labels"], card.get("thresholds") or {})

    @staticmethod
    def _threshold(th: dict[str, Any], key: str, tag: str | None = None) -> float:
        v = (th.get("needs") or {}).get(tag) if tag is not None else th.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else _DEFAULT_THRESHOLD

    def _decode(self, text: str, logits: dict[str, list[float]], labels: dict[str, Any],
                th: dict[str, Any]) -> dict[str, Any]:
        p_needs = [_sigmoid(x) for x in logits["needs"]]
        need_p = dict(zip(labels["needs"], p_needs))
        needs = [t for t in nlu_labels.NEED_LABELS
                 if t in need_p and need_p[t] >= self._threshold(th, "needs", t)]

        p_biz = _sigmoid(logits["biz"][0])
        probs = {h: _softmax(logits[h]) for h in _SOFTMAX_HEADS}
        seg_of = labels.get("segment_of") or nlu_labels.SEGMENT_OF
        kb = _argmax(probs["bt"])
        bt_label, p_bt = labels["bt"][kb], probs["bt"][kb]
        business = segment = None
        if p_biz >= self._threshold(th, "biz"):
            segment = seg_of.get(bt_label) or nlu_labels.SEGMENT_OF.get(bt_label) or "micro"
            if segment not in nlu_labels.GENERIC_BUSINESS:
                segment = nlu_labels.SEGMENT_OF.get(bt_label, "micro")
            if not bt_label.startswith("other:") and p_bt >= self._threshold(th, "bt"):
                business = bt_label
            else:
                business = self._business_phrase(text, segment) or nlu_labels.GENERIC_BUSINESS[segment]

        def reg(head: str) -> bool | None:
            k = _argmax(probs[head])
            lab = labels[head][k]
            if lab != "unknown" and probs[head][k] >= self._threshold(th, head):
                return nlu_labels.REG_VALUE.get(lab)
            return None

        kc = _argmax(probs["city"])
        city_label = labels["city"][kc]
        city = city_label if city_label != "none" and probs["city"][kc] >= self._threshold(th, "city") else None
        return {
            "business_type": business,
            "city": city,
            "has_gstin": reg("gst"),
            "has_udyam": reg("udyam"),
            "needs": needs,
            "bt_label": bt_label if business else None,
            "segment": segment,
            "scores": {
                "needs": {t: round(p, 4) for t, p in need_p.items()},
                "biz": round(p_biz, 4),
                "bt": {"label": bt_label, "p": round(p_bt, 4)},
                "gst": {lab: round(p, 4) for lab, p in zip(labels["gst"], probs["gst"])},
                "udyam": {lab: round(p, 4) for lab, p in zip(labels["udyam"], probs["udyam"])},
                "city": {"label": city_label, "p": round(probs["city"][kc], 4)},
            },
        }

    @staticmethod
    def clean_phrase(text: str) -> str | None:
        """The owner's own words for the business ("car garage hai" -> "Car garage"), or None."""
        phrase = nlu.free_business_type(nlu.normalize(text or ""))
        if not phrase:
            return None
        words = phrase.split()
        if len(words) <= _PHRASE_MAX_WORDS:
            while len(words) > 1 and words[-1].strip(".!?,") in _COPULAS:
                words.pop()
            while len(words) > 1 and words[0] in _LEADS:
                words.pop(0)
        phrase = " ".join(words).strip()
        if len(phrase) < 2 or (not nlu._is_latin(phrase) and len(phrase.split()) > _PHRASE_MAX_WORDS_INDIC):
            return None
        # A phrase that also names a need, a city or a number ("garage mein cctv chahiye") is a sentence, not the
        # business: the caller falls back to the generic label of the predicted segment.
        if re.search(r"\d", phrase) or nlu.extract_needs(phrase) or nlu.find_city(phrase):
            return None
        if nlu._is_latin(phrase) and re.match(r"[a-z]", phrase):
            phrase = phrase[0].upper() + phrase[1:]
        return phrase

    @classmethod
    def _business_phrase(cls, text: str, segment: str) -> str | None:
        from app.catalogue.segments import classify_detail

        phrase = cls.clean_phrase(text)
        if phrase and classify_detail(phrase)["segment"] == segment:
            return phrase
        return None

    # -- provider protocol -----------------------------------------------------------------
    def complete_json(self, system, messages, json_schema, timeout=None) -> dict[str, Any]:
        started = time.monotonic()
        try:
            text = next((m.get("content") for m in reversed(messages or [])
                         if isinstance(m, dict) and m.get("role") == "user"), None)
            if not isinstance(text, str):
                raise LLMError("no user message")
            pred = self.predict(text)
        except LLMError as exc:
            self._mark(False, started, str(exc))
            # _mark only rests "timeout"/"connect" errors: a failed load rests the provider too (permanently, or
            # until the retry time after a transient failure)
            if self._load_error or time.monotonic() < self._retry_at:
                self._avail, self._avail_at = False, time.monotonic()
            raise
        except Exception as exc:
            msg = f"inference failed: {type(exc).__name__}"
            self._mark(False, started, msg)
            raise LLMError(msg) from exc
        out: dict[str, Any] = dict.fromkeys(_SCHEMA_KEYS)
        out.update(business_type=pred["business_type"], city=pred["city"] if self.fill_city else None,
                   has_gstin=pred["has_gstin"],
                   has_udyam=pred["has_udyam"], needs=list(pred["needs"]))
        self._mark(True, started)
        return out

    def complete_text(self, system, messages, timeout=None) -> str:
        raise LLMError("NLG disabled for encoder provider")

    def status(self) -> dict[str, Any]:
        self.available()  # probe first so "model" is already read from the card
        return {**super().status(), "model_dir": str(self.model_dir), "loaded": self.loaded,
                "trust_needs": self.trusts_needs(), "threads": self.threads, "fill_city": self.fill_city}
