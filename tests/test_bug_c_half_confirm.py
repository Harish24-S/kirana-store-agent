"""Bug c: a confirm that stopped halfway can be run again; each effect happens once per bill."""
import asyncio

import pytest

from common.db import get_conn
from servers import billing_server as bs
from servers import customer_server as cs
from servers import inventory_server as inv
from servers import supplier_server as sup

pytestmark = pytest.mark.usefixtures("db")
ROHAN = 1


def one(sql, args=()):
    with get_conn() as conn:
        return next(iter(conn.execute(sql, args).fetchone().values()))


def stock(product_id):
    return one("SELECT stock FROM products WHERE id = ?", (product_id,))


@pytest.fixture
def bill(pid):
    b = bs.create_draft_bill(ROHAN, [{"product_id": pid("Maggi"), "qty": 2}, {"product_id": pid("Mother Dairy"), "qty": 1}])
    return bs.confirm_bill(b["bill_id"])


def qtys(bill):
    return [{"product_id": i["product_id"], "qty": i["qty"]} for i in bill["items"]]


def test_confirm_twice_returns_the_normal_result(bill):
    again = bs.confirm_bill(bill["bill_id"])
    assert again == {**bill, "already_confirmed": True}
    assert "already_confirmed" not in bill and "error" not in again


def test_deduct_stock_once_per_bill(bill, pid):
    first = inv.deduct_stock(qtys(bill), bill_id=bill["bill_id"])
    again = inv.deduct_stock(qtys(bill), bill_id=bill["bill_id"])
    assert first["ok"] and "repeated" not in first
    assert again == {**first, "repeated": True}
    assert stock(pid("Maggi")) == 3 and stock(pid("Mother Dairy")) == 19


def test_record_purchase_once_per_bill(bill):
    before = one("SELECT COUNT(*) FROM purchases")
    first = cs.record_purchase(customer_id=ROHAN, items=bill["items"], bill_id=bill["bill_id"])
    again = cs.record_purchase(customer_id=ROHAN, items=bill["items"], bill_id=bill["bill_id"])
    assert first == {"ok": True, "recorded": 2} and again == {**first, "repeated": True}
    assert one("SELECT COUNT(*) FROM purchases") == before + 2


def test_reorder_drafts_once_per_bill(bill, pid):
    ids = [pid("Maggi"), pid("Amul")]
    first = sup.draft_reorder_message(ids, bill_id=bill["bill_id"])
    again = sup.draft_reorder_message(ids, bill_id=bill["bill_id"])
    assert len(first["drafts"]) == 2 and again == {**first, "repeated": True}
    assert one("SELECT COUNT(*) FROM reorder_drafts") == 2


def test_without_bill_id_nothing_is_remembered(pid):
    for _ in range(2):
        assert "repeated" not in inv.deduct_stock([{"product_id": pid("Lux"), "qty": 1}])
        assert "repeated" not in cs.record_purchase(customer_id=ROHAN, items=[{"product_id": pid("Lux"), "qty": 1, "price": 38}])
        assert "repeated" not in sup.draft_reorder_message([pid("Maggi")])
    assert stock(pid("Lux")) == 18
    assert one("SELECT COUNT(*) FROM bill_effects") == 0


def test_failed_effect_is_not_stored_and_can_be_retried(bill, pid):
    with get_conn() as conn:
        conn.execute("UPDATE products SET stock = 1 WHERE id = ?", (pid("Maggi"),))
    assert not inv.deduct_stock(qtys(bill), bill_id=bill["bill_id"])["ok"]
    with get_conn() as conn:
        conn.execute("UPDATE products SET stock = 5 WHERE id = ?", (pid("Maggi"),))
    retry = inv.deduct_stock(qtys(bill), bill_id=bill["bill_id"])
    assert retry["ok"] and "repeated" not in retry and stock(pid("Maggi")) == 3


def test_effect_and_its_row_are_one_transaction(bill, pid):
    """If the bill_effects row can't be written, the stock change must not stay behind."""
    with get_conn() as conn:
        conn.execute("CREATE TRIGGER boom BEFORE INSERT ON bill_effects BEGIN SELECT RAISE(ABORT, 'crash'); END")
    with pytest.raises(Exception, match="crash"):
        inv.deduct_stock(qtys(bill), bill_id=bill["bill_id"])
    assert stock(pid("Maggi")) == 5


@pytest.mark.parametrize("call", [
    lambda: inv.deduct_stock([{"product_id": 1, "qty": 1}], bill_id=99999),
    lambda: cs.record_purchase(customer_id=ROHAN, items=[{"product_id": 1, "qty": 1, "price": 14}], bill_id=99999),
    lambda: sup.draft_reorder_message([1], bill_id=99999),
])
def test_unknown_bill_is_a_clean_error(call):
    assert "99999" in call()["error"]
    assert stock(1) == 5


@pytest.mark.parametrize("server,tool", [("inventory", "deduct_stock"), ("customer_memory", "record_purchase"),
                                         ("inventory", "get_low_stock"), ("supplier", "draft_reorder_message")])
def test_host_confirm_resumes_after_stopping_halfway(pid, server, tool):
    """The connection drops at one step; saying "haan" again finishes the order with no double effects."""
    from agent.host import KiranaAgent

    b = bs.create_draft_bill(ROHAN, [{"product_id": pid("Maggi"), "qty": 2}])
    purchases = one("SELECT COUNT(*) FROM purchases")

    class BrokenAt:
        def __init__(self, session):
            self.session = session

        async def call_tool(self, name, args):
            if name == tool:
                raise ConnectionError("connection lost")
            return await self.session.call_tool(name, args)

    async def go():
        ctx = {"customer": {"id": ROHAN, "name": "Rohan Sharma"}, "pending_bill_id": b["bill_id"]}
        async with KiranaAgent() as agent:
            good = agent.sessions[server]
            agent.sessions[server] = BrokenAt(good)
            _, _, pending = await agent.run_turn([{"role": "user", "content": "haan"}], ctx)
            assert pending == b["bill_id"]  # still open, so the retry reaches the confirm workflow
            agent.sessions[server] = good
            reply, _, pending = await agent.run_turn([{"role": "user", "content": "haan"}], {**ctx, "pending_bill_id": pending})
            assert pending is None and "confirm ho gaya" in reply

    asyncio.run(go())
    assert stock(pid("Maggi")) == 3
    assert one("SELECT COUNT(*) FROM purchases") == purchases + 1
    assert one("SELECT COUNT(*) FROM reorder_drafts") == 2  # Maggi (Gupta) and Amul at 0 (Sharma Dairy)
