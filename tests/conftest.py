"""Shared helpers: put the project on sys.path, and a `db` fixture with a freshly seeded temp DB."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


@pytest.fixture(autouse=True)
def no_llm(tmp_path, monkeypatch):
    """No test may spend free-tier requests or touch the real counters. The E2E suite is the exception: it is meant to."""
    if os.getenv("E2E") == "1":
        return
    monkeypatch.setenv("PARSER_MODE", "rules")
    for name in ("STT_MODEL", "STT_PATIENCE", "VOICE_ACK", "NEW_CUSTOMERS"):
        monkeypatch.delenv(name, raising=False)  # the owner's .env must not change what the tests see
    monkeypatch.setenv("LLM_USAGE_FILE", str(tmp_path / "llm_usage.json"))
    monkeypatch.setenv("PARSE_CACHE_FILE", str(tmp_path / "parse_cache.json"))


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Path of a freshly seeded temp DB; every server and get_conn() use it through DB_PATH."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(path))
    from seed import seed

    seed()
    return path


@pytest.fixture
def pid(db):
    """pid("Maggi") -> id of the first product whose name starts with that text."""
    from common.db import get_conn

    def find(name: str) -> int:
        with get_conn() as conn:
            return conn.execute("SELECT id FROM products WHERE name LIKE ? ORDER BY id", (name + "%",)).fetchone()["id"]

    return find
