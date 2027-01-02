"""Billing MCP server: draft bills, edit drafts ("biscuit hata do", "ek aur doodh"), confirm, fetch.
Prices always come from the products table, never from the caller.

Run (stdio):   uv run python servers/billing_server.py
Inspect:       uv run mcp dev servers/billing_server.py
"""
import json
import sys
from pathlib import Path
from typing_extensions import TypedDict

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import report  # noqa: E402
from common.db import get_conn, init_schema  # noqa: E402
from common.report import rupees as _rupees  # noqa: E402

mcp = FastMCP("billing")


class BillItem(TypedDict):
    product_id: int
    qty: int


def _fmt(x: float) -> str:
    return f"{x:g}" if float(x).is_integer() else f"{x:.2f}"


def _price_items(conn, items: list[BillItem]) -> tuple[list[dict], list[dict], str | None]:
    """Merge duplicate product_ids, cap each qty at current stock, look up prices, compute line totals.
    Returns (lines, adjusted, error); adjusted = [{product_id, name, asked, given}] for every capped or dropped item."""
    qtys: dict[int, int] = {}
    for it in items or []:
        try:
            pid, qty = int(it["product_id"]), int(it["qty"])
        except (KeyError, TypeError, ValueError):
            return [], [], f"bad item {it!r}: need {{product_id, qty}}"
        if qty <= 0:
            return [], [], f"qty must be > 0 for product_id {pid}"
        qtys[pid] = qtys.get(pid, 0) + qty
    if not qtys:
        return [], [], "no items"
    marks = ",".join("?" * len(qtys))
    rows = {r["id"]: r for r in conn.execute(f"SELECT id, name, price, stock FROM products WHERE id IN ({marks})", list(qtys))}
    missing = [pid for pid in qtys if pid not in rows]
    if missing:
        return [], [], f"unknown product_id(s): {missing}"
    lines, adjusted = [], []
    for pid, asked in qtys.items():
        price, qty = rows[pid]["price"], min(asked, max(0, rows[pid]["stock"]))
        if qty < asked:
            adjusted.append({"product_id": pid, "name": rows[pid]["name"], "asked": asked, "given": qty})
        if qty == 0:
            continue
        lines.append({"product_id": pid, "name": rows[pid]["name"], "qty": qty,
                      "price": price, "amount": round(price * qty, 2)})
    return lines, adjusted, None if lines else "out of stock: " + ", ".join(a["name"] for a in adjusted)


def _view(bill: dict, conn) -> dict:
    lines = json.loads(bill["items_json"])
    cust = conn.execute("SELECT name FROM customers WHERE id = ?", (bill["customer_id"],)).fetchone()
    name = cust["name"] if cust else "Customer"
    total = _rupees(bill["total"])
    text = "\n".join(
        [f"🧾 Bill #{bill['id']} – {name}"]
        + [f"{l['qty']} x {l['name']} @{_fmt(l['price'])} = ₹{_fmt(l['amount'])}" for l in lines]
        + ["----------", f"Total: ₹{total}"]
    )
    return {
        "bill_id": bill["id"],
        "customer_id": bill["customer_id"],
        "status": bill["status"],
        "lines": [{"product_id": l["product_id"], "name": l["name"], "qty": l["qty"],
                   "unit_price": l["price"], "line_total": l["amount"]} for l in lines],
        "total": total,
        "bill_text": text,
    }


def _load(conn, bill_id: int) -> dict | None:
    return conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()


@mcp.tool()
def create_draft_bill(customer_id: int, items: list[BillItem]) -> dict:
    """Make a draft bill. items = [{product_id, qty}] (no prices: they come from the store's price list).
    Returns {bill_id, status: "draft", lines: [{product_id, name, qty, unit_price, line_total}], total, bill_text,
    adjusted: [{product_id, name, asked, given}]} or {error}. Each qty is capped at current stock and out-of-stock
    items are dropped; adjusted lists those (given 0 = dropped), so tell the customer. Show bill_text to the customer and ask them to confirm before calling confirm_bill.
    """
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone():
            return {"error": f"customer_id {customer_id} not found"}
        lines, adjusted, err = _price_items(conn, items)
        if err:
            return {"error": err, "adjusted": adjusted}
        total = _rupees(sum(l["amount"] for l in lines))
        bill_id = conn.execute(
            "INSERT INTO bills (customer_id, status, items_json, total) VALUES (?, 'draft', ?, ?)",
            (customer_id, json.dumps(lines), total),
        ).lastrowid
        return {**_view(_load(conn, bill_id), conn), "adjusted": adjusted}


