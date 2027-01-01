"""Supplier server tests. Calls tool functions directly (not via MCP) against a fresh temp DB."""
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from servers import supplier_server as sup  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from seed import seed

    seed()


def pid(name: str) -> int:
    from common.db import get_conn

    with get_conn() as conn:
        return conn.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()["id"]


MAGGI, AMUL, SUGAR = "Maggi 2-Minute Noodles 70g", "Amul Taaza Milk 500ml", "Sugar Loose 1kg"


def test_groups_by_supplier():
    res = sup.get_supplier_for_products([pid(MAGGI), pid(AMUL), pid("Lux Soap 100g"), 9999])
    by = {s["supplier"]: [p["name"] for p in s["products"]] for s in res["suppliers"]}
    assert by == {"Gupta Distributors": [MAGGI, "Lux Soap 100g"], "Sharma Dairy": [AMUL]}
    assert res["not_found"] == [9999]


def test_draft_reorder_message_and_link():
    res = sup.draft_reorder_message([pid(MAGGI), pid(AMUL), pid(SUGAR)])
    drafts = {d["supplier"]: d for d in res["drafts"]}
    assert set(drafts) == {"Gupta Distributors", "Sharma Dairy", "Jain Traders"}

    gupta = drafts["Gupta Distributors"]
    assert gupta["message"].startswith("Namaste Gupta ji, kal tak bhej dijiye:")
    assert f"{MAGGI} – 48 pcs" in gupta["message"]  # reorder_qty
    assert "Kirana Saathi, Shop #4" in gupta["message"]
    assert "Sugar Loose 1kg – 50 kg" in drafts["Jain Traders"]["message"]

    link = urlparse(gupta["wa_link"])
    assert link.netloc == "wa.me" and link.path == "/"
    assert set(gupta) == {"draft_id", "supplier", "message", "wa_link"} and "98110" not in str(res)
    assert parse_qs(link.query)["text"][0] == gupta["message"]


def test_drafts_saved_and_listed():
    sup.draft_reorder_message([pid(MAGGI)])
    sup.draft_reorder_message([pid(AMUL)])
    drafts = sup.list_reorder_drafts(limit=5)["drafts"]
    assert [d["supplier"] for d in drafts] == ["Sharma Dairy", "Gupta Distributors"]  # newest first
    assert len(sup.list_reorder_drafts(limit=1)["drafts"]) == 1


def test_empty_input():
    assert sup.draft_reorder_message([]) == {"drafts": [], "not_found": [], "no_supplier": []}
    assert sup.list_reorder_drafts()["drafts"] == []
