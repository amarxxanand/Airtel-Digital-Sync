"""PII masking, hashing, redaction and at-rest encryption helpers (DPDP Act 2023).

- Identifiers are masked at display level everywhere (UI, logs, partner portal).
- IPs / user agents in consent + audit logs are stored as salted hashes.
- A logging filter redacts identifiers that slip into log messages.
- Documents kept for manual review are encrypted at rest (Fernet / AES-128-CBC
  + HMAC-SHA256) and purged after the retention window.
"""

from __future__ import annotations

import hashlib
import logging
import re
from functools import lru_cache

from cryptography.fernet import Fernet

from app.core.config import get_settings

GSTIN_RE = re.compile(r"\b\d{2}[A-Z0-9]{10}[A-Z0-9]Z[A-Z0-9]\b")
UDYAM_RE = re.compile(r"\bUDYAM-[A-Z]{2}-\d{2}-\d{7}\b", re.IGNORECASE)
SYN_ID_RE = re.compile(r"\bSYN-ID-\d{4,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{10,16}(?!\d)")  # consumer / account numbers


def mask_gstin(gstin: str | None) -> str | None:
    """37NBLXS1145E1ZU -> 37NBL******E1ZU (first 5 + last 4 visible)."""
    if not gstin:
        return gstin
    g = gstin.strip().upper()
    if len(g) < 10:
        return "*" * len(g)
    return g[:5] + "*" * (len(g) - 9) + g[-4:]


def mask_udyam(udyam: str | None) -> str | None:
    """UDYAM-AP-00-5186772 -> UDYAM-AP-**-***6772."""
    if not udyam:
        return udyam
    u = udyam.strip().upper()
    m = re.fullmatch(r"(UDYAM-[A-Z]{2}-)(\d{2})-(\d{7})", u)
    if not m:
        return u[:6] + "*" * max(0, len(u) - 10) + u[-4:] if len(u) > 10 else "*" * len(u)
    return f"{m.group(1)}**-***{m.group(3)[-4:]}"


def mask_id_number(id_number: str | None) -> str | None:
    """SYN-ID-365512 -> SYN-ID-***512 ; generic: keep last 3."""
    if not id_number:
        return id_number
    s = id_number.strip()
    m = re.fullmatch(r"(SYN-ID-)(\d+)", s, re.IGNORECASE)
    if m:
        digits = m.group(2)
        return m.group(1).upper() + "*" * (len(digits) - 3) + digits[-3:]
    return "*" * max(0, len(s) - 3) + s[-3:]


def mask_number(value: str | None, keep_last: int = 4) -> str | None:
    """6982457282 -> ******7282 (consumer numbers, accounts)."""
    if not value:
        return value
    s = re.sub(r"\s", "", str(value))
    return "*" * max(0, len(s) - keep_last) + s[-keep_last:]


def mask_phone(phone: str | None) -> str | None:
    """9876543210 -> 98******10."""
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)[-10:]
    if len(digits) < 6:
        return "*" * len(digits)
    return digits[:2] + "*" * (len(digits) - 4) + digits[-2:]


def mask_person_name(name: str | None) -> str | None:
    """'Pooja Agarwal' -> 'Pooja A.' (for operational views, not the owner's own view)."""
    if not name:
        return name
    parts = name.split()
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0]}."


def redact_text(text: str) -> str:
    """Mask identifiers embedded in free text (log lines, LLM transcripts)."""
    if not text:
        return text
    text = UDYAM_RE.sub(lambda m: mask_udyam(m.group(0)) or "", text)
    text = GSTIN_RE.sub(lambda m: mask_gstin(m.group(0)) or "", text)
    text = SYN_ID_RE.sub(lambda m: mask_id_number(m.group(0)) or "", text)
    text = EMAIL_RE.sub("[email]", text)
    text = PHONE_RE.sub(lambda m: mask_phone(m.group(0)) or "", text)
    text = LONG_NUMBER_RE.sub(lambda m: mask_number(m.group(0)) or "", text)
    return text


def hash_pii(value: str | None) -> str | None:
    """Salted SHA-256 (truncated) for IPs / user agents in consent logs."""
    if not value:
        return None
    salt = get_settings().pii_hash_salt
    return hashlib.sha256(f"{salt}|{value}".encode()).hexdigest()[:24]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PIIRedactingFilter(logging.Filter):
    """Attach to handlers so identifiers never reach log storage in clear."""

    def filter(self, record: logging.LogRecord) -> bool:  # pragma: no cover - simple
        try:
            msg = record.getMessage()
        except Exception:
            return True
        redacted = redact_text(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def install_log_redaction() -> None:
    root = logging.getLogger()
    flt = PIIRedactingFilter()
    for handler in root.handlers:
        handler.addFilter(flt)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "app"):
        lg = logging.getLogger(name)
        lg.addFilter(flt)
        for handler in lg.handlers:
            handler.addFilter(flt)


@lru_cache
def _fernet() -> Fernet:
    settings = get_settings()
    key = settings.encryption_key
    if not key:
        key_file = settings.var_dir / "encryption.key"
        if key_file.exists():
            key = key_file.read_text(encoding="utf-8").strip()
        else:
            key = Fernet.generate_key().decode()
            key_file.write_text(key, encoding="utf-8")
            key_file.chmod(0o600)
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def decrypt_bytes(token: bytes) -> bytes:
    return _fernet().decrypt(token)
