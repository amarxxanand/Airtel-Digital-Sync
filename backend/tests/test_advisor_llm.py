"""LLM providers (mocked HTTP/SDK, no network) + validated LLM use in the dialog."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.advisor import nlg, nlu
from app.advisor.llm import provider_status
from app.advisor.llm.anthropic_api import FALLBACK_BETA, AnthropicProvider
from app.advisor.llm.base import LLMError, parse_json_text
from app.advisor.llm.bedrock import BedrockProvider
from app.advisor.llm.gemini import API_URL, GeminiProvider, effective_thinking_level
from app.advisor.llm.none import NoneProvider
from app.advisor.llm.ollama import OllamaProvider
from app.core.config import get_settings


def test_provider_status_none_never_raises():
    st = provider_status()
    assert st["provider"] == "none" and st["available"] is False
    with pytest.raises(LLMError):
        NoneProvider().complete_text("s", [])


def test_parse_json_text_tolerates_fences():
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text('Sure! {"a": 2} hope this helps') == {"a": 2}
    with pytest.raises(LLMError):
        parse_json_text("no json here")


# --- Ollama -----------------------------------------------------------------------
def test_ollama_chat_payload_and_parse(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen.update(url=url, payload=json, timeout=timeout)
        return httpx.Response(200, json={"message": {"content": '{"city": "Indore"}'}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    p = OllamaProvider(base_url="http://ollama:11434", model="qwen2.5:3b")
    out = p.complete_json("sys", [{"role": "user", "content": "hi"}], nlu.LLM_EXTRACT_SCHEMA, timeout=5)
    assert out == {"city": "Indore"}
    pl = seen["payload"]
    assert seen["url"] == "http://ollama:11434/api/chat"
    assert pl["model"] == "qwen2.5:3b" and pl["stream"] is False and pl["keep_alive"] == "30m"
    assert pl["format"] == nlu.LLM_EXTRACT_SCHEMA
    assert pl["options"] == {"temperature": 0.2, "num_ctx": 4096}
    assert pl["messages"][0] == {"role": "system", "content": "sys"}
    assert p.last_latency_ms is not None and p.last_error is None


def test_ollama_timeout_marks_unavailable(monkeypatch):
    def boom(*a, **k):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    p = OllamaProvider(base_url="http://ollama:11434")
    with pytest.raises(LLMError):
        p.complete_text("s", [{"role": "user", "content": "x"}])
    st = p.status()
    assert st["available"] is False and st["last_error"] == "timeout"


def test_ollama_probe_cached(monkeypatch):
    calls = []

    def fake_get(url, timeout=None):
        calls.append(url)
        return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    p = OllamaProvider(base_url="http://ollama:11434", model="qwen2.5:3b")
    assert p.status()["available"] is True
    p.status()
    p.status()
    assert len(calls) == 1  # availability cached (~60 s), no network per health check


# --- Gemini ----------------------------------------------------------------------------
def _gemini_reply(url, payload=None, code=200):
    return httpx.Response(code, json=payload or {}, request=httpx.Request("POST", url))


def _patch_gemini(monkeypatch, handler):
    """Route the provider's pooled client to ``handler(url, headers, json, timeout)``."""
    monkeypatch.setattr(httpx.Client, "post",
                        lambda self, url, headers=None, json=None, timeout=None: handler(url, headers, json, timeout))


