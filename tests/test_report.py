"""The shop's numbers: the tools behind them, and the rules of the first dashboard (legacy/dashboard.py)."""
import asyncio
import json
from datetime import datetime, timedelta

import pytest

from common import report
from common.db import get_conn, init_schema
from servers.billing_server import confirm_bill, create_draft_bill, sales_summary
from servers.customer_server import due_today, record_purchase
from servers.inventory_server import missed_demand, note_missed_demand, note_request, stock_outlook, top_requests
from servers.supplier_server import draft_reorder_message, list_reorder_drafts, mark_draft_sent

MAGGI, AMUL, MOTHER, NANDINI = "Maggi 2-Minute Noodles 70g", "Amul Taaza Milk 500ml", "Mother Dairy Toned Milk 500ml", "Nandini Toned Milk 500ml"
NOON = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture(autouse=True)
def noon(db, monkeypatch):
    monkeypatch.setattr(report, "now", lambda: NOON)


@pytest.fixture
def no_sales(db):
    with get_conn() as conn:
        for t in ("bill_effects", "purchases", "bills", "missed_demand", "requested_items"):
            conn.execute(f"DELETE FROM {t}")


def q(sql, *args):
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def sell(pid, name, qty, when, status="confirmed", customer=1):
    with get_conn() as conn:
        p = conn.execute("SELECT * FROM products WHERE id = ?", (pid(name),)).fetchone()
        ts, line = when.isoformat(" ", "seconds"), {"product_id": p["id"], "name": p["name"], "qty": qty, "price": p["price"], "amount": p["price"] * qty}
        bill = conn.execute("INSERT INTO bills (customer_id, status, items_json, total, created_at) VALUES (?, ?, ?, ?, ?)",
                            (customer, status, json.dumps([line]), line["amount"], ts)).lastrowid
        if status == "confirmed":
            conn.execute("INSERT INTO purchases (customer_id, bill_id, product_id, qty, price, purchased_at) VALUES (?,?,?,?,?,?)",
                         (customer, bill, p["id"], qty, p["price"], ts))
    return line["amount"]


# ---------- sales ----------

def test_sales_today_against_yesterday_at_the_same_time(no_sales, pid):
    day = timedelta(days=1)
    a = sell(pid, MAGGI, 3, NOON - timedelta(hours=2)) + sell(pid, MOTHER, 1, NOON - timedelta(hours=1))
    b = sell(pid, MAGGI, 2, NOON - day - timedelta(hours=1))
    late = sell(pid, MAGGI, 9, NOON - day + timedelta(hours=3))  # after this time yesterday: not in the comparison
    sell(pid, MAGGI, 5, NOON - timedelta(hours=1), status="draft")  # never counts
    s = sales_summary()
    assert (s["total"], s["bills"], s["average_bill"], s["items_sold"]) == (a, 2, report.rupees(a / 2), 4)
    assert s["day_before"] == {"total": b, "bills": 1, "average_bill": b, "items_sold": 2, "until": "12:00"}
    assert s["change_percent"]["total"] == report.rupees((a - b) / b * 100) and s["change_percent"]["bills"] == 100
    assert [(p["name"], p["qty"]) for p in s["top_products"]] == [(MAGGI, 3), (MOTHER, 1)]
    y = sales_summary("yesterday")  # a past day is whole
    assert y["total"] == b + late and y["day_before"]["until"] is None


def test_sales_without_anything_to_compare(no_sales, pid):
    s = sales_summary()
    assert (s["total"], s["average_bill"], s["top_products"]) == (0, 0, []) and set(s["change_percent"].values()) == {None}
    assert "error" in sales_summary("parso")


