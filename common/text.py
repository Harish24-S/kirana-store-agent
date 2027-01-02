"""Text matching shared by the servers: one normaliser for Roman and Devanagari, one rule for "close enough"."""
import re
import unicodedata

from rapidfuzz import fuzz

NUKTA = "\u093c"
DROP = str.maketrans({NUKTA: None, "\u200c": None, "\u200d": None, "\u0901": "\u0902"})  # chandrabindu -> anusvara
# The speech recogniser sometimes writes Hindi with the letters of another Indian language ("ਦੋ ਮੈਗੀ", "దో మ్యాగీ").
# Unicode gives these blocks the same layout, so a fixed offset turns them into Devanagari.
OTHER_SCRIPTS = {base + i: 0x0900 + i for base in (0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00)
                 for i in range(1, 0x70)} | {0x0A3C: None, 0x0A70: 0x0902, 0x0A71: None}
# Marathi and short-vowel signs for sounds that Hindi writes differently: मॅगी -> मैगी
MARATHI = str.maketrans({"ॅ": "ै", "ऍ": "ऐ", "ॲ": "ऐ", "ॆ": "े", "ऎ": "ए", "ॊ": "ो", "ऒ": "ओ", "ळ": "ल", "ऱ": "र", "ऩ": "न"})
HALF_NASAL = re.compile("[ङञणन]\u094d(?=[क-ध])|म\u094d(?=[प-भ])")  # अण्डे / अन्डे -> अंडे


def norm(s: str | None) -> str:
    """Lowercase words separated by single spaces. Spelling variants of the same Hindi word come out equal
    (nukta, chandrabindu/anusvara, half nasals, Marathi signs, letters of other Indian scripts).
    rapidfuzz's default_process would delete Hindi vowel signs."""
    s = unicodedata.normalize("NFC", (s or "").lower()).translate(OTHER_SCRIPTS)  # first: some scripts split their vowel signs
    s = unicodedata.normalize("NFD", s).translate(DROP)
    s = unicodedata.normalize("NFC", HALF_NASAL.sub("\u0902", s)).translate(MARATHI)
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in s).split())


def closeness(a: str, b: str) -> float:
    """0-100 typo-tolerant similarity of two normalised words, 0 if they are not close enough to be the same word.
    Under 5 letters one wrong letter makes another word (surf/sugar, pen/ramen), so those must be near-exact."""
    score = fuzz.ratio(a, b)
    return score if score >= (86 if min(len(a), len(b)) < 5 else 80) else 0.0


def clean_name(name: str | None) -> str | None:
    """A customer's name as it is stored, or None if it is not one: letters of any script, spaces and dots, 2 to 24 characters.
    "suresh  kumar" -> "Suresh Kumar". Joiners, which some scripts can have between letters, are left out."""
    name = unicodedata.normalize("NFC", (name or "").replace("\u200c", "").replace("\u200d", ""))
    name = " ".join(name.split())
    if not 2 <= len(name) <= 24 or not name[0].isalpha() or any(unicodedata.category(c)[0] not in "LM" and c not in " ." for c in name):
        return None
    return " ".join(w[0].upper() + (w[1:].lower() if w.isupper() and len(w) > 3 and "." not in w else w[1:]) for w in name.split())


SOUNDS = [(re.compile(a), b) for a, b in [
    ("ch", "C"), ("sh", "s"), ("ph", "f"), ("h", ""), ("[ckq]+", "k"), ("w", "v"), ("z", "j"), ("x", "ks"),  # aspirates: महगी = मागी
    ("ie$|ee|y", "i"), ("oo", "u"), ("[ae]+i(?=.)|[ae]+", "a"), ("o", "u"), (r"(.)\1+", r"\1")]]


def sound(word: str) -> str:
    """A rough key for how a Roman word sounds: maggi, maggie, megee and mahagee are all "magi"."""
    for pattern, to in SOUNDS:
        word = pattern.sub(to, word)
    return word


SOUNDS_HI = {c: k for k, cs in {
    "k": "कख", "g": "गघ", "n": "ङञणनं", "c": "चछ", "j": "जझय", "t": "टठतथ", "d": "डढदध", "p": "पफ", "b": "बभव", "m": "म",
    "r": "र", "l": "ल", "s": "शषस", "h": "ह", "a": "आा", "i": "इईिी", "u": "उऊुू", "e": "एऐेै", "o": "ओऔऑोौॉ"}.items() for c in cs}


def sound_hi(s: str) -> str:
    """The same for Devanagari text: long and short vowels, aspirated, retroflex and doubled consonants are equal and word
    breaks are gone. मैगी, मेग्गि and మ్యాగీ are all "megi". Only for words that no spelling matches."""
    return re.sub(r"(.)\1+", r"\1", "".join(SOUNDS_HI.get(c, "") for c in norm(s).replace("\u094d\u092f\u093e", "\u0948")))  # म्यागी -> मैगी


SIMILAR = {frozenset(pair) for pair in ("mn", "mb", "gk", "bp", "dt", "lr", "jc")}  # sounds that are easily heard for each other


def one_slip(a: str, b: str) -> bool:
    """True if two sound_hi keys differ in exactly one sound, and that one is similar: नैगी, मैकी and बैगी against मैगी."""
    other = [frozenset(pair) for pair in zip(a, b) if pair[0] != pair[1]]
    return len(a) == len(b) >= 3 and len(other) == 1 and other[0] in SIMILAR


def sounds_like(a: str, b: str) -> bool:
    """Same sound, or one small slip in a long word. Two or fewer sounds (चाय, तेल) say too little, so those never match."""
    if min(len(a), len(b)) < 3:
        return False
    return a == b or (min(len(a), len(b)) >= 5 and fuzz.ratio(a, b) >= 88)
