"""Inventory MCP server: product search (Hinglish/typos), stock checks, substitutes, stock deduction, low stock.

Run (stdio):   uv run python servers/inventory_server.py
Inspect:       uv run mcp dev servers/inventory_server.py
"""
import re
import sqlite3
import sys
from pathlib import Path
from typing_extensions import TypedDict

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rapidfuzz import fuzz  # noqa: E402

from common import report  # noqa: E402
from common.db import get_conn, init_schema, run_effect  # noqa: E402
from common.text import closeness, norm, one_slip, sound, sound_hi, sounds_like  # noqa: E402

mcp = FastMCP("inventory")

NEAR_SCORE = 80  # from here on a word that matches nothing may be a product's name, misheard
NOT_A_NAME = {"good", "गुड"}  # alone it is jaggery (गुड़), not Good Day
LATIN = re.compile("[a-z]")
MIN_SCORE = 65  # two of three words known is enough, one of two is not


class LineItem(TypedDict):
    product_id: int
    qty: int


def _fields(p: dict) -> list[str]:
    """Everything a customer may call this product, normalised."""
    words = [p["name"], p["brand"], p["category"], *(p["aliases"] or "").split(","), *(p["aliases_hi"] or "").split(",")]
    return [f for f in map(norm, words) if f]


def _score(q: str, fields: list[str]) -> float:
    """Best of: the whole query against a whole field, or the average over the query's words of the best match
    with any product word. Averaging rewards covering every word, so "amul doodh" prefers Amul milk, and
    "amul butter" (one known word of two) stays below MIN_SCORE."""
    if q in fields:
        return 100.0
    vocab = {w for f in fields for w in f.split()} | set(fields)
    words = q.split()
    return max(max(closeness(q, f) for f in fields),
               sum(max(closeness(w, v) for v in vocab) for w in words) / len(words))


def _extra(q: str, fields: list[str]) -> list[str]:
    """The words of a query that this product does not have: "ghee" in "mother dairy ghee"."""
    if any(closeness(q, f) for f in fields if len(f.split()) >= len(q.split())):  # "gud day" is all of "good day"
        return []
    vocab = {w for f in fields for w in f.split()} | set(fields)
    sounds = {sound(w) for w in vocab}
    return [w for w in q.split() if not any(closeness(w, v) for v in vocab) and not (len(sound(w)) >= 4 and sound(w) in sounds)]


def _sound_score(q: str, fields: list[str]) -> float:
    """The same average over the words, but for words that only sound alike ("mahagee" = maggi). Used when nothing is spelled
    alike. Keys under 4 letters are too short to tell words apart (mug, dal)."""
    vocab = {w for f in fields for w in f.split()}
    sounds = {sound(w) for w in vocab}
    words = q.split()
    return sum(90.0 if len(sound(w)) >= 4 and sound(w) in sounds else max(closeness(w, v) for v in vocab) for w in words) / len(words)


def _near(q: str, products: list[dict]) -> list[dict]:
    """The products whose Hindi name is closest to words that nothing matched ("नैगी" -> Maggi), or []. Only to ask about.
    One similar sound in a short name costs 25 points, as much as नमक is from नमकीन, so that is looked at by itself."""
    if len(q.replace(" ", "")) < 3 or LATIN.search(q):  # "monaco बिस्किट": half of it would not be compared
        return []
    heard = sound_hi(q)

    def score(p: dict) -> float:
        names = [n for n in map(norm, [p["spoken_hi"], *(p["aliases_hi"] or "").split(",")]) if n]
        sounds = [sound_hi(n) for n in names] if heard else []
        return max([fuzz.ratio(q, n) for n in names] + [max(fuzz.ratio(heard, s), 90 * one_slip(heard, s)) for s in sounds], default=0)

    scored = [(score(p), p) for p in products]
    best = max((s for s, _ in scored), default=0)
    return [_card(p, s) for s, p in scored if s == best] if best >= NEAR_SCORE else []


def _card(p: dict, score: float | None = None) -> dict:
    out = {
        "product_id": p["id"],
        "name": p["name"],
        "price": p["price"],
        "unit": p["unit"],
        "stock": p["stock"],
        "in_stock": p["stock"] > 0,
        "category": p["category"],
    }
    if score is not None:
        out["score"] = round(score, 1)
    return out


