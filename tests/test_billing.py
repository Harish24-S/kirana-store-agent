"""Billing server tests. Calls tool functions directly (not via MCP) against a fresh temp DB."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from common.db import get_conn  # noqa: E402
from servers import billing_server as bs  # noqa: E402

MAGGI, GOOD_DAY, MILK = "Maggi 2-Minute Noodles 70g", "Britannia Good Day Cashew 75g", "Mother Dairy Toned Milk 500ml"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from seed import seed

    seed()


def prod(name: str) -> dict:
    with get_conn() as conn:
        return conn.execute("SELECT id, price FROM products WHERE name = ?", (name,)).fetchone()


def pid(name: str) -> int:
    return prod(name)["id"]


ROHAN = 1


def test_create_draft_uses_db_prices():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 2}, {"product_id": pid(GOOD_DAY), "qty": 1}])
    assert b["status"] == "draft" and b["bill_id"]
    by = {l["name"]: l for l in b["lines"]}
    assert by[MAGGI] == {"product_id": pid(MAGGI), "name": MAGGI, "qty": 2, "unit_price": 14, "line_total": 28}
    assert by[GOOD_DAY]["line_total"] == prod(GOOD_DAY)["price"]
    assert b["total"] == 28 + prod(GOOD_DAY)["price"]
    t = b["bill_text"]
    assert t.startswith(f"🧾 Bill #{b['bill_id']} – Rohan Sharma")
    assert f"2 x {MAGGI} @14 = ₹28" in t
    assert t.endswith(f"Total: ₹{b['total']}")


def test_caller_price_is_ignored():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 1, "price": 1}])
    assert b["total"] == 14


def test_duplicate_items_are_merged():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 1}, {"product_id": pid(MAGGI), "qty": 2}])
    assert len(b["lines"]) == 1 and b["lines"][0]["qty"] == 3 and b["total"] == 42


def test_total_rounds_to_rupee_half_up():
    with get_conn() as conn:
        conn.execute("UPDATE products SET price = 10.25 WHERE id = ?", (pid(MAGGI),))
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 2}])  # 20.50 -> 21
    assert b["lines"][0]["line_total"] == 20.5 and b["total"] == 21
    assert "@10.25 = ₹20.50" in b["bill_text"]


@pytest.mark.parametrize("items,needle", [
    ([], "no items"),
    ([{"product_id": 99999, "qty": 1}], "unknown product"),
    ([{"product_id": 1, "qty": 0}], "qty"),
    ([{"qty": 1}], "bad item"),
])
def test_create_draft_rejects_bad_items(items, needle):
    assert needle in bs.create_draft_bill(ROHAN, items)["error"]


def test_create_draft_unknown_customer():
    assert "not found" in bs.create_draft_bill(424242, [{"product_id": pid(MAGGI), "qty": 1}])["error"]


def test_update_draft_replaces_items():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 2}, {"product_id": pid(GOOD_DAY), "qty": 1}])
    # "biscuit hata do, ek aur doodh"
    u = bs.update_draft_bill(b["bill_id"], [{"product_id": pid(MAGGI), "qty": 2}, {"product_id": pid(MILK), "qty": 1}])
    assert u["bill_id"] == b["bill_id"] and u["status"] == "draft"
    assert {l["name"] for l in u["lines"]} == {MAGGI, MILK}
    assert u["total"] == 28 + prod(MILK)["price"]
    assert {**bs.get_bill(b["bill_id"]), "adjusted": []} == u
    assert "error" in bs.update_draft_bill(b["bill_id"], [])
    assert "not found" in bs.update_draft_bill(99999, [{"product_id": pid(MAGGI), "qty": 1}])["error"]


def test_confirm_bill_flow():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 2}, {"product_id": pid(MILK), "qty": 1}])
    c = bs.confirm_bill(b["bill_id"])
    assert c["status"] == "confirmed" and c["total"] == b["total"] and c["bill_text"] == b["bill_text"]
    assert sorted(c["items"], key=lambda i: i["product_id"]) == sorted(
        [{"product_id": pid(MAGGI), "qty": 2, "price": 14}, {"product_id": pid(MILK), "qty": 1, "price": prod(MILK)["price"]}],
        key=lambda i: i["product_id"],
    )
    assert bs.get_bill(b["bill_id"])["status"] == "confirmed"
    # Already confirmed: confirming again gives the same bill, editing is refused.
    assert bs.confirm_bill(b["bill_id"]) == {**c, "already_confirmed": True}
    assert "error" in bs.update_draft_bill(b["bill_id"], [{"product_id": pid(MAGGI), "qty": 1}])
    assert "not found" in bs.confirm_bill(99999)["error"]


def test_confirmed_bill_keeps_old_price():
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid(MAGGI), "qty": 1}])
    bs.confirm_bill(b["bill_id"])
    with get_conn() as conn:
        conn.execute("UPDATE products SET price = 99 WHERE id = ?", (pid(MAGGI),))
    assert bs.get_bill(b["bill_id"])["total"] == 14


def test_get_seeded_bill():
    g = bs.get_bill(1)
    assert g["status"] == "confirmed" and g["lines"] and g["total"] > 0
    assert "error" in bs.get_bill(99999)
