"""A plain number of eggs means eggs, not packs of 6."""
import pytest

from agent.engine import CounterSession, packs
from agent.parser import Item, Turn
from agent.phrases import N
from tests.test_engine import MAGGI, ROHAN, FakeParser, execute, lines, run, turn

pytestmark = pytest.mark.usefixtures("db")
SIX, TRAY = "Farm Eggs (6 pcs)", "Farm Eggs Tray (30 pcs)"


def order(*texts, answers={}):
    async def story(engine):
        s = CounterSession(ROHAN)
        for text in texts:
            t = await turn(engine, s, text)
        return lines(s), t.say

    return run(story, FakeParser(answers))


@pytest.mark.parametrize("text,bill,told", [
    ("तीन अंडे", {SIX: 1}, True), ("teen ande", {SIX: 1}, True), ("three eggs", {SIX: 1}, True), ("aath ande", {SIX: 2}, True),
    ("आठ अंडे दे दो", {SIX: 2}, True), ("chhe ande", {SIX: 1}, False), ("barah ande", {SIX: 2}, False), ("tees ande", {SIX: 5}, False),  # Rohan buys the small pack
    ("do packet ande", {SIX: 2}, False), ("दो पैकेट अंडे", {SIX: 2}, False), ("ande do packet", {SIX: 2}, False),
    ("two packets of eggs", {SIX: 2}, False), ("ande ka packet de do", {SIX: 1}, False),
    ("ek tray ande", {TRAY: 1}, False), ("एक ट्रे अंडे", {TRAY: 1}, False), ("ek darjan ande", {SIX: 2}, False),
    ("do packet maggi aur teen ande", {MAGGI: 2, SIX: 1}, True), ("do packet maggi teen ande", {MAGGI: 2, SIX: 1}, True),
])
def test_how_many_packs(text, bill, told):
    got, say = order(text)
    assert got == bill
    assert ("6 pc" in say.screen) == told


def test_thirty_eggs_are_a_tray_for_a_new_customer():
    async def story(engine):
        s = CounterSession({"id": None, "name": "Walk-in", "walk_in": True})
        assert engine._choose(s, [{"product_id": 1, "name": SIX, "stock": 15}, {"product_id": 2, "name": TRAY, "stock": 3}],
                              Item(say="ande", qty=30))["name"] == TRAY

    run(story)


def test_she_says_the_pack_size():
    assert order("तीन अंडे")[1].voice.startswith("अंडे का पैकेट छह पीस का है।")


def test_small_pack_even_when_trays_have_more_stock():
    execute("UPDATE products SET stock = 99 WHERE name = ?", TRAY)
    assert order("teen ande")[0] == {SIX: 1}
    assert order("do packet ande")[0] == {SIX: 2}


def test_with_a_model_too():
    turn_ = Turn(intent="order", items=[Item(say="ande", qty=2)])
    assert order("do packet ande", answers={"do packet ande": turn_})[0] == {SIX: 2}
    assert order("do ande", answers={"do ande": turn_})[0] == {SIX: 1}


def test_changes():
    assert order("do packet ande", "ek packet ande hata do")[0] == {SIX: 1}
    assert order("barah ande", "chhe ande hata do")[0] == {SIX: 1}
    assert order("chhe ande", "haan do kar do")[0] == {SIX: 2}  # "make it two": the two on the screen are packs


def test_plus_button_and_history_count_packs(pid):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "teen ande")
        await engine.set_qty(s, s.bill["bill_id"], pid(SIX), 3)
        assert lines(s) == {SIX: 3}
        s = CounterSession(ROHAN, usual=[], visits=[{"items": [{"product_id": pid(SIX), "name": SIX, "qty": 2}]}])
        await turn(engine, s, "pichli baar wala de do")
        assert lines(s) == {SIX: 2}

    run(story)


def test_packs():
    assert packs(3, None, SIX) == (1, N(6, "pcs")) and packs(8, None, SIX) == (2, N(6, "pcs"))
    assert packs(2, "pack", SIX) == (2, None) and packs(1, "pack", TRAY) == (1, None)
