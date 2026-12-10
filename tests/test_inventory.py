"""Inventory server tests. Calls tool functions directly (not via MCP) against a fresh temp DB."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from servers import inventory_server as inv  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from seed import seed

    seed()


def pid(name: str) -> int:
    from common.db import get_conn

    with get_conn() as conn:
        return conn.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()["id"]


def test_doodh_finds_milk():
    matches = inv.search_products("doodh")["matches"]
    assert matches, "no matches for doodh"
    assert all(m["category"] == "milk" for m in matches)
    assert matches[0]["score"] == 100
    # In-stock milk ranks above out-of-stock Amul on a tie.
    assert matches[0]["in_stock"]


def test_maggie_typo_finds_maggi():
    top = inv.search_products("maggie")["matches"][0]
    assert top["name"].startswith("Maggi")


def test_fuzzy_typo_without_alias():
    top = inv.search_products("magi noodle")["matches"][0]
    assert top["category"] == "noodles"


def test_unknown_item_returns_nothing():
    assert inv.search_products("iphone charger")["matches"] == []


def test_check_stock():
    amul, md = pid("Amul Taaza Milk 500ml"), pid("Mother Dairy Toned Milk 500ml")
    res = inv.check_stock([amul, md, 9999])
    by = {i["product_id"]: i for i in res["items"]}
    assert by[amul]["in_stock"] is False and by[amul]["stock"] == 0
    assert by[md]["in_stock"] is True
    assert res["not_found"] == [9999]


def test_amul_alternatives_mother_dairy_first():
    res = inv.suggest_alternatives(pid("Amul Taaza Milk 500ml"))
    alts = res["alternatives"]
    assert alts[0]["name"].startswith("Mother Dairy")
    assert alts[0]["price_diff"] == 0
    assert all(a["category"] == "milk" and a["in_stock"] for a in alts)


def test_deduct_then_low_stock():
    md = pid("Mother Dairy Toned Milk 500ml")  # stock 20, reorder_level 10
    res = inv.deduct_stock([{"product_id": md, "qty": 12}])
    assert res["ok"]
    assert res["updated"][0]["stock"] == 8
    assert [l["product_id"] for l in res["low_stock_after"]] == [md]
    assert inv.check_stock([md])["items"][0]["stock"] == 8
    low = {i["product_id"]: i for i in inv.get_low_stock()["items"]}
    assert md in low and low[md]["supplier_id"] == 2 and low[md]["reorder_qty"] == 40


def test_deduct_is_all_or_nothing():
    lux, maggi = pid("Lux Soap 100g"), pid("Maggi 2-Minute Noodles 70g")  # maggi stock 5
    res = inv.deduct_stock([{"product_id": lux, "qty": 2}, {"product_id": maggi, "qty": 6}])
    assert not res["ok"]
    assert res["problems"][0]["product_id"] == maggi
    stocks = {i["product_id"]: i["stock"] for i in inv.check_stock([lux, maggi])["items"]}
    assert stocks == {lux: 20, maggi: 5}
