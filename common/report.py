"""Every number about the shop: sales, stock, reorders, regulars and lost sales.

One function per question. The MCP tools return them for the voice, and the store page reads the same functions, so what she says
and what the screen shows cannot differ. Reads only. The rules are those of the first dashboard (legacy/dashboard.py):
only confirmed bills count, and a bill belongs to the moment it was created.
"""
import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

AVERAGE_DAYS = 14  # full days behind "average per day"; today is not over yet, so it is left out
SOON_DAYS = 3  # fewer days left than this = selling fast
PATTERN_MIN = 3  # the same item on the same weekday on this many visits = a weekly regular
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def now() -> datetime:
    """The shop's clock, as the MCP servers have it (agent/mcp_client.py), also when another process asks."""
    try:
        return datetime.now(ZoneInfo(os.getenv("TZ") or "Asia/Kolkata")).replace(tzinfo=None)
    except (KeyError, ValueError, OSError):  # a TZ that only the operating system understands
        return datetime.now()


def rupees(x: float) -> int:
    """The nearest rupee, halves up (not banker's rounding)."""
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _change(new: float, old: float) -> int | None:
    """Percent, or None if there is nothing to compare with."""
    return rupees((new - old) / old * 100) if old else None


def _since(days: int) -> str:
    """The first day of the last `days` days, today included."""
    return (now().date() - timedelta(days=max(1, days) - 1)).isoformat()


# ---------- sales ----------

def _day(conn: sqlite3.Connection, day: date, until: str = "24") -> dict:
    """One day's confirmed bills, up to a clock time ("14:30:00")."""
    b = conn.execute("SELECT COUNT(*) AS bills, COALESCE(SUM(total), 0) AS total FROM bills"
                     " WHERE status = 'confirmed' AND date(created_at) = ? AND time(created_at) <= ?", (day.isoformat(), until)).fetchone()
    items = conn.execute("SELECT COALESCE(SUM(qty), 0) AS n FROM purchases WHERE date(purchased_at) = ? AND time(purchased_at) <= ?",
                         (day.isoformat(), until)).fetchone()["n"]
    return {"total": rupees(b["total"]), "bills": b["bills"], "average_bill": rupees(b["total"] / b["bills"]) if b["bills"] else 0, "items_sold": items}


def _top(conn: sqlite3.Connection, first: str, last: str, limit: int) -> list[dict]:
    rows = conn.execute("SELECT pu.product_id, p.name, p.category, SUM(pu.qty) AS qty, SUM(pu.qty * pu.price) AS amount FROM purchases pu"
                        " JOIN products p ON p.id = pu.product_id WHERE date(pu.purchased_at) BETWEEN ? AND ?"
                        " GROUP BY pu.product_id ORDER BY qty DESC, amount DESC, p.name LIMIT ?", (first, last, limit)).fetchall()
    return [{**r, "amount": rupees(r["amount"])} for r in rows]


def sales_summary(conn: sqlite3.Connection, day: str = "today") -> dict:
    """Raises ValueError for a day that is not "today", "yesterday" or YYYY-MM-DD."""
    at = now()
    d = {"today": at.date(), "yesterday": at.date() - timedelta(days=1)}.get(day) or date.fromisoformat(day)
    until = at.strftime("%H:%M:%S") if d == at.date() else "24"  # a whole yesterday would always look like a drop
    this, before = _day(conn, d), _day(conn, d - timedelta(days=1), until)
    return {"date": d.isoformat(), **this, "top_products": _top(conn, d.isoformat(), d.isoformat(), 3),
            "day_before": {**before, "until": until[:5] if until != "24" else None}, "change_percent": {k: _change(this[k], before[k]) for k in this}}


def daily_sales(conn: sqlite3.Connection, days: int = 14) -> list[dict]:
    """[{date, total}], the oldest first, with a 0 for a day without sales."""
    sold = {r["day"]: r["total"] for r in conn.execute(
        "SELECT date(created_at) AS day, SUM(total) AS total FROM bills WHERE status = 'confirmed' AND date(created_at) >= ? GROUP BY day", (_since(days),))}
    today = now().date()
    return [{"date": d, "total": rupees(sold.get(d, 0))} for d in ((today - timedelta(days=ago)).isoformat() for ago in range(days - 1, -1, -1))]


def top_products(conn: sqlite3.Connection, days: int = 7, limit: int = 5) -> list[dict]:
    return _top(conn, _since(days), now().date().isoformat(), limit)


def sales_by_category(conn: sqlite3.Connection, days: int = 30) -> list[dict]:
    rows = conn.execute("SELECT p.category, SUM(pu.qty * pu.price) AS amount FROM purchases pu JOIN products p ON p.id = pu.product_id"
                        " WHERE date(pu.purchased_at) >= ? GROUP BY p.category ORDER BY amount DESC", (_since(days),)).fetchall()
    return [{"category": r["category"], "amount": rupees(r["amount"])} for r in rows]


