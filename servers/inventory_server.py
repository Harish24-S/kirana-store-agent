"""Inventory MCP server: product search (Hinglish/typos), stock checks, substitutes, stock deduction, low stock.

Run (stdio):   uv run python servers/inventory_server.py
Inspect:       uv run mcp dev servers/inventory_server.py
"""
import sys
from pathlib import Path
from typing_extensions import TypedDict

from mcp.server.fastmcp import FastMCP
from rapidfuzz import fuzz
from rapidfuzz.utils import default_process

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common.db import get_conn  # noqa: E402

mcp = FastMCP("inventory")

MIN_SCORE = 60  # overall match threshold
WORD_MIN = 75  # a single query word must be at least this close to a product word to count


class LineItem(TypedDict):
    product_id: int
    qty: int


def _norm(s: str | None) -> str:
    return default_process(s or "")


def _aliases(p: dict) -> list[str]:
    return [a for a in (_norm(x) for x in (p["aliases"] or "").split(",")) if a]


def _phrase_score(q: str, fields: list[str]) -> float:
    """WRatio of the whole query vs each field of similar length. Very short or very long fields
    are skipped: WRatio's partial matching would let "tea" match "iphone charger" or "pen"
    match "lay s magic masala 52g". Long names are covered by _word_score instead."""
    return max(
        (fuzz.WRatio(q, f, processor=None) for f in fields if 0.6 * len(q) <= len(f) <= 1.7 * len(q)),
        default=0.0,
    )


def _word_score(q_words: list[str], fields: list[str]) -> float:
    """Average over query words of the best typo-tolerant match against any product word.
    Rewards covering every word, so "amul doodh" prefers Amul milk over other milk."""
    vocab = {w for f in fields for w in f.split()} | set(fields)
    total = 0.0
    for w in q_words:
        best = max(fuzz.ratio(w, v, processor=None) for v in vocab)
        total += best if best >= WORD_MIN else 0.0
    return total / len(q_words)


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
    """Find products matching a customer's words. Handles Hinglish and typos
    (e.g. "doodh" -> milk, "maggie" -> Maggi, "cheeni" -> sugar, "sabun" -> soap).
    Call this once per item the customer asks for, with just the item words (no quantity).
    Returns {"query", "matches": [{product_id, name, price, unit, stock, in_stock, category, score}]},
    best match first. score is 0-100: 100 = exact alias/name match, 80+ = confident,
    below 80 = weak guess (ask the customer to confirm). Empty matches = not sold here.
    """
    q = _norm(query)
    if not q:
        return {"query": query, "matches": []}
    with get_conn() as conn:
        products = conn.execute("SELECT * FROM products").fetchall()

    q_words = q.split()
    scored = []
    for p in products:
        fields = [_norm(p["name"]), _norm(p["brand"]), _norm(p["category"]), *_aliases(p)]
        if q in fields:
            score = 100.0
        else:
            score = max(_phrase_score(q, fields), _word_score(q_words, fields))
        if score >= MIN_SCORE:
            scored.append((score, p))

    # Best score first; among ties, prefer items that are in stock.
    scored.sort(key=lambda sp: (sp[0], sp[1]["stock"] > 0, sp[1]["stock"]), reverse=True)
    return {"query": query, "matches": [_card(p, s) for s, p in scored[: max(1, limit)]]}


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
def deduct_stock(items: list[LineItem]) -> dict:
    """Reduce stock after a bill is confirmed. items = [{"product_id": int, "qty": int}].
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

    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")  # lock so check + update are atomic
        ids = list(want)
        rows = conn.execute(
            f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})", ids
        ).fetchall()
        by_id = {r["id"]: r for r in rows}
        problems = []
        for pid, qty in want.items():
            p = by_id.get(pid)
            if not p:
                problems.append({"product_id": pid, "error": "not found"})
            elif p["stock"] < qty:
                problems.append({"product_id": pid, "name": p["name"], "requested": qty, "available": p["stock"]})
        if problems:
            conn.rollback()
            return {"ok": False, "error": "insufficient stock or unknown product; nothing deducted", "problems": problems}

        conn.executemany("UPDATE products SET stock = stock - ? WHERE id = ?", [(q, pid) for pid, q in want.items()])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    updated, low = [], []
    for pid, qty in want.items():
        p = by_id[pid]
        new_stock = p["stock"] - qty
        updated.append({"product_id": pid, "name": p["name"], "stock": new_stock})
        if new_stock <= p["reorder_level"]:
            low.append({"product_id": pid, "name": p["name"], "stock": new_stock, "reorder_level": p["reorder_level"],
                        "supplier_id": p["supplier_id"], "reorder_qty": p["reorder_qty"]})
    return {"ok": True, "updated": updated, "low_stock_after": low}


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
    mcp.run(transport="stdio")
