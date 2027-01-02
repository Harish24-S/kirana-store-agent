"""Brands we do not have, named alone ("oreo hai kya"), and a plain no when no bill is open."""
import pytest
from test_engine import GOOD_DAY, lines, run, turn

from agent import parser as P
from agent.shop_words import KIND_OF, RIVAL_OF, RIVALS
from common.text import norm
from scripts.seed import PRODUCTS

pytestmark = pytest.mark.usefixtures("db")
BISCUITS = "Oreo nahi hai. Parle-G, Good Day aur Marie Gold hain."


@pytest.mark.parametrize("text,reply", [
    ("oreo hai kya", BISCUITS), ("ek oreo", f"{BISCUITS} Kaun sa doon?"), ("ओरियो दे दो", f"{BISCUITS} Kaun sa doon?"), ("oreo milega", BISCUITS),
    ("wai wai de do", "Wai wai nahi hai. Maggi, Yippee aur Top Ramen hain. Kaun sa doon?"),
    ("ताज महल दे दो", "Taj mahal nahi hai. Tata Tea aur Red Label hain. Kaun sa doon?"),
    ("dove sabun", "Dove nahi hai. Lux, Dettol aur Lifebuoy hain. Kaun sa doon?"),
    ("डव साबुन", "Dove nahi hai. Lux, Dettol aur Lifebuoy hain. Kaun sa doon?"),
    ("pringles", "Pringles nahi hai. Lay's, Kurkure aur Aloo Bhujia hain. Kaun sa doon?"),
])
def test_a_brand_alone(text, reply):
    async def story(engine):
        s = await engine.open_session(0, "hi")
        assert await engine.meant_for_her(s, text)
        assert (await turn(engine, s, text)).say.screen == reply and not s.bill

    run(story, P.Parser(providers=[]))


def test_choosing_after_a_brand():
    async def story(engine):
        s = await engine.open_session(0, "hi")
        await turn(engine, s, "do oreo de do")
        await turn(engine, s, "doosra")
        assert lines(s) == {GOOD_DAY: 2}

    run(story, P.Parser(providers=[]))


def test_dove_shampoo_is_shampoo():
    async def story(engine):
        s = await engine.open_session(0, "hi")
        assert "par note kar liya" in (await turn(engine, s, "dove shampoo de do")).say.screen

    run(story, P.Parser(providers=[]))


def test_no_brand_of_ours_is_in_the_list():
    ours = {w for p in PRODUCTS for w in norm(" ".join((p[0], p[1], p[9]))).split()}
    assert not [p for p in RIVAL_OF if set(p) <= ours]
    assert set(RIVALS) <= set(KIND_OF.values())


@pytest.mark.parametrize("no", ["nahi", "nahi rehne do", "nahi chahiye", "kuch nahi", "nahi bhaiya", "nahi kuch nahi chahiye", "नहीं", "नहीं चाहिए", "no", "no thanks"])
def test_a_plain_no(no):
    async def story(engine):
        s = await engine.open_session(0, "hi")
        assert (await turn(engine, s, "colgate de do")).say.screen.endswith("Aur kuch chahiye?")
        assert (await turn(engine, s, no)).say.screen in ("Theek hai ji. Kuch chahiye ho to bataiye.", "No problem. Just tell me if you need anything.")

    run(story, P.Parser(providers=[]))


def test_no_with_an_open_bill_keeps_the_bill():
    async def story(engine):
        s = await engine.open_session(0, "hi")
        await turn(engine, s, "do good day")
        assert "ab" not in (await turn(engine, s, "nahi")).say.screen.split() and lines(s) == {GOOD_DAY: 2}

    run(story, P.Parser(providers=[]))

