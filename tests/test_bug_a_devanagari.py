"""Bug a: Hindi script must work in product search and in "last purchased" lookups."""
import pytest

from common.db import get_conn
from servers import customer_server as cs
from servers import inventory_server as inv

pytestmark = pytest.mark.usefixtures("db")
ROHAN = 1

CATEGORY_WORDS = {"बिस्किट": "biscuit", "दूध": "milk", "चाय": "tea", "अंडा": "eggs", "आटा": "atta", "चावल": "rice",
                  "दाल": "dal", "तेल": "oil", "चीनी": "sugar", "साबुन": "soap", "ब्रेड": "bread", "नमकीन": "snacks",
                  "नूडल्स": "noodles"}


@pytest.mark.parametrize("word,category", CATEGORY_WORDS.items())
def test_category_word_finds_only_that_category(word, category):
    matches = inv.search_products(word, limit=10)["matches"]
    assert matches and {m["category"] for m in matches} == {category}


@pytest.mark.parametrize("word,category", CATEGORY_WORDS.items())
def test_category_word_is_understood_by_last_purchased(word, category):
    assert cs.get_last_purchased(ROHAN, word).get("category") == category


@pytest.mark.parametrize("query,name", [
    ("मैगी", "Maggi"), ("पारले जी", "Parle-G"), ("गुड डे", "Britannia Good Day"), ("अमूल दूध", "Amul"),
    ("मदर डेयरी", "Mother Dairy"), ("टाटा चाय", "Tata Tea"), ("कुरकुरे", "Kurkure"), ("ब्राउन ब्रेड", "Harvest Gold"),
    ("अरहर दाल", "Toor Dal"), ("सरसों का तेल", "Dhara"),
])
def test_product_name_in_hindi(query, name):
    assert inv.search_products(query)["matches"][0]["name"].startswith(name)


def test_last_biscuit_from_a_hindi_sentence():
    r = cs.get_last_purchased(ROHAN, "वो वाला बिस्किट जो पिछली बार लिया था")
    assert r["found"] and r["name"] == "Britannia Good Day Cashew 75g"


@pytest.mark.parametrize("a,b", [
    ("अंडे", "अण्डे"),            # anusvara / half nasal
    ("अंडा", "अँडा"),             # anusvara / chandrabindu
    ("ब्रेड", "ब्रेड\u093c"),        # with / without nukta sign
    ("सरसों", "सरसोँ"),
])
def test_spelling_variants_are_equal(a, b):
    ra, rb = inv.search_products(a)["matches"], inv.search_products(b)["matches"]
    assert ra and ra == rb


def test_norm_treats_nukta_and_chandrabindu_variants_as_equal():
    from common.text import norm

    assert norm("हाँ") == norm("हां") != ""
    assert norm("अंडे") == norm("अण्डे")
    assert norm("\u095b") == norm("\u091c\u093c") == norm("\u091c")  # precomposed za, ja + nukta, ja
    assert norm("  Parle-G, दूध! ") == "parle g दूध"


def test_every_product_has_hindi_words():
    with get_conn() as conn:
        rows = conn.execute("SELECT name, aliases_hi, spoken_hi FROM products").fetchall()
    assert len(rows) == 34
    for r in rows:
        for col in ("aliases_hi", "spoken_hi"):
            assert r[col] and any("\u0900" <= ch <= "\u097f" for ch in r[col]), (r["name"], col)
            assert not any(ch.isascii() and ch.isalpha() for ch in r[col]), (r["name"], col)
    assert next(r for r in rows if r["name"].startswith("Maggi"))["spoken_hi"] == "मैगी"


@pytest.fixture
def old_db(tmp_path, monkeypatch):
    """A DB made before the Hindi columns existed."""
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT NOT NULL, brand TEXT, category TEXT, unit TEXT,"
                " price REAL NOT NULL, stock INTEGER, reorder_level INTEGER, reorder_qty INTEGER, supplier_id INTEGER, aliases TEXT)")
    old.execute("INSERT INTO products (name, category, price, stock, aliases) VALUES ('Maggi', 'noodles', 14, 5, 'maggi')")
    old.commit()
    old.close()
    monkeypatch.setenv("DB_PATH", str(path))


def test_old_database_gets_the_new_columns(old_db):
    from common.db import init_schema

    init_schema()
    assert inv.search_products("maggi")["matches"][0]["name"] == "Maggi"  # NULL Hindi columns are fine


def test_servers_upgrade_an_old_database_when_they_start(old_db):
    """Several servers start on the same old DB at once; none of them may fail or find a column missing."""
    import asyncio

    from agent.mcp_client import call_once

    async def go():
        call = ("inventory_server.py", "search_products", {"query": "maggi"})
        return await asyncio.gather(*(call_once(*call) for _ in range(3)))

    for res in asyncio.run(go()):
        assert res.get("matches"), res
