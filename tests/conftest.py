"""Shared helpers: put the project on sys.path, and a `db` fixture with a freshly seeded temp DB."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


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
