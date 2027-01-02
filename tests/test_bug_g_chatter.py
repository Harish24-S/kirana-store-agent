"""Speech has no commas, so "नहीं नहीं एक और मैगी" arrives as one run of words. Chatter must never become an item.

Seen live (session 7b1869c9): the agent answered "नहीं नहीं हमारे यहाँ नहीं मिलता", and the recogniser once wrote
"दो मैगी" in Gurmukhi letters.
"""
import pytest

from agent import parser as P
from agent.engine import CounterSession
from agent.parser import Item, Turn
from common.db import get_conn
from common.text import norm
from tests.test_engine import MAGGI, ROHAN, FakeParser, lines, run, turn

pytestmark = pytest.mark.usefixtures("db")
BREAD = "bread"


def after_two_maggi(text, answers={}):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "do maggi")
        assert lines(s) == {MAGGI: 2}
        t = await turn(engine, s, text)
        return lines(s), t.say

    return run(story, FakeParser(answers))


def first(text, answers={}):
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, text)
        return lines(s), t.say

    return run(story, FakeParser(answers))


def no_refusal(say):
    return "नहीं मिलता" not in say.voice and "nahi milta" not in say.screen and "don't sell" not in say.screen


@pytest.mark.parametrize("text", [
    "नहीं नहीं एक और मैगी", "nahi nahi ek aur maggi", "रुको रुको एक और मैगी", "अरे एक और मैगी", "no no one more maggi",
    "wait one more maggi", "नहीं नहीं तीन मैगी", "nahi nahi teen maggi", "no no three maggi", "नहीं, तीन मैगी", "नहीं नहीं तीन",
    "दो नहीं तीन मैगी", "मैगी दो नहीं तीन", "दो मैगी नहीं तीन मैगी", "sorry actually one more maggi", "listen one more maggi please",
    "umm matlab ek aur maggi", "अच्छा सुनो ना एक और मैगी कितना हुआ", "एक मिनट एक और मैगी", "achha suniye ek aur maggi total batao",
])
def test_two_maggi_become_three(text):
    bill, say = after_two_maggi(text)
    assert bill == {MAGGI: 3} and no_refusal(say)


@pytest.mark.parametrize("text", ["मैगी नहीं ब्रेड दे दो", "maggi nahi bread de do", "मैगी नहीं चाहिए ब्रेड दे दो", "maggi hata do ek bread de do"])
def test_not_this_but_that(text):
    bill, say = after_two_maggi(text)
    assert MAGGI not in bill and list(bill.values()) == [1] and BREAD in next(iter(bill)).lower() and no_refusal(say)


def test_only_the_real_item_is_named_as_not_sold():
    bill, say = after_two_maggi("नहीं नहीं एक कोलगेट")
    assert bill == {MAGGI: 2} and say.voice.startswith("कोलगेट हम नहीं रखते, पर नोट कर लिया।")


@pytest.mark.parametrize("text", ["मैगी नहीं चाहिए", "maggi nahi chahiye", "मैगी नहीं", "i don't want maggi"])
def test_removal_still_works(text):
    assert after_two_maggi(text)[0] is None


@pytest.mark.parametrize("text", [
    "नहीं", "नहीं नहीं", "nahi nahi ruko", "no no wait", "रुको", "अरे सुनो ना", "umm", "sorry", "actually", "listen", "कितना हुआ",
    "kitna hua", "total batao", "टोटल बताओ", "और कुछ नहीं", "aur kuch nahi", "haan ruko", "ok wait", "कोई बात नहीं", "हाँ कितना हुआ",
])
def test_chatter_alone_keeps_the_bill_open(text):
    bill, say = after_two_maggi(text)
    if P.quick_parse(text).intent == "wait":
        assert bill == {MAGGI: 2} and say.screen == "Ji, boliye."
        return
    assert bill == {MAGGI: 2} and no_refusal(say) and "अट्ठाईस रुपये" in say.voice.replace("twenty-eight rupees", "अट्ठाईस रुपये")