@mcp.tool()
def search_products(query: str, limit: int = 3) -> dict:
    """Find products matching a customer's words, in Roman or Devanagari script. Handles Hinglish and typos
    (e.g. "doodh" or "दूध" -> milk, "maggie" -> Maggi, "cheeni" -> sugar, "sabun" -> soap).
    Call this once per item the customer asks for, with just the item words (no quantity).
    Returns {"query", "matches": [{product_id, name, price, unit, stock, in_stock, category, score}]},
    best match first. score is 0-100: 100 = exact alias/name match, 80+ = confident,
    below 80 = weak guess (ask the customer to confirm). Empty matches = not sold here, or misheard: then
    "near" lists the products whose Hindi name is closest to the words (in the same shape). Ask about those
    ("Maggi chahiye?"), never add them without a yes. Empty or missing "near" = not sold here.
    "unknown" = words of the query that the best match does not have ("ghee" in "mother dairy ghee"): probably another product.
    """
    q = norm(query)
    if not q or q in NOT_A_NAME:
        return {"query": query, "matches": []}
    with get_conn() as conn:
        products = conn.execute("SELECT * FROM products").fetchall()

    scored = [(s, p) for p in products if (s := _score(q, _fields(p))) >= MIN_SCORE]

    if not scored:
        scored = [(s, p) for p in products if (s := _sound_score(q, _fields(p))) >= MIN_SCORE]
    whole = False
    if not scored and not LATIN.search(q) and (heard := sound_hi(q)):  # Hindi script with an unusual spelling: compare how it sounds
        whole = True  # the whole name sounds alike, so no word of it is unknown
        scored = [(90.0, p) for p in products if any(sounds_like(heard, sound_hi(a)) for a in (p["aliases_hi"] or "").split(","))]

    # Best score first; among ties, prefer items that are in stock.
    scored.sort(key=lambda sp: (sp[0], sp[1]["stock"] > 0, sp[1]["stock"]), reverse=True)
    out = {"query": query, "matches": [_card(p, s) for s, p in scored[: max(1, limit)]]}
    if scored and not whole and not LATIN.search(q):  # "रेड रेबल चाय" is our Red Label with one sound heard wrong, not another brand
        heard, names = sound_hi(q), (scored[0][1]["aliases_hi"] or "").split(",") + [scored[0][1]["spoken_hi"] or ""]
        whole = any(heard == sound_hi(a) or one_slip(heard, sound_hi(a)) for a in names if a.strip())
    if scored and not whole and (extra := _extra(q, _fields(scored[0][1]))):
        out["unknown"] = extra
    return out if scored else out | {"near": _near(q, products)[: max(1, limit)]}


@mcp.tool()
def check_stock(product_ids: list[int]) -> dict:
    """Current stock for the given product_ids.
    Returns {"items": [{product_id, name, stock, in_stock}], "not_found": [ids]}.
    """
    ids = list(dict.fromkeys(product_ids))
    if not ids:
        return {"items": [], "not_found": []}
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT id, name, stock FROM products WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
    by_id = {r["id"]: r for r in rows}
    return {
        "items": [
            {"product_id": i, "name": by_id[i]["name"], "stock": by_id[i]["stock"], "in_stock": by_id[i]["stock"] > 0}
            for i in ids if i in by_id
        ],
        "not_found": [i for i in ids if i not in by_id],
    }


@mcp.tool()
def suggest_alternatives(product_id: int, limit: int = 2) -> dict:
    """Substitutes for a product (usually one that is out of stock): same category, in stock,
    closest price first. price_diff = alternative price - original price (negative = cheaper).
    Returns {"for": {product_id, name, price, stock}, "alternatives": [{..., price_diff}]}.
    """
    with get_conn() as conn:
        orig = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not orig:
            return {"error": f"product_id {product_id} not found"}
        rows = conn.execute(
            "SELECT * FROM products WHERE category = ? AND id != ? AND stock > 0"
            " ORDER BY ABS(price - ?), price, stock DESC LIMIT ?",
            (orig["category"], product_id, orig["price"], max(1, limit)),
        ).fetchall()
    return {
        "for": {"product_id": orig["id"], "name": orig["name"], "price": orig["price"], "stock": orig["stock"]},
        "alternatives": [{**_card(r), "price_diff": round(r["price"] - orig["price"], 2)} for r in rows],
    }


