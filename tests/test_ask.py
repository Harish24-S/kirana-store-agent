"""Questions about a product: "maggi hai kya", "how much is the bread". They get price and stock, never change the bill, and
the "haan" right after an offer takes the offer instead of confirming the bill."""
import asyncio

import pytest
from test_brain import call
from test_engine import AMUL, GOOD_DAY, MAGGI, MOTHER, ROHAN, FakeParser, drafts, execute, lines, one, run, stock, turn

from agent import parser as P
from agent.engine import CounterSession

pytestmark = pytest.mark.usefixtures("db")
BREAD = "Modern White Bread 400g"
WALK_IN = {"id": 1, "name": "Walk-in", "walk_in": True}


# ---------- what is a question ----------

@pytest.mark.parametrize("text,items,lang", [
    ("maggi hai kya", ["maggi"], "hi"), ("colgate hai?", ["colgate"], "hi"), ("pepsi milega?", ["pepsi"], "hi"),
    ("maggi kitne ki hai", ["maggi"], "hi"), ("do you have colgate", ["colgate"], "en"), ("how much is the bread", ["bread"], "en"),
    ("मैगी है क्या", ["maggi"], "hi"), ("कोलगेट है?", ["colgate"], "hi"), ("कोलगेट है", ["colgate"], "hi"), ("पेप्सी मिलेगा?", ["pepsi"], "hi"),
    ("मैगी कितने की है", ["maggi"], "hi"), ("डू यू हैव कोलगेट", ["colgate"], "hi"), ("हाउ मच इज़ द ब्रेड", ["bread"], "hi"),
    ("ਮੈਗੀ ਹੈ", ["maggi"], "hi"), ("bhaiya, kya aapke paas doodh hai", ["doodh"], "hi"), ("maggi hai ki nahi", ["maggi"], "hi"),
    ("ek kilo cheeni kitne ki hai", ["cheeni"], "hi"), ("what's the price of atta", ["atta"], "en"), ("pav hai kya", ["pav"], "hi"),
    ("maggi aur bread hai kya", ["maggi", "bread"], "hi"), ("do you have maggi and bread?", ["maggi", "bread"], "en"),
])
def test_questions(text, items, lang):
    t = P.quick_parse(text)
    assert (t.intent, [i.say for i in t.items], t.lang) == ("ask", items, lang)


@pytest.mark.parametrize("text", [
    "kitna hua", "total kitna", "haan kitna hua", "कितना हुआ", "टोटल कितना", "how much is it", "bill kitna hai", "yeh kitne ka hai",
    "how much did we sell today", "aaj kitni bikri hui", "bhaiya aaj garmi bahut hai na", "kya haal hai", "accha hai", "theek hai",
    "doodh nahi hai", "maggi lena hai", "maggi hai to do de do", "maggi hai kya do de do", "do maggi dena", "do maggi hai", "can i have maggi",
    "pichli baar wala biscuit hai kya", "maggi, bread aur doodh hai kya", "do you have two maggi", "maggi",
])
def test_not_a_product_question(text):
    assert (P.quick_parse(text) or P.rule_parse(text)).intent != "ask"


@pytest.mark.parametrize("text", ["kitna hua", "total kitna"])
def test_the_bill_total_is_still_the_bill_total(text):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "do maggi dena")
        assert "₹28" in (await turn(engine, s, text)).say.screen

    run(story)


def test_do_you_have_is_never_the_number_two():
    assert P.rule_parse("do you have two maggi").items == []
    assert [(i.say, i.qty) for i in P.rule_parse("do you have maggi give me three bread").items][-1] == ("bread", 3)


def test_a_question_makes_no_llm_call(monkeypatch):
    monkeypatch.setenv("PARSER_MODE", "auto")
    parser = P.Parser(providers=None)
    monkeypatch.setattr(P, "_providers", lambda: pytest.fail("a model was asked"))
    assert asyncio.run(parser.parse("maggi hai kya")).source == "rules"


# ---------- the answers ----------

def asked(text, who=ROHAN, first=None):
    """The reply to a question, after checking that it changed nothing."""
    async def story(engine):
        s = CounterSession(dict(who))
        if first:
            await turn(engine, s, first)
        bill = s.bill
        t = await turn(engine, s, text)
        assert s.bill == bill and "bill_updated" not in t.actions and "item_swapped" not in t.actions
        return t

    t = run(story)
    assert drafts() == (1 if first else 0)
    return t