def recent_bills(conn: sqlite3.Connection, seen_by: str = "", limit: int = 20) -> list[dict]:
    """The newest bills, also open ones (they are in no number). A name that this browser may not see is left out."""
    rows = conn.execute("SELECT b.id, b.status, b.items_json, b.total, b.created_at, c.name, c.added_by FROM bills b LEFT JOIN customers c"
                        " ON c.id = b.customer_id WHERE b.items_json != '[]' ORDER BY b.created_at DESC, b.id DESC LIMIT ?", (limit,)).fetchall()
    return [{"bill_id": r["id"], "status": r["status"], "customer": r["name"] if visible(r, seen_by) else None, "total": rupees(r["total"]),
             "created_at": r["created_at"], "lines": [{"product_id": l["product_id"], "name": l["name"], "qty": l["qty"], "amount": l["amount"]}
                                                      for l in json.loads(r["items_json"])]} for r in rows]


# ---------- stock ----------

def _products(conn: sqlite3.Connection) -> list[dict]:
    today = now().date()
    rows = conn.execute(
        "SELECT p.id AS product_id, p.name, p.category, p.unit, p.price, p.stock, p.reorder_level, s.name AS supplier,"
        " COALESCE((SELECT SUM(qty) FROM purchases pu WHERE pu.product_id = p.id AND date(pu.purchased_at) >= ? AND date(pu.purchased_at) < ?), 0) AS sold"
        " FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id ORDER BY p.category, p.name",
        ((today - timedelta(days=AVERAGE_DAYS)).isoformat(), today.isoformat())).fetchall()
    for r in rows:
        average = r.pop("sold") / AVERAGE_DAYS
        left = 0.0 if r["stock"] <= 0 else r["stock"] / average if average else None  # None = it does not sell, so nobody can say
        r["average_per_day"], r["days_left"] = round(average, 1), None if left is None else round(left, 1)
        r["status"] = ("out" if r["stock"] <= 0 else "low" if r["stock"] <= r["reorder_level"] else
                       "fast" if left is not None and left < SOON_DAYS else "ok")
    return rows


def stock_outlook(conn: sqlite3.Connection) -> dict:
    """What to order: out of stock, at or below the reorder level, or under 3 days left. The most urgent first."""
    soon = [p for p in _products(conn) if p["status"] != "ok"]
    soon.sort(key=lambda p: (p["days_left"] is None, p["days_left"] or 0, p["stock"], p["name"]))
    return {"counts": {s: sum(p["status"] == s for p in soon) for s in ("out", "low", "fast")},
            "items": [{k: p[k] for k in ("product_id", "name", "category", "status", "stock", "reorder_level", "average_per_day", "days_left", "supplier")}
                      for p in soon]}


def inventory(conn: sqlite3.Connection) -> dict:
    """Every product with its status. ok counts what is above its reorder level, also if it sells fast."""
    products = _products(conn)
    out, low = (sum(p["status"] == s for p in products) for s in ("out", "low"))
    return {"products": products, "out": out, "low": low, "ok": len(products) - out - low,
            "value": rupees(sum(p["price"] * p["stock"] for p in products))}


# ---------- reorder messages ----------

def wa_link(message: str) -> str:
    """Opens WhatsApp with the message; the owner picks the supplier there. So no phone number leaves the shop."""
    return f"https://wa.me/?text={quote(message, safe='')}"


def reorder_drafts(conn: sqlite3.Connection, limit: int = 50) -> dict:
    """Those still to send first, then the newest."""
    drafts = conn.execute("SELECT d.id AS draft_id, s.name AS supplier, s.spoken_hi, d.status, d.message, d.created_at FROM reorder_drafts d"
                          " LEFT JOIN suppliers s ON s.id = d.supplier_id ORDER BY d.status = 'sent', d.id DESC LIMIT ?", (max(1, limit),)).fetchall()
    suppliers = conn.execute("SELECT s.name AS supplier, s.spoken_hi, COUNT(d.id) AS to_send FROM suppliers s"
                             " LEFT JOIN reorder_drafts d ON d.supplier_id = s.id AND d.status = 'draft' GROUP BY s.id ORDER BY s.id").fetchall()
    return {"to_send": sum(s["to_send"] for s in suppliers), "drafts": [{**d, "wa_link": wa_link(d["message"])} for d in drafts], "suppliers": suppliers}


# ---------- lost sales ----------

