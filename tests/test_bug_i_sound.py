"""The recogniser spells brand names a new way each time. Seen live: महगी, मॅगी and "Team Maggie." for (तीन) मैगी."""
import pytest

from agent.parser import romanise, rule_parse
from common.db import get_conn
from common.text import sound
from tests.test_bug_g_chatter import after_two_maggi, first, no_refusal
from tests.test_engine import MAGGI

pytestmark = pytest.mark.usefixtures("db")


def search(q):
    from servers.inventory_server import search_products
    return search_products(romanise(q))["matches"]


@pytest.mark.parametrize("word", ["महगी", "मॅगी", "मैगी", "मेगी", "मैगि", "मग्गी", "मेग्गी", "माग़ी", "maggie", "magi", "megi", "meggy", "ਮੈਗੀ", "ਮੱਗੀ"])
def test_maggi_however_it_is_spelled(word):
    found = search(word)
    assert found and found[0]["name"] == MAGGI


@pytest.mark.parametrize("text,count", [("दो मॅगी", 2), ("दो महगी", 2), ("Team Maggie.", 3), ("टीम मैगी", 3), ("दो महंगी", 2)])
def test_first_order(text, count):
    bill, say = first(text)
    assert bill == {MAGGI: count} and no_refusal(say)


@pytest.mark.parametrize("text", ["नहीं नहीं एक और महगी", "नहीं नहीं एक और मॅगी", "नहीं नहीं एक और महंगी", "no no Team Maggie"])
def test_one_more(text):
    bill, say = after_two_maggi(text)
    assert bill == {MAGGI: 3} and no_refusal(say)


def test_too_expensive_is_not_maggi():
    assert all(i.say != "maggi" for i in rule_parse("बहुत महंगी है", [MAGGI]).items)


@pytest.mark.parametrize("word", ["कोलगेट", "colgate", "पनीर", "शैम्पू", "मग", "mug", "मक्खन", "मूंगफली", "मछली", "magazine", "mango", "आम",
                                  "प्याज", "टमाटर", "नमक", "पेन", "दही", "घी", "मिर्च", "हल्दी", "सिगरेट", "माचिस", "केक", "कॉफी", "surf", "pepsi",
                                  "मटर", "मोमबत्ती", "झाड़ू", "बैटरी", "बादाम", "काजू", "मैदा", "सूजी", "बेसन", "अदरक", "लहसुन"])
def test_what_we_do_not_sell_is_still_refused(word):
    assert search(word) == []


def test_no_two_categories_sound_the_same():
    seen = {}  # sound -> {word: categories}
    with get_conn() as conn:
        for p in conn.execute("SELECT name, category, brand, aliases, aliases_hi FROM products").fetchall():
            for w in romanise(" ".join([p["name"], p["brand"] or "", p["aliases"], p["aliases_hi"]])).split():
                if len(sound(w)) >= 4:
                    seen.setdefault(sound(w), {}).setdefault(w, set()).add(p["category"])
    clashes = {k: v for k, v in seen.items() if len(v) > 1 and not set.intersection(*v.values())}
    assert clashes == {}


def test_the_two_live_calls():
    """Sessions 233ab75f and 74bf4658, word for word."""
    from agent.engine import CounterSession
    from tests.test_engine import ROHAN, lines, run, turn

    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "ਦੋ ਮੈਗੀ")
        await turn(engine, s, "नहीं नहीं एक और महगी")
        assert lines(s) == {MAGGI: 3}
        s = CounterSession(ROHAN)
        await turn(engine, s, "दो मॅगी")
        assert lines(s) == {MAGGI: 2}

    run(story)