@pytest.mark.parametrize("text,voice,screen", [
    ("maggi hai kya", "हाँ, मैगी है, चौदह रुपये। कितने दूँ?", "Haan, Maggi Noodles hai, ₹14. Kitne doon?"),
    ("मैगी कितने की है", "हाँ, मैगी है, चौदह रुपये। कितने दूँ?", "Haan, Maggi Noodles hai, ₹14. Kitne doon?"),
    ("amul hai kya", "अमूल दूध खत्म है। मदर डेयरी दूध है, सत्ताईस रुपये, दूँ?",
     "Amul Taaza Milk khatam hai. Mother Dairy Toned Milk hai, ₹27. Doon?"),
    ("colgate hai?", "कोलगेट हम नहीं रखते, पर नोट कर लिया। और कुछ चाहिए?", "Colgate hum nahi rakhte, par note kar liya. Aur kuch chahiye?"),
    ("कोलगेट है?", "कोलगेट हम नहीं रखते, पर नोट कर लिया। और कुछ चाहिए?", "Colgate hum nahi rakhte, par note kar liya. Aur kuch chahiye?"),
    ("pepsi milega?", "पेप्सी हम नहीं रखते, पर नोट कर लिया। और कुछ चाहिए?", "Pepsi hum nahi rakhte, par note kar liya. Aur kuch chahiye?"),
    ("maggi aur colgate hai kya", "मैगी है, चौदह रुपये, कोलगेट हम नहीं रखते, पर नोट कर लिया। दूँ?",
     "Maggi Noodles hai, ₹14, colgate hum nahi rakhte, par note kar liya. Doon?"),
])
def test_replies_in_hindi(text, voice, screen):
    t = asked(text)
    assert (t.say.voice, t.say.screen) == (voice, screen)


@pytest.mark.parametrize("text,screen", [
    ("do you have colgate", "We don't keep colgate, but I've noted it. Anything else?"),
    ("how much is the bread", "Yes, we have Modern White Bread, ₹40. How many would you like?"),
    ("do you have amul", "Amul Taaza Milk is out of stock. We have Mother Dairy Toned Milk, ₹27, shall I add it?"),
])
def test_replies_in_english(text, screen):
    assert asked(text).say.screen == screen


def test_focus_and_an_open_bill(pid):
    t = asked("amul hai kya", first="do maggi dena")
    assert t.shows == [("item_focus", {"product_id": pid(AMUL), "state": "out_of_stock"}),
                       ("item_focus", {"product_id": pid(MOTHER), "state": "found"})]


def test_nothing_to_offer(pid):
    execute("UPDATE products SET stock = 0 WHERE category = 'bread'")
    t = asked("bread hai kya")
    assert t.say.screen.endswith("khatam hai. Aur kuch chahiye?") and [p["state"] for _, p in t.shows] == ["out_of_stock"]


def test_the_price_comes_from_the_database():
    execute("UPDATE products SET price = 19 WHERE name = ?", MAGGI)
    assert "₹19" in asked("maggi kitne ki hai").say.screen


# ---------- yes to an offer ----------

def after_offer(*sentences, first=None, who=ROHAN):
    """(bill, last turn) after the sentences."""
    async def story(engine):
        s = CounterSession(dict(who))
        for text in ([first] if first else []) + list(sentences):
            t = await turn(engine, s, text)
        return lines(s), t, s.last_order

    return run(story)


@pytest.mark.parametrize("yes,qty", [
    ("haan", 1), ("de do", 1), ("haan de do", 1), ("haan kar do", 1), ("ok", 1), ("do de do", 2), ("haan, do de do", 2), ("teen packet", 3),
    ("हाँ", 1), ("दे दो", 1), ("दो दे दो", 2), ("yes please", 1), ("give me two", 2), ("de do do", 1),
])
@pytest.mark.parametrize("first", [None, "do maggi dena"])
def test_yes_adds_the_offer_and_never_confirms(yes, qty, first):
    bill, t, order = after_offer("bread hai kya", yes, first=first)
    assert bill == {**({MAGGI: 2} if first else {}), BREAD: qty} and order is None
    assert t.actions == ["item_focus", "bill_updated"] and f"₹{40 * qty + (28 if first else 0)}" in t.say.screen
    assert stock(BREAD) == 6


def test_then_haan_confirms_as_always():
    bill, t, order = after_offer("bread hai kya", "haan", "haan", first="do maggi dena")
    assert bill is None and order["bill"]["total"] == 68 and stock(BREAD) == 5