def test_gemini_request_and_parse(monkeypatch):
    seen = {}

    def handler(url, headers, payload, timeout):
        seen.update(url=url, headers=headers, payload=payload, timeout=timeout)
        parts = [{"text": "thinking...", "thought": True}, {"text": '{"city": "Indore"}'}]
        return _gemini_reply(url, {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]})

    _patch_gemini(monkeypatch, handler)
    p = GeminiProvider(api_key="test-key", model="gemini-3.5-flash-lite")
    msgs = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"},
            {"role": "user", "content": "Indore"}]
    out = p.complete_json("sys", msgs, nlu.LLM_EXTRACT_SCHEMA, timeout=5)
    assert out == {"city": "Indore"}  # thought parts are skipped
    assert seen["url"] == API_URL.format(model="gemini-3.5-flash-lite") and "key" not in seen["url"]
    assert seen["headers"] == {"x-goog-api-key": "test-key"} and seen["timeout"] == 5
    pl = seen["payload"]
    assert pl["systemInstruction"] == {"parts": [{"text": "sys"}]}
    assert [c["role"] for c in pl["contents"]] == ["user", "model", "user"]
    cfg = pl["generationConfig"]
    assert cfg["responseMimeType"] == "application/json" and cfg["responseJsonSchema"] == nlu.LLM_EXTRACT_SCHEMA
    assert cfg["thinkingConfig"] == {"thinkingLevel": "minimal"}
    # Gemini 3.x deprecates sampling parameters: they are ignored now and rejected by future models.
    assert not {"temperature", "topP", "topK"} & set(cfg)
    assert p.last_error is None and p.status()["available"] is True


def test_gemini_text_has_no_json_mode(monkeypatch):
    seen = {}

    def handler(url, headers, payload, timeout):
        seen["payload"] = payload
        return _gemini_reply(url, {"candidates": [{"content": {"parts": [{"text": " Namaste! "}]}}]})

    _patch_gemini(monkeypatch, handler)
    p = GeminiProvider(api_key="k")
    assert p.model == "gemini-3.5-flash-lite" and p.thinking_level == "minimal"  # the default model
    assert p.complete_text("s", [{"role": "user", "content": "x"}]) == "Namaste!"
    assert "responseMimeType" not in seen["payload"]["generationConfig"]


def test_gemini_reuses_one_connection_pool(monkeypatch):
    _patch_gemini(monkeypatch, lambda url, *a: _gemini_reply(url, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}))
    p = GeminiProvider(api_key="k")
    p.complete_text("s", [{"role": "user", "content": "x"}])
    first = p._client
    p.complete_text("s", [{"role": "user", "content": "y"}])
    assert first is not None and p._client is first


def test_gemini_refuses_a_conversation_ending_with_a_model_turn(monkeypatch):
    _patch_gemini(monkeypatch, lambda *a: pytest.fail("the API rejects this, so it is never sent"))
    with pytest.raises(LLMError, match="user turn"):
        GeminiProvider(api_key="k").complete_text("s", [{"role": "user", "content": "x"},
                                                        {"role": "assistant", "content": "y"}])


@pytest.mark.parametrize(("model", "configured", "expected"), [
    ("gemini-3.6-flash", "minimal", "minimal"),
    ("gemini-3.5-flash-lite", "minimal", "minimal"),
    ("gemini-3.8-flash", "minimal", "low"),   # 3.8 Flash returns an error for "minimal"
    ("gemini-3.7-flash", "minimal", "low"),
    ("gemini-3.1-pro", "minimal", "low"),
    ("gemini-3.8-flash", "high", "high"),
    ("gemini-3.6-flash", "", None),           # empty = model default, no thinkingConfig
    ("gemini-3.6-flash", " Minimal ", "minimal"),
])
def test_gemini_thinking_level_fits_the_model(model, configured, expected):
    assert effective_thinking_level(model, configured) == expected