@mcp.tool()
def update_draft_bill(bill_id: int, items: list[BillItem]) -> dict:
    """Replace ALL items of a draft bill with this full list (e.g. drop the biscuit, or bump milk qty by one:
    send the complete new list). Prices are re-read from the price list. Only drafts can be changed.
    Returns the same shape as create_draft_bill, or {error}.
    """
    with get_conn() as conn:
        bill = _load(conn, bill_id)
        if not bill:
            return {"error": f"bill_id {bill_id} not found"}
        if bill["status"] != "draft":
            return {"error": f"bill #{bill_id} is already {bill['status']}; cannot change it"}
        lines, adjusted, err = _price_items(conn, items)
        if err:
            return {"error": err, "adjusted": adjusted}
        total = _rupees(sum(l["amount"] for l in lines))
        conn.execute("UPDATE bills SET items_json = ?, total = ? WHERE id = ?", (json.dumps(lines), total, bill_id))
        return {**_view(_load(conn, bill_id), conn), "adjusted": adjusted}


@mcp.tool()
def cancel_draft_bill(bill_id: int) -> dict:
    """Cancel an open draft by emptying it. Safe to repeat. The row stays (with no items and total 0), so its
    bill_id is never given to another customer. Returns {bill_id, cancelled: true} or {error}.
    """
    with get_conn() as conn:
        bill = _load(conn, bill_id)
        if not bill:
            return {"error": f"bill_id {bill_id} not found"}
        cur = conn.execute("UPDATE bills SET items_json = '[]', total = 0 WHERE id = ? AND status = 'draft'", (bill_id,))
        if cur.rowcount == 0:
            return {"error": f"bill #{bill_id} is already {bill['status']}; cannot cancel it"}
    return {"bill_id": bill_id, "cancelled": True}


@mcp.tool()
def confirm_bill(bill_id: int) -> dict:
    """Confirm a draft bill after the customer says yes. Returns the final bill plus
    items = [{product_id, qty, price}] to pass straight to deduct_stock and record_purchase.
    Safe to repeat: an already confirmed bill returns the same result plus "already_confirmed": true.
    Returns {error} if the bill does not exist.
    """
    with get_conn() as conn:
        bill = _load(conn, bill_id)
        if not bill:
            return {"error": f"bill_id {bill_id} not found"}
        if not json.loads(bill["items_json"]):
            return {"error": f"bill #{bill_id} was cancelled"}
        # Conditional update so two confirms can't both succeed.
        cur = conn.execute("UPDATE bills SET status = 'confirmed' WHERE id = ? AND status = 'draft'", (bill_id,))
        view = _view(_load(conn, bill_id), conn)
    view["items"] = [{"product_id": l["product_id"], "qty": l["qty"], "price": l["unit_price"]} for l in view["lines"]]
    if cur.rowcount == 0:
        view["already_confirmed"] = True
    return view


@mcp.tool()
def get_bill(bill_id: int) -> dict:
    """Fetch any bill (draft or confirmed). Returns {bill_id, customer_id, status, lines, total, bill_text} or {error}."""
    with get_conn() as conn:
        bill = _load(conn, bill_id)
        return _view(bill, conn) if bill else {"error": f"bill_id {bill_id} not found"}


@mcp.tool()
def sales_summary(day: str = "today") -> dict:
    """How the shop is selling. day: "today", "yesterday" or YYYY-MM-DD. Only confirmed bills count.
    Returns {date, total, bills, average_bill, items_sold, top_products: the 3 sold most [{product_id, name, category, qty, amount}],
    day_before: the same four numbers one day earlier, for today only up to the same clock time (until),
    change_percent: {total, bills, average_bill, items_sold}, null where the day before had none} or {error}.
    """
    try:
        with get_conn() as conn:
            return report.sales_summary(conn, day)
    except ValueError:
        return {"error": f"day must be today, yesterday or YYYY-MM-DD, not {day!r}"}


if __name__ == "__main__":
    init_schema()  # a DB made by an older version gets its missing tables and columns
    mcp.run(transport="stdio")
