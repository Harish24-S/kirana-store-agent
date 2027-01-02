"""Supplier MCP server: which supplier stocks what, and WhatsApp reorder drafts.
Drafts are only saved and returned with a wa.me link; nothing is ever sent.

Run (stdio):   uv run python servers/supplier_server.py
Inspect:       uv run mcp dev servers/supplier_server.py
"""
import os
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import report  # noqa: E402
from common.db import get_conn, init_schema, run_effect  # noqa: E402

mcp = FastMCP("supplier")

SHOP_SIGNATURE = os.getenv("SHOP_SIGNATURE", "Kirana Saathi, Shop #4")


def _greeting_name(supplier_name: str) -> str:
    return supplier_name.split()[0] if supplier_name.strip() else "Bhaiya"  # "Gupta Distributors" -> "Gupta"


def _group(conn, product_ids: list[int]) -> dict:
    """Load products with their supplier and bucket them by supplier."""
    ids = list(dict.fromkeys(int(i) for i in product_ids))
    if not ids:
        return {"groups": [], "not_found": [], "no_supplier": []}
    rows = conn.execute(
        "SELECT p.id, p.name, p.unit, p.stock, p.reorder_qty, p.supplier_id,"
        " s.name AS supplier, s.phone FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id"
        f" WHERE p.id IN ({','.join('?' * len(ids))})",
        ids,
    ).fetchall()
    by_id = {r["id"]: r for r in rows}
    groups: dict[int, dict] = {}
    no_supplier = []
    for pid in ids:
        r = by_id.get(pid)
        if not r:
            continue
        item = {"product_id": r["id"], "name": r["name"], "unit": r["unit"], "stock": r["stock"],
                "reorder_qty": r["reorder_qty"]}
        if r["supplier"] is None:
            no_supplier.append(item)
            continue
        g = groups.setdefault(r["supplier_id"], {"supplier_id": r["supplier_id"], "supplier": r["supplier"],
                                                 "phone": r["phone"], "products": []})
        g["products"].append(item)
    return {"groups": list(groups.values()), "not_found": [i for i in ids if i not in by_id],
            "no_supplier": no_supplier}


@mcp.tool()
def get_supplier_for_products(product_ids: list[int]) -> dict:
    """Group products by their supplier.
    Returns {"suppliers": [{supplier_id, supplier, phone, products: [{product_id, name, unit, stock, reorder_qty}]}],
    "not_found": [ids], "no_supplier": [products without a supplier]}.
    """
    with get_conn() as conn:
        g = _group(conn, product_ids)
    return {"suppliers": g["groups"], "not_found": g["not_found"], "no_supplier": g["no_supplier"]}


def _message(supplier: str, products: list[dict]) -> str:
    lines = [f"- {p['name']} – {p['reorder_qty']} {'kg' if p['unit'] == 'kg' else 'pcs'}" for p in products]
    return (f"Namaste {_greeting_name(supplier)} ji, kal tak bhej dijiye:\n" + "\n".join(lines)
            + f"\nDhanyavaad!\n– {SHOP_SIGNATURE}")


@mcp.tool()
def draft_reorder_message(product_ids: list[int], bill_id: int | None = None) -> dict:
    """Draft one polite Hinglish WhatsApp reorder message per supplier for the given products
    (quantity = each product's reorder_qty), and save each draft. Does NOT send anything:
    the shopkeeper reviews it, taps wa_link and picks the supplier in WhatsApp. The result goes to
    the customer's page, so it has no phone number.
    Pass the bill_id when a confirmed bill caused the reorder: it is then drafted once per bill, and a repeat call
    returns the first result with "repeated": true.
    Returns {"drafts": [{draft_id, supplier, message, wa_link}], "not_found": [ids],
    "no_supplier": [products]}.
    """
    def work(conn) -> dict:
        g = _group(conn, product_ids)
        drafts = []
        for grp in g["groups"]:
            msg = _message(grp["supplier"], grp["products"])
            cur = conn.execute("INSERT INTO reorder_drafts (supplier_id, message) VALUES (?, ?)",
                               (grp["supplier_id"], msg))
            drafts.append({
                "draft_id": cur.lastrowid,
                "supplier": grp["supplier"],
                "message": msg,
                "wa_link": report.wa_link(msg),
            })
        return {"drafts": drafts, "not_found": g["not_found"], "no_supplier": g["no_supplier"]}

    return run_effect(bill_id, "draft_reorder_message", work, succeeded=lambda r: bool(r["drafts"]))


@mcp.tool()
def list_reorder_drafts(limit: int = 5) -> dict:
    """Saved reorder drafts: those still to send first, then the newest. No phone numbers: the owner picks the supplier in WhatsApp.
    Returns {"to_send": how many are not sent yet, also beyond the limit,
    "drafts": [{draft_id, supplier, spoken_hi, status: draft or sent, message, wa_link, created_at}],
    "suppliers": every supplier, also without a draft [{supplier, spoken_hi, to_send}]}.
    """
    with get_conn() as conn:
        return report.reorder_drafts(conn, limit)


@mcp.tool()
def mark_draft_sent(draft_id: int) -> dict:
    """The owner has sent this reorder draft in WhatsApp. This only notes it; nothing is sent from here. Safe to repeat.
    Returns {ok: true, draft_id, status: "sent"} or {ok: false, error}.
    """
    with get_conn() as conn:
        if not conn.execute("UPDATE reorder_drafts SET status = 'sent' WHERE id = ?", (draft_id,)).rowcount:
            return {"ok": False, "error": f"draft_id {draft_id} not found"}
    return {"ok": True, "draft_id": draft_id, "status": "sent"}


if __name__ == "__main__":
    init_schema()  # a DB made by an older version gets its missing tables and columns
    mcp.run(transport="stdio")
