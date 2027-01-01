"""Bug b: misspelt Maggi must find Maggi; things the shop doesn't sell must find nothing."""
import pytest

from servers import customer_server as cs
from servers import inventory_server as inv

pytestmark = pytest.mark.usefixtures("db")


@pytest.mark.parametrize("word", ["maggi", "maggie", "meggi", "megi", "magi", "maggy", "Magi noodles", "मेगी", "मैगी"])
def test_maggi_spellings(word):
    assert inv.search_products(word)["matches"][0]["name"].startswith("Maggi")


@pytest.mark.parametrize("word", ["colgate", "toothpaste", "pyaaz", "paneer", "surf", "shampoo", "colgate toothpaste",
                                  "surf excel", "iphone charger", "pen", "कोलगेट", "टूथपेस्ट", "प्याज", "प्याज़", "पनीर",
                                  "सर्फ", "शैंपू"])
def test_not_sold_here(word):
    assert inv.search_products(word)["matches"] == []
    assert not cs.get_last_purchased(1, word)["found"]


@pytest.mark.parametrize("word,category", [
    ("doodh", "milk"), ("dudh", "milk"), ("cheeni", "sugar"), ("chini", "sugar"), ("chai", "tea"), ("chai patti", "tea"),
    ("anda", "eggs"), ("ande", "eggs"), ("sabun", "soap"), ("bread", "bread"), ("biskut", "biscuit"), ("biscuits", "biscuit"),
    ("chawal", "rice"), ("atta", "atta"), ("daal", "dal"), ("tel", "oil"), ("chips", "snacks"), ("namkeen", "snacks"),
])
def test_generic_words_still_work(word, category):
    assert inv.search_products(word)["matches"][0]["category"] == category


@pytest.mark.parametrize("word,name", [
    ("lays", "Lay's"), ("parle ji", "Parle-G"), ("parle-g", "Parle-G"), ("good day", "Britannia Good Day"),
    ("gud day", "Britannia Good Day"), ("kurkure", "Kurkure"), ("amul doodh", "Amul"), ("brown bread", "Harvest Gold"),
    ("marie", "Britannia Marie"), ("bourbon", "Britannia Bourbon"), ("detol", "Dettol"), ("safola", "Saffola"),
    ("tata chai patti", "Tata Tea"), ("bhujiya", "Haldiram's"), ("yipee", "Yippee"),
])
def test_named_products_still_work(word, name):
    assert inv.search_products(word)["matches"][0]["name"].startswith(name)
