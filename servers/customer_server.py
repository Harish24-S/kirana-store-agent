"""Customer memory MCP server: find/create customers, purchase history, usual items, weekly patterns,
"woh wala jo pichli baar liya tha" lookups, and recording purchases.

Run (stdio):   uv run python servers/customer_server.py
Inspect:       uv run mcp dev servers/customer_server.py
"""
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing_extensions import TypedDict

from mcp.server.fastmcp import FastMCP
from rapidfuzz import fuzz
from rapidfuzz.utils import default_process

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common.db import get_conn, init_schema, run_effect, walk_in_customer_id  # noqa: E402
from common.text import closeness, norm  # noqa: E402

mcp = FastMCP("customer_memory")

NAME_MIN = 70  # fuzzy name match threshold
PATTERN_MIN = 3  # same item on the same weekday this many times => pattern
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Words customers use that aren't category names or product aliases.
CATEGORY_SYNONYMS = {
    "cookie": "biscuit", "cookies": "biscuit", "biscuits": "biscuit", "biskit": "biscuit",
    "maggi": "noodles", "noodle": "noodles",
    "namkeen": "snacks", "chips": "snacks",
    "chai": "tea", "patti": "tea",
    "doodh": "milk", "dudh": "milk",
    "anda": "eggs", "ande": "eggs", "egg": "eggs",
    "chawal": "rice", "aata": "atta", "daal": "dal", "tel": "oil",
    "cheeni": "sugar", "chini": "sugar", "sabun": "soap", "roti": "bread",
    "बिस्किट": "biscuit", "बिस्कुट": "biscuit", "दूध": "milk", "चाय": "tea", "पत्ती": "tea", "अंडा": "eggs", "अंडे": "eggs",
    "आटा": "atta", "चावल": "rice", "दाल": "dal", "तेल": "oil", "चीनी": "sugar", "शक्कर": "sugar", "साबुन": "soap",
    "ब्रेड": "bread", "नमकीन": "snacks", "चिप्स": "snacks", "नूडल्स": "noodles", "मैगी": "noodles",
}


class PurchaseItem(TypedDict):
    product_id: int
    qty: int
    price: float


def _digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def _card(c: dict) -> dict:
    return {"found": True, "customer_id": c["id"], "name": c["name"], "phone": c["phone"], "notes": c["notes"]}


@mcp.tool()
def find_customer(query: str) -> dict:
    """Find a customer by phone number (any format, last digits are enough) or by name (typos ok,
    first name is enough, e.g. "rohan", "priya ji").
    Returns {found: true, customer_id, name, phone, notes} or {found: false}.
    """
    with get_conn() as conn:
        customers = conn.execute("SELECT * FROM customers").fetchall()

    digits = _digits(query)
    if len(digits) >= 4:  # treat as a phone number; match on trailing digits
        tail = digits[-10:]
        for c in customers:
            if _digits(c["phone"]).endswith(tail):
                return _card(c)
        return {"found": False}

    q = default_process(query)
    if not q:
        return {"found": False}
    best, best_score = None, 0.0
    for c in customers:
        name = default_process(c["name"])
        # Whole name, or best single word (so "rohan" matches "Rohan Sharma" fully).
        score = max(fuzz.WRatio(q, name), *(fuzz.ratio(q, w) for w in name.split()))
        if score > best_score:
            best, best_score = c, score
    return _card(best) if best and best_score >= NAME_MIN else {"found": False}


@mcp.tool()
def get_customer(customer_id: int) -> dict:
    """One customer by id. 0 = the shared walk-in customer.
    Returns {found: true, customer_id, name, phone, notes, spoken_hi} or {found: false}.
    """
    with get_conn() as conn:
        c = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id or walk_in_customer_id(),)).fetchone()
    return {**_card(c), "spoken_hi": c["spoken_hi"]} if c else {"found": False}


