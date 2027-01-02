"""Customer memory server tests. Calls tool functions directly (not via MCP) against a fresh temp DB."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from servers import customer_server as cs  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from seed import seed

    seed()


def rohan() -> int:
    return cs.find_customer("Rohan")["customer_id"]


def test_find_by_name_typo_and_phone():
    assert cs.find_customer("rohan")["name"] == "Rohan Sharma"
    assert cs.find_customer("Rohun Sharma")["name"] == "Rohan Sharma"
    assert cs.find_customer("9820022222")["name"] == "Priya Iyer"
    assert cs.find_customer("+91 98300-33333")["name"] == "Abdul Khan"
    assert cs.find_customer("Zebediah") == {"found": False}
    assert cs.find_customer("9999999999") == {"found": False}


def test_get_customer_by_id():
    card = cs.get_customer(1)
    assert (card["name"], card["spoken_hi"]) == ("Rohan Sharma", "रोहन")
    assert cs.get_customer(0)["name"] == "Walk-in" and cs.get_customer(0) == cs.get_customer(0)
    assert cs.get_customer(999) == {"found": False}


def test_create_customer_and_no_duplicate_phone():
    new = cs.create_customer("Meena", "98400 44444")
    assert new["created"] and new["customer_id"]
    assert cs.find_customer("meena")["customer_id"] == new["customer_id"]
    again = cs.create_customer("Meena Devi", "+91 98400 44444")
    assert not again["created"] and again["customer_id"] == new["customer_id"]
    assert not cs.create_customer("Walk-in")["created"]  # the shared row


@pytest.mark.parametrize("phrase", ["biscuit", "biskut", "cookies", "woh wala biscuit jo pichli baar liya tha"])
def test_rohan_last_biscuit_is_good_day(phrase):
    r = cs.get_last_purchased(rohan(), phrase)
    assert r["found"] and r["category"] == "biscuit"
    assert r["name"] == "Britannia Good Day Cashew 75g"
    assert r["product_id"] and r["date"]


def test_last_purchased_not_found():
    assert not cs.get_last_purchased(rohan(), "soap")["found"]  # never bought soap
    assert not cs.get_last_purchased(rohan(), "xyzzy")["found"]


def test_rohan_history_pattern_and_usual():
    h = cs.get_purchase_history(rohan())
    assert "Maggi" in h["pattern"] and "Sunday" in h["pattern"]
    assert h["usual_items"][0]["name"].startswith("Maggi")
    assert len(h["usual_items"]) == 3
    assert len(h["visits"]) == 4
    dates = [v["date"] for v in h["visits"]]
    assert dates == sorted(dates, reverse=True)
    assert cs.get_purchase_history(rohan(), limit=2)["visits"] == h["visits"][:2]


def test_no_pattern_for_occasional_customer():
    abdul = cs.find_customer("Abdul")["customer_id"]
    assert cs.get_purchase_history(abdul)["pattern"] is None


def test_record_purchase_updates_last_purchased():
    cid = rohan()
    marie = cs.get_last_purchased(cs.find_customer("Priya")["customer_id"], "biscuit")["product_id"]
    assert cs.record_purchase(cid, [{"product_id": marie, "qty": 1, "price": 40}], bill_id=1) == {"ok": True, "recorded": 1}
    assert cs.get_last_purchased(cid, "biscuit")["name"] == "Britannia Marie Gold 250g"
    assert not cs.record_purchase(cid, [{"product_id": 99999, "qty": 1, "price": 1}], bill_id=2)["ok"]
    assert not cs.record_purchase(424242, [{"product_id": marie, "qty": 1, "price": 1}], bill_id=2)["ok"]
