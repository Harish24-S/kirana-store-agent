"""Spoken replies: words only, in the right script. Captions: digits and ₹."""
import re
import string

import pytest

from agent import phrases as ph
from agent.phrases import N, Name, P, Heard, Rs, compose, number_words

NOT_SPOKEN = re.compile(r"[0-9\u0966-\u096f₹()\[\]{}\U0001f000-\U0001ffff\u2600-\u27bf]")
LATIN = re.compile("[A-Za-z]")
DEVANAGARI = re.compile("[\u0900-\u097f]")
AMUL = {"name": "Amul Taaza Milk 500ml", "spoken_hi": "अमूल दूध"}
MOTHER = {"name": "Mother Dairy Toned Milk 500ml", "spoken_hi": "मदर डेयरी दूध"}
VALUES = {"a": P(AMUL), "b": P(MOTHER), "n": N(5), "size": N(500, "ml"), "total": Rs(1285), "price": Rs(27),
          "w": ph.Wali({"category": "noodles"}), "items": ph.Names([AMUL, MOTHER]), "called": ph.Names([AMUL, MOTHER], called=True), "one": ph.Called(MOTHER),
          "many": ph.Words([Heard("pepsi", "पेप्सी"), Heard("shampoo", "शैंपू")]), "kinds": ph.Kinds(["milk", "bread", "biscuit"]),
          "name": Name({"name": "Rohan Sharma", "spoken_hi": "रोहन"}), "last": ph.Names([MOTHER, AMUL], called=True),
          "bills": ph.Count(12, "bills"), "things": ph.Count(6, "things"), "messages": ph.Count(2, "messages"), "times": ph.Count(9, "times"),
          "customers": ph.Count(2, "customers"), "sold": ph.Sold(AMUL), "s": Heard("Gupta", "गुप्ता"),
          "people": ph.People([{"name": "Vikram Singh", "spoken_hi": "विक्रम"}, {"name": "Neha Gupta", "spoken_hi": "नेहा"}])}


def values_for(template):
    return {f: VALUES[f] for _, f, _, _ in string.Formatter().parse(template[0]) if f}


def every_reply(lang):
    for k, t in ph.NOTES.items():
        yield compose(lang, [(k, values_for(t))], "anything_else")
    for k, t in ph.ENDINGS.items():
        yield compose(lang, [], (k, values_for(t)))


def test_hindi_voice_is_devanagari_words_only():
    for say in every_reply("hi"):
        assert not NOT_SPOKEN.search(say.voice) and not LATIN.search(say.voice), say.voice
        assert DEVANAGARI.search(say.voice) and not DEVANAGARI.search(say.screen), say


@pytest.mark.parametrize("lang,script", [("en", "deva"), ("hi", "roman")])
def test_english_and_roman_voice(monkeypatch, lang, script):
    monkeypatch.setenv("VOICE_SCRIPT", script)
    for say in every_reply(lang):
        assert not NOT_SPOKEN.search(say.voice) and not DEVANAGARI.search(say.voice + say.screen), say


def test_every_seeded_product_can_be_spoken(db):
    from servers.inventory_server import list_products

    products = list_products()["products"]
    assert len(products) == 34
    for p in products:
        for script in ("deva", "roman", "en"):
            v = P(p).voice(script)
            assert v and not NOT_SPOKEN.search(v), v
        assert not LATIN.search(P(p).voice("deva"))


def test_a_brand_without_a_hindi_name_keeps_its_letters():
    voice = compose("hi", [("no_stock", {"a": P({"name": "Coke Zero 750ml (Can)", "spoken_hi": None})})], "anything_else").voice
    assert voice == "Coke Zero खत्म है। और कुछ चाहिए?"


def test_an_unknown_word_with_digits_is_spoken_as_words():
    assert Heard("7up", "7up").voice("deva") == "सात up"


def test_demo_reply():
    say = compose("hi", [("swap", {"a": P(AMUL), "b": P(MOTHER)})], ("total_ask", {"total": Rs(85)}))
    assert say.voice == "अमूल दूध खत्म है, मदर डेयरी दूध डाल दिया। कुल पचासी रुपये, पक्का कर दूँ?"
    assert say.screen == "Amul Taaza Milk khatam hai, Mother Dairy Toned Milk daal diya. Kul ₹85, pakka kar doon?"


def test_voice_is_at_most_two_sentences_and_the_caption_has_everything():
    for lang in ("hi", "en"):
        for say in every_reply(lang):
            assert len(re.findall(r"[।.?!](?:\s|$)", say.voice)) <= 2, say.voice
    notes = [("no_stock", {"a": P({"name": n, "spoken_hi": None})}) for n in ("One A", "Two B", "Three C", "Four D")]
    say = compose("en", notes, "anything_else")
    assert "Four D" in say.screen and "Four D" not in say.voice and "on the screen" in say.voice


@pytest.mark.parametrize("n,deva,roman,en", [
    (0, "शून्य", "shunya", "zero"), (29, "उनतीस", "untees", "twenty-nine"), (39, "उनतालीस", "untaalees", "thirty-nine"),
    (49, "उनचास", "unchaas", "forty-nine"), (59, "उनसठ", "unsath", "fifty-nine"), (69, "उनहत्तर", "unhattar", "sixty-nine"),
    (79, "उनासी", "unaasi", "seventy-nine"), (85, "पचासी", "pachaasi", "eighty-five"), (89, "नवासी", "navaasi", "eighty-nine"),
    (99, "निन्यानवे", "ninyaanve", "ninety-nine"), (100, "एक सौ", "ek sau", "one hundred"),
    (105, "एक सौ पाँच", "ek sau paanch", "one hundred five"), (2000, "दो हज़ार", "do hazaar", "two thousand"),
    (12345, "बारह हज़ार तीन सौ पैंतालीस", "baarah hazaar teen sau paintaalees", "twelve thousand three hundred forty-five"),
    (250000, "दो लाख पचास हज़ार", "do laakh pachaas hazaar", "two lakh fifty thousand"),
])
def test_numbers(n, deva, roman, en):
    assert (number_words(n), number_words(n, "roman"), number_words(n, "en")) == (deva, roman, en)


def test_the_agent_is_a_woman():
    """Ananya's voice: no masculine form where she speaks about herself."""
    for say in every_reply("hi"):
        assert not re.search(r"(रहा|सकता|करता|गया) हूँ|\b(raha|sakta|karta|gaya) hoon\b", say.voice + say.screen), say
    assert "रही हूँ" in ph.LATE["hi"]


def test_number_tables_have_no_repeats():
    assert len(set(ph.HI)) == len(set(ph.RO)) == 100


def test_rupees():
    assert Rs(85).voice("deva") == "पचासी रुपये" and Rs(1).voice("deva") == "एक रुपया" and Rs(85).screen() == "₹85"


def test_short_names():
    assert ph.short_name("Maggi 2-Minute Noodles 70g") == "Maggi Noodles"
    assert ph.short_name("Farm Eggs (6 pcs)") == "Farm Eggs" and ph.short_name("Parle-G Biscuits 80g") == "Parle-G Biscuits"