@mcp.tool()
def list_customers() -> dict:
    """Every known customer for the page's customer list, without phone numbers or notes. The shared walk-in is left out.
    Returns {"customers": [{customer_id, name, visits, last_visit, usual_items}]}: last_visit is a date or null, and
    usual_items are the names of the products bought on the most visits (at most 3).
    """
    with get_conn() as conn:
        customers = conn.execute("SELECT id, name FROM customers WHERE name != 'Walk-in' ORDER BY id").fetchall()
    out = []
    for c in customers:
        h = get_purchase_history(c["id"], 1000)
        out.append({"customer_id": c["id"], "name": c["name"], "visits": len(h["visits"]),
                    "last_visit": h["visits"][0]["date"] if h["visits"] else None, "usual_items": [u["name"] for u in h["usual_items"]]})
    return {"customers": out}


@mcp.tool()
def create_customer(name: str, phone: str = "") -> dict:
    """Add a new (walk-in) customer. If the phone already belongs to a customer, returns that customer
    instead of creating a duplicate. Returns {created: bool, customer_id, name, phone, notes}.
    """
    name = name.strip()
    if not name:
        return {"created": False, "error": "name is required"}
    phone = phone.strip()
    if len(_digits(phone)) >= 4:
        existing = find_customer(phone)
        if existing["found"]:
            return {"created": False, **existing}
    with get_conn() as conn:
        cid = conn.execute(
            "INSERT INTO customers (name, phone, notes) VALUES (?, ?, '')", (name, phone or None)
        ).lastrowid
    return {"created": True, "customer_id": cid, "name": name, "phone": phone or None, "notes": ""}


def _purchases(customer_id: int) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT pu.product_id, p.name, p.category, pu.qty, pu.price, pu.purchased_at"
            " FROM purchases pu JOIN products p ON p.id = pu.product_id"
            " WHERE pu.customer_id = ? ORDER BY pu.purchased_at DESC, pu.id DESC",
            (customer_id,),
        ).fetchall()


def _customer_exists(customer_id: int) -> bool:
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone() is not None


def _weekly(rows: list[dict]) -> dict | None:
    """The item seen most often on one weekday (at least PATTERN_MIN visits), with the quantity they usually take."""
    counts: Counter = Counter()
    for r in rows:
        day = datetime.fromisoformat(r["purchased_at"]).weekday()
        counts[(r["product_id"], r["name"], day)] += 1
    if not counts:
        return None
    (pid, name, day), n = counts.most_common(1)[0]
    if n < PATTERN_MIN:
        return None
    qty = Counter(r["qty"] for r in rows if r["product_id"] == pid).most_common(1)[0][0]  # rows are newest first: that wins a tie
    return {"product_id": pid, "name": name, "qty": qty, "weekday": WEEKDAYS[day], "times": n}


@mcp.tool()
def get_purchase_history(customer_id: int, limit: int = 10) -> dict:
    """A customer's recent visits (newest first, up to `limit` visits), each {date, items: [{product_id, name, qty, price}]},
    plus usual_items (top 3 products by number of visits they were bought on) and a weekly pattern hint
    such as "buys Maggi 2-Minute Noodles 70g most Sundays" (null if none). weekly is the same as data:
    {product_id, name, qty (what they usually take), weekday, times}, or null.
    """
    if not _customer_exists(customer_id):
        return {"error": f"customer_id {customer_id} not found"}
    rows = _purchases(customer_id)

    visits: dict[str, list[dict]] = defaultdict(list)  # insertion order = newest date first
    for r in rows:
        visits[r["purchased_at"][:10]].append(
            {"product_id": r["product_id"], "name": r["name"], "qty": r["qty"], "price": r["price"]}
        )
    recent = [{"date": d, "items": items} for d, items in list(visits.items())[: max(1, limit)]]

    freq = Counter()
    names = {}
    for d in visits:
        for it in visits[d]:
            freq[it["product_id"]] += 1
            names[it["product_id"]] = it["name"]
    usual = [{"product_id": pid, "name": names[pid], "times": n} for pid, n in freq.most_common(3)]

    weekly = _weekly(rows)
    pattern = f"buys {weekly['name']} most {weekly['weekday']}s ({weekly['times']} times)" if weekly else None
    return {"customer_id": customer_id, "visits": recent, "usual_items": usual, "pattern": pattern, "weekly": weekly}


