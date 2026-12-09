from __future__ import annotations

import pytest


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """A fresh SQLite database per test, with the agent registry seeded."""
    monkeypatch.setenv("RADHA_DB_PATH", str(tmp_path / "radha.db"))
    monkeypatch.setenv("RADHA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)  # deterministic offline tests

    from app.db import init_db

    init_db()
    yield tmp_path