def test_a_product_already_on_the_bill_is_not_offered():
    t = asked("maggi kitne ki hai", first="do maggi dena")
    assert t.say.screen == "Maggi Noodles hai, ₹14. Kul ₹28, pakka kar doon?"
    bill, _, order = after_offer("maggi kitne ki hai", "haan kar do", first="do maggi dena")
    assert bill is None and order["bill"]["total"] == 28 and [(l["name"], l["qty"]) for l in order["bill"]["lines"]] == [(MAGGI, 2)]


def test_only_the_product_that_is_not_on_the_bill_is_offered():
    bill, _, order = after_offer("bread aur cheeni hai kya", "haan", first="ek bread")
    assert bill == {BREAD: 1, "Sugar Loose 1kg": 1} and order is None


def test_a_product_that_is_not_on_the_bill_is_still_offered():
    assert after_offer("parle g hai kya", "do de do", first="ek cheeni")[0] == {"Sugar Loose 1kg": 1, "Parle-G Biscuits 80g": 2}


def test_yes_to_the_one_that_replaces_amul():
    assert after_offer("amul hai kya", "haan")[0] == {MOTHER: 1}


def test_yes_is_limited_by_the_stock():
    bill, t, _ = after_offer("maggi hai kya", "9 de do")
    assert bill == {MAGGI: 5} and "sirf 5" in t.say.screen


def test_two_offers():
    assert after_offer("maggi aur bread hai kya", "haan")[0] == {MAGGI: 1, BREAD: 1}
    bill, t, _ = after_offer("maggi aur bread hai kya", "do de do")
    assert bill is None and "Kaun sa" in t.say.screen
    assert after_offer("maggi aur colgate hai kya", "do de do")[0] == {MAGGI: 2}


def test_eggs_are_offered_by_the_packet():
    assert after_offer("ande hai kya", "do de do", who=WALK_IN)[0] == {"Farm Eggs (6 pcs)": 2}


@pytest.mark.parametrize("other", ["ek good day dena", "kitna hua", "namaste", "colgate hai kya", "nahi", "ruko"])
def test_any_other_sentence_ends_the_offer(other):
    bill, t, order = after_offer("bread hai kya", other, "haan", first="do maggi dena")
    assert bill is None and BREAD not in [l["name"] for l in order["bill"]["lines"]]


@pytest.mark.parametrize("no", ["nahi", "nahi chahiye", "rehne do", "नहीं चाहिए"])
def test_no_turns_down_the_offer_and_keeps_the_bill(no):
    bill, t, order = after_offer("bread hai kya", no, first="do maggi dena")
    assert bill == {MAGGI: 2} and order is None and "₹28" in t.say.screen


def test_the_confirm_button_and_cancel_mean_the_bill():
    assert after_offer("bread hai kya", "haan, confirm kar do", first="do maggi dena")[2]["bill"]["total"] == 28
    assert after_offer("bread hai kya", "cancel kar do", first="ek good day dena")[0] is None


def test_yes_without_an_offer_confirms():
    assert after_offer("colgate hai kya", "haan", first="do maggi dena")[2]["bill"]["total"] == 28


def test_yes_again_because_its_reply_was_cut_off():
    """It adds once and does not confirm."""
    async def story(engine):
        s = CounterSession(ROHAN)
        for text in ("do maggi dena", "bread hai kya"):
            await turn(engine, s, text)
        async for _ in engine.handle(s, "haan"):
            break
        await turn(engine, s, "haan")
        assert lines(s) == {MAGGI: 2, BREAD: 1} and s.last_order is None
        await turn(engine, s, "haan")
        assert s.last_order["bill"]["total"] == 68

    run(story)
    assert one("SELECT COUNT(*) FROM bills WHERE status = 'draft'") == 0


# ---------- in a call ----------

def test_in_a_call_and_after_a_silence():
    async def story(c, _):
        await c.say("do maggi dena")
        spoken, shown = await c.say("ब्रेड है क्या")
        assert spoken == "हाँ, ब्रेड है, चालीस रुपये। कितने दूँ?" and [a for a, _ in shown] == ["caption", "item_focus", "caption"]
        await c.say("हाँ")
        assert lines(c.counter) == {MAGGI: 2, BREAD: 1}
        await c.say("good day hai kya")
        assert (await c.d.user_idle(level=1)).text == "हाँ, गुड डे है, तीस रुपये। कितने दूँ?"  # the open question, so "haan" takes the offer
        await c.say("haan")
        assert lines(c.counter) == {MAGGI: 2, BREAD: 1, GOOD_DAY: 1} and c.counter.last_order is None

    call(story)