def test_gemini_steps_down_when_the_thinking_level_is_rejected(monkeypatch):
    sent = []

    def handler(url, headers, payload, timeout):
        level = (payload["generationConfig"].get("thinkingConfig") or {}).get("thinkingLevel")
        sent.append(level)
        if level is not None:
            return _gemini_reply(url, {"error": {"code": 400, "message": f"Thinking level {level} is not supported."}},
                                 code=400)
        return _gemini_reply(url, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    _patch_gemini(monkeypatch, handler)
    p = GeminiProvider(api_key="k", model="gemini-3.6-flash")
    assert p.complete_text("s", [{"role": "user", "content": "x"}]) == "ok"
    assert sent == ["minimal", "low", None]
    assert p.complete_text("s", [{"role": "user", "content": "x"}]) == "ok"
    assert sent[3:] == [None]  # remembered: the next call goes straight to the level that works
    assert p.status()["thinking_level"] is None and p.status()["available"] is True


def test_gemini_other_400s_are_not_retried(monkeypatch):
    calls = []

    def handler(url, *a):
        calls.append(url)
        return _gemini_reply(url, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}},
                             code=400)

    _patch_gemini(monkeypatch, handler)
    p = GeminiProvider(api_key="bad")
    with pytest.raises(LLMError, match="400"):
        p.complete_text("s", [{"role": "user", "content": "x"}])
    st = p.status()
    assert len(calls) == 1 and st["available"] is False
    assert "API key not valid" in st["last_error"] and "bad" not in st["last_error"].replace("API key", "")


@pytest.mark.parametrize("code", [429, 503])
def test_gemini_quota_or_overload_marks_unavailable(monkeypatch, code):
    msg = "Quota exceeded for metric generate_content_free_tier_requests" if code == 429 else "The model is overloaded."
    _patch_gemini(monkeypatch, lambda url, *a: _gemini_reply(url, {"error": {"code": code, "message": msg}}, code=code))
    p = GeminiProvider(api_key="k")
    with pytest.raises(LLMError):
        p.complete_text("s", [{"role": "user", "content": "x"}])
    st = p.status()
    assert st["available"] is False and str(code) in st["last_error"]  # template path until the cooldown ends
    assert msg[:40] in st["last_error"]  # Google's reason shows on /health


def test_gemini_blocked_or_empty_answer_is_failure(monkeypatch):
    _patch_gemini(monkeypatch, lambda url, *a: _gemini_reply(url, {"candidates": [{"finishReason": "SAFETY"}]}))
    p = GeminiProvider(api_key="k")
    with pytest.raises(LLMError, match="SAFETY"):
        p.complete_text("s", [{"role": "user", "content": "x"}])


def test_gemini_without_key_is_unavailable(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    _patch_gemini(monkeypatch, lambda *a: pytest.fail("no request without a key"))
    p = GeminiProvider()
    assert p.status()["available"] is False
    with pytest.raises(LLMError):
        p.complete_text("s", [{"role": "user", "content": "x"}])
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert GeminiProvider().api_key == "from-env"


# --- Anthropic API -------------------------------------------------------------------
def _resp(text, stop="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="..."),
                                    SimpleNamespace(type="text", text=text)], stop_reason=stop)


class _Msgs:
    def __init__(self, fn):
        self.create = fn


