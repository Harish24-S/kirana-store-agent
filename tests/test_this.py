"""Touch plus talk: "yeh", "isko" and "iska" are the product touched or mentioned last, never the name of a product."""
import asyncio

import pytest
from test_engine import AMUL, MAGGI, MOTHER, lines, one, run, turn
from test_smart import both, talk

from agent import parser as P

pytestmark = pytest.mark.usefixtures("db")
BREAD = "Modern White Bread 400g"
WHICH = "Kaun sa saamaan? Naam bataiye."
TWO = ("yeh do de do", "ye do de do", "isko do kar do", "yeh wala do kar do", "ये दो दे दो", "यह दो दे दो", "इसको दो कर दो", "इसे दो कर दो")
GONE = ("yeh wala hata do", "isko hata do", "yeh hata do", "ये वाला हटा दो", "यह वाला हटा दो", "इसको हटा दो")
PRICE = ("iska daam kya hai?", "iska rate kya hai", "yeh kitne ka hai", "इसका दाम क्या है?", "इसका दाम क्या है", "यह कितने का है")
WITH = ("iske saath ek doodh", "iske saath ek doodh de do", "इसके साथ एक दूध", "इसके साथ एक दूध दे दो")


def touched(*steps):
    """Each step: (a tap as (product, qty) or a sentence, the bill after it). One call = one customer without a history."""
    async def story(engine):
        s = await engine.open_session(0)
        t = None
        for step, bill in steps:
            if isinstance(step, tuple):
                await engine.set_qty(s, 0, one("SELECT id FROM products WHERE name = ?", step[0]), step[1])
            else:
                t = await turn(engine, s, step)
                assert "nahi milta" not in t.say.screen, (step, t.say.screen)
            assert lines(s) == bill, (step, t and t.say.screen, lines(s))
        return t and t.say.screen

    return run(story, P.Parser(providers=[]))


@pytest.mark.parametrize("text", TWO)
def test_two_of_the_one_that_was_touched(text):
    touched(("teen maggi dena", {MAGGI: 3}), ((BREAD, 1), {MAGGI: 3, BREAD: 1}), (text, {MAGGI: 3, BREAD: 2}), (text, {MAGGI: 3, BREAD: 2}))


@pytest.mark.parametrize("text", GONE)
def test_take_away_the_one_that_was_touched(text):
    touched(((MAGGI, 1), {MAGGI: 1}), ((BREAD, 1), {MAGGI: 1, BREAD: 1}), ((MAGGI, 3), {MAGGI: 3, BREAD: 1}), (text, {BREAD: 1}))


@pytest.mark.parametrize("text", PRICE)
def test_its_price(text):
    said = touched(((MAGGI, 1), {MAGGI: 1}), ((BREAD, 1), {MAGGI: 1, BREAD: 1}), (text, {MAGGI: 1, BREAD: 1}))
    assert said == "Modern White Bread hai, ₹40. Kul ₹54, pakka kar doon?"


@pytest.mark.parametrize("text", WITH)
def test_something_with_it(text):
    touched(((MAGGI, 1), {MAGGI: 1}), (text, {MAGGI: 1, MOTHER: 1}))


def test_the_one_mentioned_last():
    for two, gone in zip(("yeh do de do", "इसको दो कर दो"), ("yeh wala hata do", "ये वाला हटा दो")):
        touched(("ek maggi aur ek bread dena", {MAGGI: 1, BREAD: 1}), (two, {MAGGI: 1, BREAD: 2}), (gone, {MAGGI: 1}), (two, {MAGGI: 1, BREAD: 2}))
        # only asked about: not on the bill yet
        touched(("ek maggi dena", {MAGGI: 1}), ("bread hai kya", {MAGGI: 1}), (two, {MAGGI: 1, BREAD: 2}))
        touched(("bread hai kya", None), ("iska daam kya hai", None), (two, {BREAD: 2}), (gone, None))


def test_more_and_without_a_number():
    touched(((BREAD, 1), {BREAD: 1}), ("yeh de do", {BREAD: 1}), ("yeh do aur de do", {BREAD: 3}), ("yeh ek aur de do", {BREAD: 4}), ("isme se ek hata do", {BREAD: 3}))
    touched(((BREAD, 1), {BREAD: 1}), ("yeh maggi do de do", {BREAD: 1, MAGGI: 2}), ("yeh 50 ka hai", {BREAD: 1, MAGGI: 2}))


@pytest.mark.parametrize("text", [*TWO[:3], *TWO[4:7], GONE[0], GONE[3], PRICE[0], PRICE[3]])
def test_nothing_was_touched(text):
    assert touched((text, None)) == WHICH


def test_two_on_the_bill_and_none_touched_since_the_last_order():
    talk([("ek maggi aur ek bread dena", None, {MAGGI: 1, BREAD: 1}), ("confirm kar do", None, None), ("yeh do de do", WHICH, None)], customer=0)


def test_an_out_of_stock_tile():
    said = touched(((AMUL, 1), None), ("yeh do de do", {MOTHER: 2}), ("isko teen kar do", {MOTHER: 3}))
    assert said == "Mother Dairy Toned Milk ab 3 hain. Kul ₹81, pakka kar doon?"


def test_not_this_one_still_works():
    talk(*both("yeh nahi, yippee de do", "यह नहीं, यिप्पी दे दो", ("do maggi dena", None, {MAGGI: 2}),
               ("{}", None, {"Yippee Magic Masala Noodles 70g": 2})))


@pytest.mark.parametrize("text", [*TWO, *GONE, *PRICE, *WITH])
def test_no_model_is_asked(monkeypatch, text):
    monkeypatch.setenv("PARSER_MODE", "auto")
    monkeypatch.setattr(P, "_providers", lambda: pytest.fail("a model was asked"))
    assert asyncio.run(P.Parser().parse(text, [MAGGI])).source == "rules"
