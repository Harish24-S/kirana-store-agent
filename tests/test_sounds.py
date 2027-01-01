"""The speech recogniser spells Hindi its own way, and sometimes in another script. Products are then found by sound."""
import asyncio

import pytest

from agent.engine import CounterSession, Say, StoreEngine
from agent.parser import romanise, rule_parse
from common.text import norm, sound_hi, sounds_like

MAGGI = ["मॅगी", "मॅगि", "मेग्गी", "मैगि", "मघी", "మ్యాగీ", "ਮੈਗੀ", "મેગી", "ಮ್ಯಾಗಿ"]


def test_marathi_signs_and_other_scripts_are_read_as_hindi():
    assert norm("मॅगी") == norm("ਮੈਗੀ") == "मैगी"
    assert norm("દૂધ") == "दूध"


def test_sound():
    assert sound_hi("मैगी") == sound_hi("मेग्गि") == sound_hi("మ్యాగీ") == "megi"
    assert not sounds_like(sound_hi("तेल"), sound_hi("दाल"))
    assert not sounds_like(sound_hi("चा"), sound_hi("चाय"))


@pytest.mark.parametrize("word, say", [("बिस्कीट", "biscuit"), ("दुध", "doodh"), ("मॅगी", "maggi"), ("डाल", "daal")])
def test_say(word, say):
    assert romanise(word) == say


def test_verbs_are_not_items():
    turn = rule_parse("दो मॅगी डाल दो")
    assert [(i.say, i.qty) for i in turn.items] == [("maggi", 2)]


def test_marathi_numbers():
    assert rule_parse("दोन मॅगी").items[0].qty == 2


@pytest.mark.parametrize("word", MAGGI)
def test_every_spelling_of_maggi_is_maggi(word, db):
    async def talk():
        async with StoreEngine() as engine:
            s = CounterSession({"id": 1, "name": "Rohan Sharma"})
            async for _ in engine.handle(s, f"दो {word}"):
                pass
            assert s.qtys() == {1: 2}
            said = [e async for e in engine.handle(s, f"नहीं नहीं एक और {word}") if isinstance(e, Say)]
            assert s.qtys() == {1: 3} and "नहीं मिलता" not in said[-1].voice

    asyncio.run(talk())
