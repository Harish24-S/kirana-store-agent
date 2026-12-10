"""Host logs missed demand (out-of-stock requests) and the seed keeps the demo facts. Fresh temp DB, no LLM."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from agent.host import KiranaAgent  # noqa: E402
from common.db import get_conn  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from seed import seed

    seed()


def q(sql, args=()):
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def test_log_missed_uses_substitute_in_bill():
    before = q("SELECT COUNT(*) AS n FROM missed_demand")[0]["n"]
    st = {"subs": [{"for": {"product_id": 4, "stock": 0}, "alternatives": [{"product_id": 6}, {"product_id": 5}]}],
          "last_bill": {"lines": [{"product_id": 5}]}}
    KiranaAgent._log_missed({"id": 1}, st)
    rows = q("SELECT customer_id, product_id, substitute_id FROM missed_demand ORDER BY id DESC LIMIT 1")
    assert rows == [{"customer_id": 1, "product_id": 4, "substitute_id": 5}]
    assert q("SELECT COUNT(*) AS n FROM missed_demand")[0]["n"] == before + 1


def test_seed_history_spans_a_month_and_keeps_demo_stock():
    days = q("SELECT COUNT(DISTINCT date(created_at)) AS n FROM bills WHERE status = 'confirmed'")[0]["n"]
    assert days >= 28
    stock = {r["name"]: (r["stock"], r["reorder_level"]) for r in q("SELECT name, stock, reorder_level FROM products")}
    assert stock["Amul Taaza Milk 500ml"][0] == 0 and stock["Maggi 2-Minute Noodles 70g"] == (5, 5)
    assert q("SELECT status FROM reorder_drafts") == []
