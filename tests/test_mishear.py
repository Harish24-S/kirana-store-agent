"""One sound of a product's spoken name is heard wrong (म for न, ग for क ...). She may find the product anyway, ask about it or
say it is not sold here, but never put something else on the bill or ask about something else."""
from collections import Counter

import pytest

from agent import parser as P
from common.db import get_conn
from tests.test_engine import MAGGI, lines, run, turn
from tests.test_smart import talk

pytestmark = pytest.mark.usefixtures("db")
RICE, BREAD = "India Gate Basmati Rice 1kg", "Modern White Bread 400g"
PAIRS = ["मन", "गक", "बप", "दत", "सश", "लर", "फप", "जच"]
SWAP = {a: [q[1 - q.index(a)] for q in PAIRS if a in q] for pair in PAIRS for a in pair}


def misheard(name):
    """Every way to hear one of its sounds wrong."""
    return [name[:i] + b + name[i + 1 :] for i, a in enumerate(name) for b in SWAP.get(a, [])]


def outcomes():
    """[(product, heard, outcome, what she said)]. Each sentence gets its own session, so nothing is remembered."""
    with get_conn() as conn:
        products = conn.execute("SELECT name, spoken_hi, stock FROM products ORDER BY id").fetchall()

    async def story(engine):
        out = []
        for p in products:
            for heard in misheard(p["spoken_hi"]):
                s = await engine.open_session(0)
                t = await turn(engine, s, f"एक {heard}")
                offered = [o["name"] for o in s.offer]
                # out of stock: its substitute is right, if she says so
                wanted = {p["name"]} | {x["to_name"] for a, x in t.shows if a == "item_swapped" and x["from_name"] == p["name"]}
                if s.bill:
                    what = "right" if set(lines(s)) <= wanted else "wrong"
                    await engine.cancel_bill(s, 0)
                elif offered:
                    what = "asked" if offered == [p["name"]] or len(offered) > 1 and p["name"] in offered else "wrong"  # a choice with it in is fine
                else:
                    what = "refused"
                out.append((p["name"], heard, what, t.say.screen))
        return out

    return run(story, P.Parser(providers=[]))


def test_one_wrong_sound_never_brings_another_product():
    found = outcomes()
    counts = Counter(what for _, _, what, _ in found)
    print(f"\n{len(found)} misheard names: " + ", ".join(f"{counts[k]} {k}" for k in ("right", "asked", "refused", "wrong")))
    for name, heard, what, said in found:
        if what != "right":
            print(f"  {what:8} {heard:22} ({name}) {said}")
    assert counts["wrong"] == 0 and counts["right"] >= 118  # "रेड रेबल चाय" must not become "Red rebal nahi hai"


# ---------- what she says and what the answer does ----------

@pytest.mark.parametrize("heard,name", [("एक नैगी", MAGGI), ("एक मैकी", MAGGI), ("एक बैगी", MAGGI), ("एक बासमती चावर", RICE), ("नैगी", MAGGI), ("नैगी दे दो", MAGGI)])
def test_asked_about(heard, name):
    async def story(engine):
        for yes, bill in (("हाँ", {name: 1}), ("haan", {name: 1}), ("दो दे दो", {name: 2}), ("nahi", None), ("नहीं", None)):
            s = await engine.open_session(0)
            t = await turn(engine, s, heard)
            assert s.bill is None and t.say.screen.endswith("chahiye?") and "nahi milta" not in t.say.screen
            assert t.say.voice == {MAGGI: "मैगी चाहिए?", RICE: "बासमती चावल चाहिए?"}[name]
            await turn(engine, s, yes)
            assert lines(s) == bill and s.offer == []

    run(story, P.Parser(providers=[]))


@pytest.mark.parametrize("word", ["घी", "गुड़", "नमक", "हल्दी", "कोलगेट", "पेप्सी", "शैम्पू"])
def test_still_refused(word):
    talk(*([(f"{one}{word}{give}", None, None), ("haan", None, None)] for one in ("", "एक ") for give in ("", " दे दो")), customer=0)

    async def story(engine):
        s = await engine.open_session(0)
        return (await turn(engine, s, f"एक {word}")).say.voice

    assert "हम नहीं रखते" in run(story, P.Parser(providers=[]))


def test_the_quantity_of_the_misheard_sentence():
    talk([("तीन नैगी", None, None), ("haan", None, {MAGGI: 3})],
         [("दो नैगी", None, None), ("teen de do", None, {MAGGI: 3})],
         [("दो किलो जीनी", None, None), ("हाँ", None, {"Sugar Loose 1kg": 2})],
         [("ek maggi dena", None, {MAGGI: 1}), ("नैगी तीन कर दो", "Maggi Noodles chahiye?", "same"), ("haan", None, {MAGGI: 3})], customer=0)


def test_the_rest_of_the_sentence_goes_on_the_bill():
    for no in ("nahi", "नहीं चाहिए"):
        talk([("दो ब्रेड और एक नैगी", "Maggi Noodles chahiye?", {BREAD: 2}), (no, "Bill abhi khula hai, kul ₹80. Kuch badalna hai ya pakka kar doon?", "same")],
             customer=0)
    talk([("दो ब्रेड और एक नैगी", "Maggi Noodles chahiye?", {BREAD: 2}), ("हाँ", "Kul ₹94, pakka kar doon?", {BREAD: 2, MAGGI: 1})],
         [("दो नैगी और एक बासमती चावर", "Maggi Noodles aur India Gate Basmati Rice chahiye?", None), ("haan", None, {MAGGI: 2, RICE: 1})],
         # any other sentence ends the question
         [("एक नैगी", None, None), ("ek bread dena", None, {BREAD: 1}), ("haan", None, None)], customer=0)


def test_a_question_and_a_replacement():
    talk([("नैगी है क्या", "Maggi Noodles chahiye?", None), ("haan", None, {MAGGI: 1})],
         [("ek yippee dena", None, {"Yippee Magic Masala Noodles 70g": 1}), ("यह नहीं, नैगी दे दो", "Maggi Noodles chahiye?", "same"), ("haan", None, {MAGGI: 1})],
         customer=0)


def test_search_products_names_it_near():
    from servers.inventory_server import search_products
    found = search_products("नैगी")
    assert found["matches"] == [] and [p["name"] for p in found["near"]] == [MAGGI]
    assert search_products("कोलगेट")["near"] == [] and "near" not in search_products("मैगी")
