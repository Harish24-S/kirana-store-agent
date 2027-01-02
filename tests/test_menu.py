"""The menu on screen, for a customer who came without a list."""
import pytest
from test_engine import run, turn

from agent import parser as P

pytestmark = pytest.mark.usefixtures("db")


@pytest.mark.parametrize("text,category", [
    ("menu dikhao", None), ("menu", None), ("rate list dikhao", None), ("menu mein kya hai", None), ("kya kya milta hai", None), ("show me the menu", None),
    ("मेन्यू दिखाओ", None), ("मेनू दिखाओ", None), ("रेट लिस्ट", None), ("क्या क्या मिलता है", None),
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
