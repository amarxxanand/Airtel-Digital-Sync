"""Shared pytest fixtures. Tests run with an isolated var dir + SQLite DB and
the deterministic LLM provider ("none") so they never need a GPU or network."""

from __future__ import annotations

import os
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="udyam-test-")
os.environ["UDYAM_ENV"] = "test"
os.environ["UDYAM_VAR_DIR"] = _TMP
os.environ["UDYAM_DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ.setdefault("UDYAM_LLM_PROVIDER", "none")


@pytest.fixture(scope="session")
def app():
    from app.core.config import get_settings
    from app.core.db import reset_engine

    get_settings.cache_clear()
    reset_engine()
    from app.main import create_app

    return create_app()


@pytest.fixture(scope="session")
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(app):
    from app.core.db import get_sessionmaker, init_db

    init_db()
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
