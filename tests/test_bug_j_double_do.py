"""Seen live (session 0af41ef1): "हाँ कर दो" was heard as "हाँ कर दो दो", and the milk became 2."""
import pytest

from agent import parser as P
from agent.engine import CounterSession
from tests.test_engine import MAGGI, MOTHER, ROHAN, lines, run, turn

pytestmark = pytest.mark.usefixtures("db")


def after(order, text):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, order)
        t = await turn(engine, s, text)
        return s, t

    return run(story)


@pytest.mark.parametrize("text", ["हाँ कर दो दो", "ठीक है कर दो दो", "haan kar do do"])
def test_a_doubled_last_word_still_confirms(text):
    assert P.quick_parse(text).intent == "confirm"
    s, t = after("teen maggi aur ek doodh", text)
    assert t.actions == ["order_confirmed"] and s.bill is None
    assert {l["name"]: l["qty"] for l in s.last_order["bill"]["lines"]} == {MAGGI: 3, MOTHER: 1}


@pytest.mark.parametrize("text", ["दो कर दो", "हाँ दो कर दो", "haan do kar do"])
def test_make_it_two(text):
    s, _ = after("teen maggi", text)
    assert lines(s) == {MAGGI: 2} and s.last_order is None


def test_two_maggi_after_yes_is_an_order():
    s, _ = after("ek doodh", "हाँ कर दो दो मैगी")
    assert lines(s) == {MOTHER: 1, MAGGI: 2} and s.last_order is None