def test_sales_follow_the_old_dashboard():
    """The queries in the "how it is calculated" table of legacy/dashboard.py, on the seeded shop."""
    today = NOON.date().isoformat()
    s = sales_summary()
    with get_conn() as conn:
        days, week, cats, inv = report.daily_sales(conn), report.top_products(conn), report.sales_by_category(conn), report.inventory(conn)
    assert s["total"] == q("SELECT COALESCE(SUM(total), 0) AS n FROM bills WHERE status = 'confirmed' AND date(created_at) = ? AND time(created_at) <= '12:00:00'", today)[0]["n"]
    assert len(days) == 14 and days[-1] == {"date": today, "total": s["total"]} or datetime.now() > NOON
    assert sum(d["total"] for d in days) == q("SELECT SUM(total) AS n FROM bills WHERE date(created_at) > date(?, '-14 days')", today)[0]["n"]
    top = q("SELECT product_id, SUM(qty) AS qty FROM purchases WHERE date(purchased_at) > date(?, '-7 days') GROUP BY product_id ORDER BY qty DESC LIMIT 5", today)
    assert [p["qty"] for p in week] == [t["qty"] for t in top]
    assert sum(c["amount"] for c in cats) == q("SELECT SUM(qty * price) AS n FROM purchases WHERE date(purchased_at) > date(?, '-30 days')", today)[0]["n"]
    assert inv["value"] == q("SELECT SUM(price * stock) AS n FROM products")[0]["n"] and inv["out"] + inv["low"] + inv["ok"] == 34


# ---------- stock ----------

def test_stock_outlook(no_sales, pid):
    with get_conn() as conn:
        conn.execute("UPDATE products SET stock = 100")
        conn.execute("UPDATE products SET stock = 0 WHERE name = ?", (AMUL,))
        conn.execute("UPDATE products SET stock = 2 WHERE name = ?", (NANDINI,))  # low, and it never sells
        conn.execute("UPDATE products SET stock = 20 WHERE name = ?", (MAGGI,))
    for ago in range(1, 15):
        sell(pid, MAGGI, 7, NOON - timedelta(days=ago))
    sell(pid, MAGGI, 50, NOON - timedelta(hours=1))  # today is not over: not in the average
    sell(pid, MAGGI, 50, NOON - timedelta(days=15))  # too long ago
    out = stock_outlook()
    assert out["counts"] == {"out": 1, "low": 1, "fast": 1}
    assert [(i["name"], i["status"], i["average_per_day"], i["days_left"]) for i in out["items"]] == [
        (AMUL, "out", 0.0, 0.0), (MAGGI, "fast", 7.0, 2.9), (NANDINI, "low", 0.0, None)]
    assert out["items"][0]["supplier"] == "Sharma Dairy"
    with get_conn() as conn:
        conn.execute("UPDATE products SET stock = 21 WHERE name = ?", (MAGGI,))  # exactly 3 days
    assert stock_outlook()["counts"]["fast"] == 0


def test_the_demo_shop_has_something_to_order():
    items = {i["name"]: i["status"] for i in stock_outlook()["items"]}
    assert items[AMUL] == "out" and items[MAGGI] == "low"


# ---------- lost sales ----------

def test_one_row_per_product_and_order(no_sales, pid):
    amul, mother = pid(AMUL), pid(MOTHER)
    assert note_missed_demand("order-one", amul, customer_id=1) == {"ok": True, "new": True}
    assert note_missed_demand("order-one", amul, mother, 1) == {"ok": True, "new": False}  # again, now with what they took
    assert note_missed_demand("order-two", amul)["new"]
    assert q("SELECT product_id, substitute_id, customer_id FROM missed_demand ORDER BY id") == [
        {"product_id": amul, "substitute_id": mother, "customer_id": 1}, {"product_id": amul, "substitute_id": None, "customer_id": None}]
    price = q("SELECT price FROM products WHERE id = ?", amul)[0]["price"]
    m = missed_demand()
    assert (m["requests"], m["value"]) == (2, report.rupees(2 * price))
    assert [(p["name"], p["times"]) for p in m["products"]] == [(AMUL, 2)] and [(p["name"], p["times"]) for p in m["substitutes"]] == [(MOTHER, 1)]
    for bad in (("short", amul), ("order-three", 999), ("order-three", amul, 999)):
        assert not note_missed_demand(*bad)["ok"]
    assert missed_demand()["requests"] == 2


def test_only_the_last_days_count(no_sales, pid):
    with get_conn() as conn:
        for ago in (0, 6, 7):
            when = (NOON - timedelta(days=ago)).isoformat(" ")
            conn.execute("INSERT INTO missed_demand (product_id, created_at) VALUES (?, ?)", (pid(AMUL), when))
            conn.execute("INSERT INTO requested_items (name, created_at) VALUES ('colgate', ?)", (when,))
    assert missed_demand()["requests"] == top_requests()["requests"] == 2
    assert missed_demand(8)["requests"] == top_requests(8)["requests"] == 3 and missed_demand(1)["requests"] == 1


