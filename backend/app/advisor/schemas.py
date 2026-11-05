"""Advisor API contracts. OWNERSHIP: advisor agent (frontend + whatsapp depend on these)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.commerce import QuoteOut, Recommendation
from app.schemas.common import BusinessProfile, LanguageCode

MessageKind = Literal["text", "question", "recommendation", "explanation", "error"]
DialogState = Literal["GREETING", "ASK_BUSINESS", "ASK_SCALE", "ASK_CONNECTIVITY", "ASK_BUDGET_REG",
                      "RECOMMENDED", "REFINE"]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    kind: MessageKind = "text"


class QuickReply(BaseModel):
    id: str  # e.g. "bt:Kirana store", "emp:3", "gst:no", "act:quote"
    label: str


class AdvisorTurn(BaseModel):
    session_id: str
    journey_id: str | None = None
    language: str
    state: str
    messages: list[ChatMessage] = Field(default_factory=list)
    quick_replies: list[QuickReply] = Field(default_factory=list)
    profile: BusinessProfile
    missing_slots: list[str] = Field(default_factory=list)
    recommendation: Recommendation | None = None
    reasons_localized: dict[str, str] = Field(default_factory=dict)
    quote_preview: QuoteOut | None = None
    done: bool = False
    llm_used: bool = False


class SessionCreateIn(BaseModel):
    language: LanguageCode = "en"
    channel: Literal["web", "whatsapp", "assisted", "voice"] = "web"
    partner_code: str | None = None
    assisted: bool = False
    prefill_profile: BusinessProfile | None = None


class MessageIn(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    quick_reply_id: str | None = Field(default=None, max_length=120)


class ProfilePatchIn(BusinessProfile):
    """Any BusinessProfile fields (only the ones sent are applied)."""

    recommend_now: bool = False  # force a recommendation even if slots are missing


class ExplainIn(BaseModel):
    product_id: str
    language: LanguageCode = "en"


class ExplainOut(BaseModel):
    product_id: str
    language: str
    text: str
    llm_used: bool = False
