"""Text matching shared by the servers: one normaliser for Roman and Devanagari, one rule for "close enough"."""
import re
import unicodedata

from rapidfuzz import fuzz

NUKTA = "\u093c"
DROP = str.maketrans({NUKTA: None, "\u200c": None, "\u200d": None, "\u0901": "\u0902", "\u0945": "\u0947"})  # chandrabindu -> anusvara, मॅ -> मे
# The speech recogniser sometimes writes Hindi in Gurmukhi letters ("ਦੋ ਮੈਗੀ"). Both blocks have the same layout.
GURMUKHI = {c: c - 0x100 for c in range(0x0A01, 0x0A70)} | {0x0A3C: None, 0x0A70: 0x0902, 0x0A71: None}
HALF_NASAL = re.compile("[ङञणन]\u094d(?=[क-ध])|म\u094d(?=[प-भ])")  # अण्डे / अन्डे -> अंडे


def norm(s: str | None) -> str:
    """Lowercase words separated by single spaces. Spelling variants of the same Hindi word come out equal
    (nukta, chandrabindu/anusvara, half nasals, Gurmukhi letters). rapidfuzz's default_process would delete Hindi vowel signs."""
    s = unicodedata.normalize("NFD", (s or "").lower()).translate(GURMUKHI).translate(DROP)
    s = unicodedata.normalize("NFC", HALF_NASAL.sub("\u0902", s))
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in s).split())


def closeness(a: str, b: str) -> float:
    """0-100 typo-tolerant similarity of two normalised words, 0 if they are not close enough to be the same word.
    Under 5 letters one wrong letter makes another word (surf/sugar, pen/ramen), so those must be near-exact."""
    score = fuzz.ratio(a, b)
    return score if score >= (86 if min(len(a), len(b)) < 5 else 80) else 0.0


SOUNDS = [(re.compile(a), b) for a, b in [
    ("ch", "C"), ("sh", "s"), ("ph", "f"), ("h", ""), ("[ckq]+", "k"), ("w", "v"), ("z", "j"), ("x", "ks"),  # aspirates: महगी = मागी
    ("ie$|ee|y", "i"), ("oo", "u"), ("[ae]+i(?=.)|[ae]+", "a"), ("o", "u"), (r"(.)\1+", r"\1")]]


def sound(word: str) -> str:
    """A rough key for how a Roman word sounds: maggi, maggie, megee and mahagee are all "magi"."""
    for pattern, to in SOUNDS:
        word = pattern.sub(to, word)
    return word