def test_top_requests():
    before = top_requests()
    assert [(i["name"], i["times"]) for i in before["items"][:3]] == [("colgate", 7), ("shampoo", 4), ("namak", 3)] and before["requests"] == 20
    note_request("Colgate")
    after = top_requests()["items"][0]
    assert after == {"name": "colgate", "times": 8}  # no price, no profit: nobody knows them


def test_an_old_database_gets_the_new_columns(db):
    with get_conn() as conn:
        conn.execute("DROP INDEX one_miss_per_order")
        conn.execute("ALTER TABLE missed_demand DROP COLUMN order_ref")
        conn.execute("ALTER TABLE suppliers DROP COLUMN spoken_hi")
    init_schema()
    assert note_missed_demand("order-one", 1)["new"] and not note_missed_demand("order-one", 1)["new"]
    assert list_reorder_drafts()["drafts"] == []


# ---------- customers and reorders ----------

def test_due_today(pid):
    d = due_today()
    vikram = next(c for c in d["customers"] if c["name"] == "Vikram Singh")
    assert d["weekday"] == NOON.strftime("%A") and vikram["usual"]["qty"] >= 1 and vikram["usual_items"] and vikram["spoken_hi"]
    assert "phone" not in json.dumps(d)
    with get_conn() as conn:
        conn.execute("UPDATE customers SET added_by = 'somebody' WHERE name = 'Vikram Singh'")
    names = lambda who: [c["name"] for c in due_today(who)["customers"]]  # noqa: E731
    assert "Vikram Singh" in names("") and "Vikram Singh" in names("somebody") and "Vikram Singh" not in names("another")


def test_nobody_is_due_on_another_day(monkeypatch):
    monkeypatch.setattr(report, "now", lambda: NOON + timedelta(days=1))
    assert "Vikram Singh" not in [c["name"] for c in due_today()["customers"]]


def test_mark_draft_sent(pid):
    first, second = (draft_reorder_message([pid(n)])["drafts"][0]["draft_id"] for n in (MAGGI, AMUL))
    assert mark_draft_sent(second) == mark_draft_sent(second) == {"ok": True, "draft_id": second, "status": "sent"}
    out = list_reorder_drafts()
    assert out["to_send"] == 1 and [(d["draft_id"], d["status"]) for d in out["drafts"]] == [(first, "draft"), (second, "sent")]  # what is left to do comes first
    assert out["drafts"][0]["wa_link"].startswith("https://wa.me/?text=") and "phone" not in out["drafts"][0] and out["drafts"][0]["spoken_hi"] == "गुप्ता"
    assert not mark_draft_sent(999)["ok"]


# ---------- after an order ----------

def test_a_confirmed_bill_shows_at_once(pid, monkeypatch):
    monkeypatch.setattr(report, "now", datetime.now)
    before = sales_summary()
    bill = create_draft_bill(1, [{"product_id": pid(MAGGI), "qty": 2}])
    assert sales_summary()["total"] == before["total"]
    record_purchase(1, confirm_bill(bill["bill_id"])["items"], bill["bill_id"])
    after = sales_summary()
    assert after["total"] - before["total"] == bill["total"] and (after["bills"], after["items_sold"]) == (before["bills"] + 1, before["items_sold"] + 2)


def test_the_tools_are_offered(db):
    from agent.host import HIDDEN_TOOLS
    from agent.mcp_client import call_once

    assert {"billing__sales_summary", "inventory__stock_outlook", "supplier__mark_draft_sent"} <= HIDDEN_TOOLS  # the old app's token budget is tight

    async def story():
        return [await call_once(server, tool, {}) for server, tool in (
            ("billing_server.py", "sales_summary"), ("inventory_server.py", "stock_outlook"), ("inventory_server.py", "missed_demand"),
            ("inventory_server.py", "top_requests"), ("customer_server.py", "due_today"))]

    assert all(r and "error" not in r for r in asyncio.run(story()))