@mcp.tool()
def get_top_seller(category: str) -> dict:
    """Best-selling in-stock product of a category over all customers: the safe pick when a customer says
    "the one from last time" and there is no record. Returns {"found": true, product_id, name, price, stock, ...}
    or {"found": false}.
    """
    with get_conn() as conn:
        p = conn.execute(
            "SELECT pr.* FROM products pr LEFT JOIN purchases pu ON pu.product_id = pr.id"
            " WHERE pr.category = ? AND pr.stock > 0 GROUP BY pr.id ORDER BY COALESCE(SUM(pu.qty), 0) DESC, pr.id LIMIT 1",
            (category,),
        ).fetchone()
    return {"found": True, **_card(p)} if p else {"found": False}


@mcp.tool()
def list_products() -> dict:
    """Names of every product, for speaking and display. No prices or stock: read those fresh when needed.
    call_name is what people call it, for a short list. Returns {"products": [{product_id, name, category, spoken_hi, call_name}]}.
    """
    with get_conn() as conn:
        return {"products": conn.execute("SELECT id AS product_id, name, category, spoken_hi, call_name FROM products ORDER BY id").fetchall()}


@mcp.tool()
def list_catalog() -> dict:
    """Every product with its price and stock right now, for the page's product list.
    Returns {"products": [{product_id, name, category, price, stock}]}.
    """
    with get_conn() as conn:
        return {"products": conn.execute("SELECT id AS product_id, name, category, price, stock FROM products ORDER BY id").fetchall()}


@mcp.tool()
def note_request(name: str, customer_id: int | None = None) -> dict:
    """Write down a grocery that a customer asked for and the shop does not keep, so the owner can decide to stock it.
    name = one spelling per item ("colgate"). Every call adds a row, so call it once per item and visit.
    Not for medicine, tobacco or alcohol. Returns {"ok": true, "name"} or {"ok": false, "error"}.
    """
    name = norm(name)
    if not name or len(name) > 60:
        return {"ok": False, "error": "name must have 1 to 60 characters"}
    with get_conn() as conn:
        if customer_id is not None and not conn.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone():
            return {"ok": False, "error": f"customer_id {customer_id} not found"}
        conn.execute("INSERT INTO requested_items (name, customer_id) VALUES (?, ?)", (name, customer_id))
    return {"ok": True, "name": name}


@mcp.tool()
def note_missed_demand(order_ref: str, product_id: int, substitute_id: int | None = None, customer_id: int | None = None) -> dict:
    """Write down that a customer asked for a product that is out of stock. There is one row per product and order: call it again with
    the same order_ref once it is clear which substitute they took. order_ref = any text that is unique for the order.
    Returns {"ok": true, "new": true the first time} or {"ok": false, "error"}.
    """
    if not 8 <= len(order_ref) <= 64:
        return {"ok": False, "error": "order_ref must have 8 to 64 characters"}
    try:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            new = conn.execute("INSERT INTO missed_demand (order_ref, product_id, substitute_id, customer_id) VALUES (?, ?, ?, ?)"
                               " ON CONFLICT (order_ref, product_id) DO NOTHING", (order_ref, product_id, substitute_id, customer_id)).rowcount == 1
            if not new:
                conn.execute("UPDATE missed_demand SET substitute_id = ? WHERE order_ref = ? AND product_id = ?", (substitute_id, order_ref, product_id))
    except sqlite3.IntegrityError:  # foreign key
        return {"ok": False, "error": "unknown product_id, substitute_id or customer_id"}
    return {"ok": True, "new": new}