def test_anthropic_uses_beta_fallbacks_and_json_schema():
    seen = {}

    def beta_create(**kw):
        seen.update(kw)
        return _resp('{"business_type": "Kirana store"}')

    client = SimpleNamespace(beta=SimpleNamespace(messages=_Msgs(beta_create)),
                             messages=_Msgs(lambda **kw: pytest.fail("plain create not expected")))
    p = AnthropicProvider(client=client, model="claude-opus-5-5")
    out = p.complete_json("sys", [{"role": "user", "content": "kirana"}], {"type": "object"})
    assert out == {"business_type": "Kirana store"}
    assert seen["betas"] == [FALLBACK_BETA] and seen["fallbacks"] == "default"
    assert seen["model"] == "claude-opus-5-5" and seen["max_tokens"] == 8000
    assert seen["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}}
    for banned in ("temperature", "top_p", "top_k"):
        assert banned not in seen
    assert seen["messages"][-1]["role"] == "user"  # no assistant prefill


def test_anthropic_retries_plain_create_when_fallbacks_unsupported():
    plain = {}

    def beta_create(**kw):
        raise TypeError("create() got an unexpected keyword argument 'fallbacks'")

    def plain_create(**kw):
        plain.update(kw)
        return _resp("Namaste!")

    client = SimpleNamespace(beta=SimpleNamespace(messages=_Msgs(beta_create)), messages=_Msgs(plain_create))
    p = AnthropicProvider(client=client)
    assert p.complete_text("sys", [{"role": "user", "content": "hi"}]) == "Namaste!"
    assert "betas" not in plain and "fallbacks" not in plain
    assert "format" not in plain["output_config"]  # text call: no JSON format


def test_anthropic_refusal_is_failure():
    client = SimpleNamespace(beta=SimpleNamespace(messages=_Msgs(lambda **kw: _resp("", stop="refusal"))),
                             messages=_Msgs(lambda **kw: _resp("")))
    p = AnthropicProvider(client=client)
    with pytest.raises(LLMError):
        p.complete_text("s", [{"role": "user", "content": "x"}])
    assert p.last_error == "refusal"


def test_bedrock_plain_messages_create():
    seen = {}

    def create(**kw):
        seen.update(kw)
        return _resp('{"city": "Pune"}')

    p = BedrockProvider(client=SimpleNamespace(messages=_Msgs(create)), model="anthropic.claude-opus-5-5")
    assert p.complete_json("s", [{"role": "user", "content": "x"}], {"type": "object"}) == {"city": "Pune"}
    assert "betas" not in seen and "fallbacks" not in seen and seen["model"] == "anthropic.claude-opus-5-5"


# --- validation of LLM text ------------------------------------------------------------
def test_validate_llm_text_rejects_new_prices_and_products():
    kw = dict(allowed_amounts={999, 1179}, allowed_products={"P01"}, lang="en")
    assert nlg.validate_llm_text("Biz Fibre 100 costs ₹999 a month (₹1,179 with GST).", **kw)
    assert not nlg.validate_llm_text("Biz Fibre 100 costs ₹899 a month.", **kw)
    assert not nlg.validate_llm_text("Get Biz Fibre 100 and Managed SD-WAN for ₹999.", **kw)
    assert not nlg.validate_llm_text("Biz Fibre 100 costs ₹999 a month.", **{**kw, "lang": "hi"})  # wrong script


class FakeProvider:
    name, model = "fake", "fake-3b"

    def __init__(self, json_out=None, text_out=None):
        self.json_out, self.text_out, self.calls = json_out, text_out, []

    def available(self):
        return True

    def complete_json(self, system, messages, json_schema, timeout=None):
        self.calls.append("json")
        if isinstance(self.json_out, Exception):
            raise self.json_out
        return self.json_out

    def complete_text(self, system, messages, timeout=None):
        self.calls.append("text")
        if self.text_out is None:
            raise LLMError("down")
        return self.text_out(messages[0]["content"]) if callable(self.text_out) else self.text_out

    def status(self):
        return {"provider": self.name}


def _dialog(provider):
    from app.advisor.dialog import Dialog
    from app.schemas.common import BusinessProfile

    return Dialog(state="GREETING", profile=BusinessProfile(), meta={}, language="en", provider=provider)


def test_llm_fills_gaps_but_deterministic_wins():
    prov = FakeProvider(json_out={"business_type": "Mobile repair shop", "city": "Mheri Indaur", "employee_count": 40,
                                  "num_sites": None, "has_gstin": False, "has_udyam": None, "monthly_budget_inr": None,
                                  "current_internet": None, "needs": []},
                        text_out=None)
    d = _dialog(prov)
    d.start()
    r = d.handle("I fix phones near Rajwada, Indore, 2 people")
    assert d.profile.city == "Indore" and d.profile.employee_count == 2  # deterministic values kept
    assert d.profile.business_type == "Mobile repair shop"  # gap filled by the LLM
    # The message never mentions GST, so the LLM's guessed has_gstin=False is rejected
    # (3B local models invent facts) and the advisor asks instead of assuming.
    assert d.profile.has_gstin is None
    assert r.llm_used is True and "json" in prov.calls
    r = d.handle("no GST")
    assert d.profile.has_gstin is False
    assert r.recommendation is not None


def test_llm_polish_with_invented_price_falls_back_to_template(monkeypatch):
    monkeypatch.setenv("UDYAM_ADVISOR_POLISH", "on")
    prov = FakeProvider(json_out={}, text_out="Special offer: Biz Fibre 100 for just ₹1!")
    d = _dialog(prov)
    d.start()
    r = d.handle("Kirana store in Indore, 3 staff, no GST, need UPI billing")
    text = r.messages[-1].text
    assert "₹1!" not in text and "₹1,099" in text  # template shows the real P01 list price


def test_llm_polish_valid_is_used(monkeypatch):
    monkeypatch.setenv("UDYAM_ADVISOR_POLISH", "on")
    prov = FakeProvider(json_out={}, text_out=lambda draft: "Here's a warm hello!\n" + draft)
    d = _dialog(prov)
    d.start()
    r = d.handle("Kirana store in Indore, 3 staff, no GST, need UPI billing")
    assert r.messages[-1].text.startswith("Here's a warm hello!") and r.llm_used


def test_llm_polish_keeps_working_when_the_owner_gives_a_budget(monkeypatch):
    # The draft says "fits within your budget of ₹3,000"; that amount is the owner's, not an invented price.
    monkeypatch.setenv("UDYAM_ADVISOR_POLISH", "on")
    prov = FakeProvider(json_out={}, text_out=lambda draft: "Here's a warm hello!\n" + draft)
    d = _dialog(prov)
    d.start()
    r = d.handle("Kirana store in Indore, 3 staff, no GST, need UPI billing, budget 3000")
    assert "3,000" in r.messages[-1].text
    assert r.messages[-1].text.startswith("Here's a warm hello!") and r.llm_used


def test_llm_errors_never_break_the_flow():
    prov = FakeProvider(json_out=LLMError("timeout"), text_out=None)
    d = _dialog(prov)
    d.start()
    r = d.handle("Kirana store in Indore, 3 staff, no GST, need UPI billing")
    assert r.recommendation is not None and r.llm_used is False


def test_polish_off_for_small_local_models_by_default(monkeypatch):
    monkeypatch.delenv("UDYAM_ADVISOR_POLISH", raising=False)
    prov = FakeProvider(json_out={}, text_out=lambda draft: "X " + draft)
    d = _dialog(prov)
    d.start()
    d.handle("Kirana store in Indore, 3 staff, no GST, need UPI billing")
    assert "text" not in prov.calls


def test_polish_on_by_default_for_hosted_models(monkeypatch):
    from app.advisor.dialog import _polish_enabled

    monkeypatch.delenv("UDYAM_ADVISOR_POLISH", raising=False)
    assert all(_polish_enabled(SimpleNamespace(name=n)) for n in ("anthropic", "bedrock", "gemini"))
    assert not _polish_enabled(SimpleNamespace(name="ollama"))


def test_llm_null_business_type_rejects_an_unknown_phrase(monkeypatch):
    # Gemini read "astrologer" as no business type? Then the raw phrase is dropped and the question asked again.
    monkeypatch.setattr(get_settings(), "llm_provider", "gemini")
    prov = FakeProvider(json_out={"business_type": None}, text_out=None)
    d = _dialog(prov)
    d.start()
    d.handle("astrologer")
    assert d.profile.business_type is None and d.state == "ASK_BUSINESS" and "json" in prov.calls

    prov = FakeProvider(json_out={"business_type": "Astrology consultancy"}, text_out=None)
    d = _dialog(prov)
    d.start()
    d.handle("astrologer")
    assert d.profile.business_type == "Astrology consultancy" and d.state == "ASK_SCALE"


def test_small_talk_makes_no_llm_call():
    # "am i audible?" used to go to the model for slot extraction (12 s on the live free tier) and then skip a question.
    prov = FakeProvider(json_out={"business_type": "Audio shop"}, text_out=lambda draft: draft)
    d = _dialog(prov)
    d.start()
    for said in ("am i audible?", "Hello!", "who are you?", "thanks"):
        r = d.handle(said)
        assert prov.calls == [] and r.llm_used is False, said
        assert d.state == "ASK_BUSINESS" and d.profile.business_type is None