def missed_demand(conn: sqlite3.Connection, days: int = 7) -> dict:
    """Products we sell that were out of stock when somebody asked. One unit per request, at today's price."""
    asked = conn.execute("SELECT m.product_id, p.name, p.category, COUNT(*) AS times, SUM(p.price) AS value FROM missed_demand m"
                         " JOIN products p ON p.id = m.product_id WHERE date(m.created_at) >= ? GROUP BY m.product_id ORDER BY times DESC, value DESC, p.name",
                         (_since(days),)).fetchall()
    subs = conn.execute("SELECT m.substitute_id AS product_id, p.name, p.category, COUNT(*) AS times FROM missed_demand m"
                        " JOIN products p ON p.id = m.substitute_id WHERE date(m.created_at) >= ? GROUP BY m.substitute_id ORDER BY times DESC, p.name",
                        (_since(days),)).fetchall()
    return {"days": days, "requests": sum(a["times"] for a in asked), "value": rupees(sum(a["value"] for a in asked)),
            "products": [{**a, "value": rupees(a["value"])} for a in asked], "substitutes": subs}


def top_requests(conn: sqlite3.Connection, days: int = 7) -> dict:
    """Groceries that customers asked for and the shop does not keep. Only how often: nobody knows a price."""
    rows = conn.execute("SELECT name, COUNT(*) AS times FROM requested_items WHERE date(created_at) >= ? GROUP BY name ORDER BY times DESC, name",
                        (_since(days),)).fetchall()
    return {"days": days, "requests": sum(r["times"] for r in rows), "items": rows}


# ---------- customers ----------

def visible(c: dict, seen_by: str) -> bool:
    """May this browser see the customer's name? seen_by "" = everybody sees every name."""
    return not seen_by or c["added_by"] is None or c["added_by"] == seen_by


def weekly(rows: list[dict]) -> dict | None:
    """The item bought most often on one weekday, if that is a habit, with the quantity they usually take. rows = one customer's
    purchases {product_id, name, qty, purchased_at}, the newest first."""
    seen: dict[tuple, int] = {}
    for r in rows:
        key = (r["product_id"], r["name"], datetime.fromisoformat(r["purchased_at"]).weekday())
        seen[key] = seen.get(key, 0) + 1
    if not seen or max(seen.values()) < PATTERN_MIN:
        return None
    (pid, name, day), times = max(seen.items(), key=lambda x: x[1])
    amounts = [r["qty"] for r in rows if r["product_id"] == pid]
    return {"product_id": pid, "name": name, "qty": max(amounts, key=amounts.count), "weekday": WEEKDAYS[day], "times": times}


def customers(conn: sqlite3.Connection, seen_by: str = "") -> list[dict]:
    """Everybody who has bought something. A visit is a bill. Without phone numbers."""
    out = []
    for c in conn.execute("SELECT id, name, spoken_hi, added_by FROM customers WHERE name != 'Walk-in' ORDER BY id").fetchall():
        rows = conn.execute("SELECT pu.product_id, p.name, p.category, pu.qty, pu.price, pu.purchased_at, pu.bill_id FROM purchases pu"
                            " JOIN products p ON p.id = pu.product_id WHERE pu.customer_id = ? ORDER BY pu.purchased_at DESC, pu.id DESC", (c["id"],)).fetchall()
        if not rows or not visible(c, seen_by):
            continue
        days: dict[int, set] = {}
        for r in rows:
            days.setdefault(r["product_id"], set()).add(r["purchased_at"][:10])
        known = {r["product_id"]: {k: r[k] for k in ("product_id", "name", "category")} for r in rows}
        usual = sorted(days, key=lambda pid: -len(days[pid]))[:3]
        out.append({"customer_id": c["id"], "name": c["name"], "spoken_hi": c["spoken_hi"], "visits": len({r["bill_id"] for r in rows}),
                    "spend": rupees(sum(r["qty"] * r["price"] for r in rows)), "last_visit": rows[0]["purchased_at"],
                    "usual_items": [known[pid] for pid in usual], "weekly": weekly(rows)})
    return out


def due_today(conn: sqlite3.Connection, seen_by: str = "") -> dict:
    """Regulars whose usual weekday is today. usual = the item and amount they come for."""
    weekday = WEEKDAYS[now().weekday()]
    return {"weekday": weekday, "customers": [
        {**{k: c[k] for k in ("customer_id", "name", "spoken_hi", "usual_items")}, "usual": {k: c["weekly"][k] for k in ("product_id", "name", "qty")}}
        for c in customers(conn, seen_by) if c["weekly"] and c["weekly"]["weekday"] == weekday]}


# ---------- the store page ----------

def everything(conn: sqlite3.Connection, seen_by: str = "") -> dict:
    """All of the store page in one go, as it was at one moment."""
    conn.execute("BEGIN")
    return {
        "at": now().isoformat(" ", "seconds"),
        "sales": sales_summary(conn), "daily": daily_sales(conn), "categories": sales_by_category(conn), "top_week": top_products(conn),
        "outlook": stock_outlook(conn), "inventory": inventory(conn), "reorders": reorder_drafts(conn),
        "missed": missed_demand(conn), "requests": top_requests(conn),
        "due": due_today(conn, seen_by), "customers": customers(conn, seen_by), "bills": recent_bills(conn, seen_by),
    }
