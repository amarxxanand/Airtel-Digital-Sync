"""Who may polish replies and whose inferred needs are trusted (dialog._polish_enabled / _trust_needs), and the
single extraction path shared by the dialog and the NLU benchmark (dialog.extract_slots)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.advisor import dialog
from app.core.config import get_settings


class Encoder:
    """Stand-in for LocalNluProvider: fills gaps, cannot write text."""

    name, model = "local_nlu", "tiny"

    def __init__(self, out=None, trusted=True):
        self.out, self.trusted, self.calls = out or {}, trusted, 0

    def available(self):
        return True

    def trusts_needs(self):
        if isinstance(self.trusted, Exception):
            raise self.trusted
        return self.trusted

    def complete_json(self, system, messages, json_schema, timeout=None):
        self.calls += 1
        return dict(self.out)

    def complete_text(self, *a, **k):  # pragma: no cover - must never be called
        raise AssertionError("encoders never polish")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("UDYAM_ADVISOR_POLISH", raising=False)
    monkeypatch.delenv("UDYAM_ADVISOR_TRUST_NEEDS", raising=False)


def test_encoders_never_polish_even_when_forced(monkeypatch):
    assert not dialog._polish_enabled(Encoder())
    monkeypatch.setenv("UDYAM_ADVISOR_POLISH", "on")
    assert not dialog._polish_enabled(Encoder())
    assert dialog._polish_enabled(SimpleNamespace(name="ollama"))  # "on" still forces the others


def test_polish_mode_setting_applies_when_the_env_is_unset(monkeypatch):
    monkeypatch.setattr(get_settings(), "advisor_polish_mode", "off")
    assert not dialog._polish_enabled(SimpleNamespace(name="gemini"))
    monkeypatch.setattr(get_settings(), "advisor_polish_mode", "on")
    assert dialog._polish_enabled(SimpleNamespace(name="ollama"))
    monkeypatch.setenv("UDYAM_ADVISOR_POLISH", "off")  # the older variable still wins
    assert not dialog._polish_enabled(SimpleNamespace(name="ollama"))


def test_needs_trust_follows_the_model_card():
    assert dialog._trust_needs(Encoder(trusted=True))
    assert not dialog._trust_needs(Encoder(trusted=False))
    assert not dialog._trust_needs(Encoder(trusted=RuntimeError("card unreadable")))
    assert dialog._trust_needs(SimpleNamespace(name="gemini"))
    assert not dialog._trust_needs(SimpleNamespace(name="ollama"))
    assert not dialog._trust_needs(None)


def test_needs_trust_overrides(monkeypatch):
    monkeypatch.setenv("UDYAM_ADVISOR_TRUST_NEEDS", "off")
    assert not dialog._trust_needs(SimpleNamespace(name="gemini"))
    monkeypatch.setenv("UDYAM_ADVISOR_TRUST_NEEDS", "on")
    assert dialog._trust_needs(SimpleNamespace(name="ollama"))
    monkeypatch.delenv("UDYAM_ADVISOR_TRUST_NEEDS")
    monkeypatch.setattr(get_settings(), "advisor_trust_needs", "off")
    assert not dialog._trust_needs(Encoder(trusted=True))


def test_extract_slots_merges_a_trusted_encoder():
    # "Customers should pay by phone" carries no keyword; only the model can read it as upi_pos.
    out = {"business_type": None, "city": None, "employee_count": None, "num_sites": None, "has_gstin": True,
           "has_udyam": None, "monthly_budget_inr": None, "current_internet": None, "needs": ["upi_pos"]}
    slots, used = dialog.extract_slots("customers should pay by phone at my counter", [], Encoder(out))
    assert used and slots["needs"] == ["upi_pos"]
    assert "has_gstin" not in slots  # no GST evidence in the text: the guard still applies to encoders
    slots, used = dialog.extract_slots("customers should pay by phone at my counter", [], Encoder(out, trusted=False))
    assert used and "needs" not in slots


def test_extract_slots_skips_the_provider_when_nothing_is_missing():
    enc = Encoder({"needs": ["cctv"]})
    slots, used = dialog.extract_slots("kirana store in Indore, 3 staff, no GST, need UPI billing", [], enc)
    assert not used and enc.calls == 0 and slots["business_type"] == "Kirana store"


def test_dialog_uses_the_shared_path():
    enc = Encoder({"business_type": None, "needs": []})
    d = dialog.Dialog(state="GREETING", profile=dialog.BusinessProfile(), meta={}, language="en", provider=enc)
    d.start()
    r = d.handle("my voice is coming?")  # not small talk to the regexes, and not a business to the model
    assert enc.calls == 1 and r.llm_used and d.profile.business_type is None and d.state == "ASK_BUSINESS"
