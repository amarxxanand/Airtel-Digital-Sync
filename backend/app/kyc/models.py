"""ORM models for the kyc module (shared Base from app.core.db).

OWNERSHIP: kyc agent. Imported by app.core.db.init_db().
Use string IDs for cross-module references (no foreign keys).

Privacy: identifiers are stored masked in JSON columns; full extracted fields
needed for verification are Fernet-encrypted (``*_enc`` columns). Raw document
bytes are only persisted (encrypted, on disk) for MANUAL_REVIEW applications and
purged after ``settings.upload_retention_days``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class KycApplication(Base):
    __tablename__ = "kyc_applications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # KYC-XXXXXXXX
    journey_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    quote_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    status: Mapped[str] = mapped_column(String(24), default="consented")  # consented|documents|verified|withdrawn
    decision: Mapped[str] = mapped_column(String(24), default="PENDING", index=True)
    decision_reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # identifiers masked
    facts_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # encrypted verified facts
    specimen_id: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KycDocument(Base):
    __tablename__ = "kyc_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[str] = mapped_column(String(32), index=True)
    doc_type: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    mime: Mapped[str] = mapped_column(String(64))
    detected_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    type_confidence: Mapped[float | None] = mapped_column(nullable=True)
    readable: Mapped[bool] = mapped_column(default=True)
    quality: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fields_masked: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fields_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # full extraction, encrypted
    # Raw bytes kept in memory until verify; persisted (encrypted) only for MANUAL_REVIEW.
    stored_blob_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    superseded: Mapped[bool] = mapped_column(default=False)


class ConsentRecord(Base):
    __tablename__ = "kyc_consents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[str] = mapped_column(String(32), index=True)
    notice_version: Mapped[str] = mapped_column(String(32))
    language: Mapped[str] = mapped_column(String(8))
    purposes: Mapped[list] = mapped_column(JSON)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ua_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "kyc_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    application_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(32), default="customer")  # customer | system | reviewer
    action: Mapped[str] = mapped_column(String(48))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)  # redacted
