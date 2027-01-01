"""Bug d: a bill can never hold more than what is on the shelf."""
import pytest

from common.db import get_conn
from servers import billing_server as bs

pytestmark = pytest.mark.usefixtures("db")
ROHAN = 1


@pytest.fixture(params=["create", "update"])
def make(request, pid):
    """The same rules for create_draft_bill and update_draft_bill."""
    if request.param == "create":
        return lambda items: bs.create_draft_bill(ROHAN, items)
    bill_id = bs.create_draft_bill(ROHAN, [{"product_id": pid("Lux"), "qty": 1}])["bill_id"]
    return lambda items: bs.update_draft_bill(bill_id, items)


def test_qty_is_capped_at_stock(make, pid):
    m = pid("Maggi")
    b = make([{"product_id": m, "qty": 50}])
    assert [(l["product_id"], l["qty"]) for l in b["lines"]] == [(m, 5)] and b["total"] == 70
    assert b["adjusted"] == [{"product_id": m, "name": "Maggi 2-Minute Noodles 70g", "asked": 50, "given": 5}]


def test_duplicate_lines_are_added_up_before_the_cap(make, pid):
    b = make([{"product_id": pid("Maggi"), "qty": 3}, {"product_id": pid("Maggi"), "qty": 4}])
    assert b["lines"][0]["qty"] == 5 and b["adjusted"][0]["asked"] == 7


def test_out_of_stock_item_is_dropped_and_reported(make, pid):
    b = make([{"product_id": pid("Maggi"), "qty": 1}, {"product_id": pid("Amul"), "qty": 2}])
    assert [l["product_id"] for l in b["lines"]] == [pid("Maggi")] and b["total"] == 14
    assert b["adjusted"] == [{"product_id": pid("Amul"), "name": "Amul Taaza Milk 500ml", "asked": 2, "given": 0}]


def test_nothing_adjusted_is_an_empty_list(make, pid):
    assert make([{"product_id": pid("Maggi"), "qty": 5}])["adjusted"] == []


def test_nothing_left_is_an_error_and_saves_nothing(make, pid):
    with get_conn() as conn:
        before = conn.execute("SELECT * FROM bills").fetchall()
    res = make([{"product_id": pid("Amul"), "qty": 1}])
    assert "stock" in res["error"] and "bill_id" not in res
    assert res["adjusted"][0]["given"] == 0
    with get_conn() as conn:
        assert conn.execute("SELECT * FROM bills").fetchall() == before