@mcp.tool()
def stock_outlook() -> dict:
    """What the owner should order, the most urgent first. status: out (stock 0), low (at or below the reorder level) or fast (under
    3 days left at the average daily sale of the last 14 full days).
    Returns {"counts": {out, low, fast}, "items": [{product_id, name, category, status, stock, reorder_level, average_per_day,
    days_left (null = it has not sold in those days), supplier}]}.
    """
    with get_conn() as conn:
        return report.stock_outlook(conn)


@mcp.tool()
def missed_demand(days: int = 7) -> dict:
    """Sales lost because a product was out of stock, in the last `days` days with today. value = one unit per request at the
    product's price. Returns {days, requests, value, products: [{product_id, name, category, times, value}],
    substitutes: what customers took instead [{product_id, name, category, times}]}, the most often first.
    """
    with get_conn() as conn:
        return report.missed_demand(conn, days)


@mcp.tool()
def top_requests(days: int = 7) -> dict:
    """Groceries customers asked for that the shop does not keep (saved by note_request), in the last `days` days with today.
    Returns {days, requests, items: [{name, times}]}, the most often first. There is no price: nobody knows one.
    """
    with get_conn() as conn:
        return report.top_requests(conn, days)


@mcp.tool()
def deduct_stock(items: list[LineItem], bill_id: int | None = None) -> dict:
    """Reduce stock after a bill is confirmed. items = [{"product_id": int, "qty": int}].
    Pass the bill_id: stock is then deducted once per bill, and a repeat call returns the first result
    with "repeated": true.
    All-or-nothing: if any item is unknown or short on stock, nothing is deducted and
    {"ok": false, "error", "problems": [...]} is returned.
    On success returns {"ok": true, "updated": [{product_id, name, stock}],
    "low_stock_after": [{product_id, name, stock, reorder_level, supplier_id, reorder_qty}]}.
    """
    # Merge duplicate lines for the same product.
    want: dict[int, int] = {}
    for it in items:
        pid, qty = int(it["product_id"]), int(it["qty"])
        if qty <= 0:
            return {"ok": False, "error": "qty must be positive", "problems": [{"product_id": pid, "qty": qty}]}
        want[pid] = want.get(pid, 0) + qty
    if not want:
        return {"ok": False, "error": "no items", "problems": []}

    def work(conn) -> dict:
        rows = conn.execute(f"SELECT * FROM products WHERE id IN ({','.join('?' * len(want))})", list(want)).fetchall()
        by_id = {r["id"]: r for r in rows}
        problems = []
        for pid, qty in want.items():
            p = by_id.get(pid)
            if not p:
                problems.append({"product_id": pid, "error": "not found"})
            elif p["stock"] < qty:
                problems.append({"product_id": pid, "name": p["name"], "requested": qty, "available": p["stock"]})
        if problems:
            return {"ok": False, "error": "insufficient stock or unknown product; nothing deducted", "problems": problems}

        conn.executemany("UPDATE products SET stock = stock - ? WHERE id = ?", [(q, pid) for pid, q in want.items()])
        updated, low = [], []
        for pid, qty in want.items():
            p = by_id[pid]
            new_stock = p["stock"] - qty
            updated.append({"product_id": pid, "name": p["name"], "stock": new_stock})
            if new_stock <= p["reorder_level"]:
                low.append({"product_id": pid, "name": p["name"], "stock": new_stock, "reorder_level": p["reorder_level"],
                            "supplier_id": p["supplier_id"], "reorder_qty": p["reorder_qty"]})
        return {"ok": True, "updated": updated, "low_stock_after": low}

    return run_effect(bill_id, "deduct_stock", work)


@mcp.tool()
def get_low_stock() -> dict:
    """All products at or below their reorder level (stock <= reorder_level), lowest stock first,
    with supplier_id and reorder_qty for drafting supplier reorders.
    Returns {"items": [{product_id, name, stock, reorder_level, reorder_qty, supplier_id, category}]}.
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id AS product_id, name, stock, reorder_level, reorder_qty, supplier_id, category"
            " FROM products WHERE stock <= reorder_level ORDER BY stock, name"
        ).fetchall()
    return {"items": rows}


if __name__ == "__main__":
    init_schema()  # a DB made by an older version gets its missing tables and columns
    mcp.run(transport="stdio")
