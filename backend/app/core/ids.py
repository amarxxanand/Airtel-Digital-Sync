"""Readable IDs and unguessable tokens."""

from __future__ import annotations

import secrets
import string

_ALPHABET = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"


def new_id(prefix: str, length: int = 8) -> str:
    """Human-friendly id like 'Q-7K2M9XQA' (no O/0/I/1 confusion)."""
    return f"{prefix}-" + "".join(secrets.choice(_ALPHABET) for _ in range(length))


def new_token(nbytes: int = 18) -> str:
    """Unguessable URL-safe token for magic links / share links."""
    return secrets.token_urlsafe(nbytes)