def _category_vocab() -> dict[str, str]:
    """word -> category: category names, unambiguous product alias words, and synonyms."""
    with get_conn() as conn:
        products = conn.execute("SELECT category, aliases, aliases_hi FROM products").fetchall()
    cats = {norm(p["category"]) for p in products if p["category"]}
    seen: dict[str, set] = defaultdict(set)
    for p in products:
        for w in norm(f"{p['aliases'] or ''},{p['aliases_hi'] or ''}").split():
            seen[w].add(p["category"])
    vocab = {w: next(iter(c)) for w, c in seen.items() if len(c) == 1}
    vocab.update({norm(k): v for k, v in CATEGORY_SYNONYMS.items() if v in cats})
    vocab.update({c: c for c in cats})
    return vocab


def _match_category(text: str) -> str | None:
    q = norm(text)
    vocab = _category_vocab()
    best, best_score = None, 0.0
    for w in [q, *q.split()]:  # whole phrase first, then each word ("woh wala biscuit jo ...")
        for v, cat in vocab.items():
            s = closeness(w, v)
            if s > best_score:
                best, best_score = cat, s
    return best


@mcp.tool()
def get_last_purchased(customer_id: int, category: str) -> dict:
    """Resolve "woh wala biscuit jo pichli baar liya tha" / "same chai as last time": the product this customer
    most recently bought in a category. `category` can be the customer's word or whole phrase; it is
    fuzzy-matched, in Roman or Devanagari script ("biskut", "बिस्किट" -> biscuit; "chai" -> tea; "doodh" -> milk).
    Returns {found: true, category, product_id, name, qty, date} or {found: false, reason}.
    """
    if not _customer_exists(customer_id):
        return {"found": False, "reason": f"customer_id {customer_id} not found"}
    cat = _match_category(category)
    if not cat:
        return {"found": False, "reason": f"could not understand category '{category}'"}
    for r in _purchases(customer_id):
        if r["category"] == cat:
            return {"found": True, "category": cat, "product_id": r["product_id"], "name": r["name"],
                    "qty": r["qty"], "date": r["purchased_at"][:10]}
    return {"found": False, "category": cat, "reason": f"customer has not bought any {cat} before"}


@mcp.tool()
def record_purchase(customer_id: int, items: list[PurchaseItem], bill_id: int | None = None) -> dict:
    """Save a confirmed bill's items to the customer's history. items = [{product_id, qty, price}]
    (use the prices from the confirmed bill). Pass the bill_id: the purchase is then saved once per bill, and a
    repeat call returns the first result with "repeated": true.
    Returns {ok, recorded: n} or {ok: false, error}.
    """
    if not _customer_exists(customer_id):
        return {"ok": False, "error": f"customer_id {customer_id} not found"}
    rows = []
    for it in items:
        pid, qty, price = int(it["product_id"]), int(it["qty"]), float(it["price"])
        if qty <= 0 or price < 0:
            return {"ok": False, "error": f"invalid qty/price for product_id {pid}"}
        rows.append((customer_id, bill_id, pid, qty, price))
    if not rows:
        return {"ok": False, "error": "no items"}

    def work(conn) -> dict:
        conn.executemany(
            "INSERT INTO purchases (customer_id, bill_id, product_id, qty, price) VALUES (?,?,?,?,?)", rows
        )
        return {"ok": True, "recorded": len(rows)}

    try:
        return run_effect(bill_id, "record_purchase", work)
    except sqlite3.IntegrityError as e:  # unknown product_id (foreign key)
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":
    init_schema()  # a DB made by an older version gets its missing tables and columns
    mcp.run(transport="stdio")