@pytest.mark.parametrize("text", ["अरे दीदी सुनो ना दो मैगी दे दो और कितना हुआ", "arey didi suno na do maggi de do aur kitna hua",
                                  "hey listen two maggi please how much is it", "hello do maggi", "ਦੋ ਮੈਗੀ"])
def test_first_order_with_chatter(text):
    bill, say = first(text)
    assert bill == {MAGGI: 2} and say.screen in ("Kul ₹28, pakka kar doon?", "That's ₹28, shall I confirm?")


@pytest.mark.parametrize("text", ["नहीं नहीं दो", "नहीं नहीं तीन", "nahi nahi", "wait wait"])
def test_chatter_without_a_bill(text):
    bill, say = first(text)
    assert bill is None and no_refusal(say)


def test_nahi_chahiye_covers_both_items():
    items = P.rule_parse("doodh aur bread nahi chahiye", [MAGGI, "Bread"]).items
    assert [(i.say, i.action) for i in items] == [("doodh", "remove"), ("bread", "remove")]


def test_make_it_two_in_hindi_script():
    assert after_two_maggi("तीन मैगी कर दो")[0] == {MAGGI: 3}


def test_milk_is_not_there_then_give_bread():
    assert [(i.say, i.action) for i in P.rule_parse("दूध नहीं है तो ब्रेड दे दो", [MAGGI]).items] == [("bread", "add")]


@pytest.mark.parametrize("text", ["haan ruko", "ok wait", "haan suno", "हाँ रुको", "yes sorry", "haan nahi", "haan kitna hua"])
def test_yes_with_a_hesitation_never_confirms(text):
    assert P.quick_parse(text).intent in ("other", "wait")


# ---------- the guard in the engine: whatever the LLM returns ----------

@pytest.mark.parametrize("say", ["nahi nahi", "नहीं नहीं", "ruko", "रुको रुको", "arey", "अरे", "suno na", "सुनो ना", "achha", "matlab", "umm",
                                 "wait", "no no", "sorry", "actually", "listen", "kitna hua", "कितना हुआ", "total batao", "haan", "nahi nahi teen"])
def test_engine_drops_items_that_are_only_chatter(say):
    bad = Turn(intent="change", items=[Item(say=say), Item(say="maggi")])
    bill, reply = after_two_maggi("x", {"x": bad})
    assert bill == {MAGGI: 3} and no_refusal(reply)
    bill, reply = after_two_maggi("x", {"x": Turn(intent="change", items=[Item(say=say, qty=3)])})
    assert bill == {MAGGI: 2} and no_refusal(reply)


def test_engine_takes_chatter_off_an_item():
    bill, reply = after_two_maggi("x", {"x": Turn(intent="change", items=[Item(say="nahi nahi maggi"), Item(say="arey colgate")])})
    assert bill == {MAGGI: 3} and "arey" not in reply.screen.lower() and "colgate" in reply.screen.lower()


def test_no_product_word_counts_as_chatter():
    with get_conn() as conn:
        for p in conn.execute("SELECT name, brand, aliases, aliases_hi FROM products").fetchall():
            for field in (p["name"], p["brand"], *p["aliases"].split(","), *p["aliases_hi"].split(",")):
                say = Item(say=field or "").say
                assert P.without_chatter(say) == say, field


def test_gurmukhi_letters_read_like_devanagari():
    assert norm("ਦੋ ਮੈਗੀ") == norm("दो मैगी") and norm("ਅੰਡੇ") == norm("अंडे")


@pytest.mark.parametrize("text", ["या दो मैगी", "ya do maggi", "भैरया दो मैगी"])
def test_half_a_bhaiya_is_not_an_item(text):
    """Seen live: "भैया" was heard as "या" and "भैरया", and she said "yaa hamare yahan nahi milta"."""
    on_bill, say = first(text)
    assert on_bill == {MAGGI: 2} and no_refusal(say)


def test_no_product_name_is_taken_for_bhaiya():
    with get_conn() as conn:
        names = " ".join(f"{r['spoken_hi']} {r['aliases_hi']}" for r in conn.execute("SELECT spoken_hi, aliases_hi FROM products"))
    assert not [w for w in norm(names).split() if P._is_bhaiya(w)]
