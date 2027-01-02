"""The menu on screen, for a customer who came without a list."""
import pytest
from test_engine import run, turn

from agent import parser as P

pytestmark = pytest.mark.usefixtures("db")


@pytest.mark.parametrize("text,category", [
    ("menu dikhao", None), ("menu", None), ("rate list dikhao", None), ("menu mein kya hai", None), ("kya kya milta hai", None), ("show me the menu", None),
    ("मेन्यू दिखाओ", None), ("मेनू दिखाओ", None), ("रेट लिस्ट", None), ("क्या क्या मिलता है", None),
    ("show full menu", None), ("full menu dikhao", None), ("poora menu dikhao na", None), ("can you show me the full menu", None), ("open the menu", None),
    ("menu kholo", None), ("mujhe menu dekhna hai", None), ("aapka menu kya hai bhaiya", None), ("show all items", None), ("saare items dikhao", None),
    ("please show me all products", None), ("शो फुल मेन्यू", None), ("फुल मेनू दिखाओ", None), ("पूरा मेन्यू दिखाइए", None), ("मुझे मेनू देखना है", None), ("सारा सामान दिखाओ", None),
    ("biscuit dikhao", "biscuit"), ("बिस्किट दिखाओ", "biscuit"), ("doodh dikhao", "milk"), ("chips dikhao", "snacks"),
])
def test_asking_opens_the_menu(text, category):
    async def story(engine):
        s = await engine.open_session(0, "hi")
        assert await engine.meant_for_her(s, text)
        t = await turn(engine, s, text)
        assert ("menu_opened", {"category": category}) in t.shows and "nahi" not in t.say.screen and not s.bill

    run(story, P.Parser(providers=[]))


@pytest.mark.parametrize("text", ["do maggi", "maggi dikhao", "oreo hai kya", "pepsi dikhao"])
def test_an_order_or_one_product_does_not(text):
    async def story(engine):
        s = await engine.open_session(0, "hi")
        assert "menu_opened" not in (await turn(engine, s, text)).actions

    run(story, P.Parser(providers=[]))


def test_in_a_call_it_opens_and_the_bill_stays():
    from test_brain import call

    async def story(c, _):
        await c.say("ek parle g")
        for text in ("Show full menu.", "शो फुल मेन्यू", "मेनू दिखाओ"):
            spoken, shown = await c.say(text)
            assert spoken and ("menu_opened", {"category": None}) in shown and c.counter.bill["total"] == 10

    call(story)


@pytest.mark.parametrize("text,to", [
    ("neeche dikhao", "down"), ("aur neeche", "down"), ("scroll down", "down"), ("aur saamaan dikhao", "down"), ("नीचे दिखाओ", "down"), ("नीचे जाओ", "down"),
    ("upar dikhao", "up"), ("ऊपर जाओ", "up"), ("menu band karo", "closed"), ("मेन्यू बंद करो", "closed"), ("band karo", "closed"), ("close the menu", "closed"),
])
def test_the_menu_without_hands(text, to):
    async def story(engine):
        s = await engine.open_session(0, "hi")
        await turn(engine, s, "ek parle g")
        await turn(engine, s, "menu dikhao")
        assert await engine.meant_for_her(s, text)
        t = await turn(engine, s, text)
        assert t.shows == [("menu_moved", {"to": to})] and s.bill["total"] == 10

    run(story, P.Parser(providers=[]))


def test_neeche_jao_between_two_people():
    async def story(engine):
        s = await engine.open_session(1, "hi")  # a regular: the menu is closed
        for text in ("neeche jao", "band karo", "upar"):
            assert not await engine.meant_for_her(s, text)
        assert await engine.meant_for_her(s, "neeche dikhao") and await engine.meant_for_her(s, "menu band karo")
        assert await engine.meant_for_her(await engine.open_session(0, "hi"), "neeche jao")  # somebody new has it open

    run(story, P.Parser(providers=[]))
