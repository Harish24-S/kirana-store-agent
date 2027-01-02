"""A customer's own name in a sentence: where it is, how it is written and how it is said. Only rules, never a model.

    told("mera naam Suresh hai, do maggi de do", thing)  -> Told({"name": "Suresh", "spoken": "सुरेश"}, rest="do maggi de do")
    alone("सुरेश कुमार", thing)                          -> {"name": "Suresh Kumar", "spoken": "सुरेश कुमार"}

told() finds "mera naam ...", "main ... hoon", "my name is ..." anywhere. alone() is for the answer to "Naam bata dijiye": the
sentence is nothing but the name. thing(word) is True for a word we know as something to buy, so that "mera naam Chini Lal hai"
is a name and "main maggi loonga" is not. A name is {"name": as on the screen, "spoken": in Devanagari, or None if the
first word is unknown}.
"""
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.listening import DOING  # noqa: E402
from agent.parser import (ASKING, CHATTER, CONFIRM, DECLINE, DEVANAGARI, DONE, ENGLISH, FILLER, GIVE, GREETING, NOISE, NOT, ORDINARY, QUESTION,  # noqa: E402
                          REMOVE, SET, THANKS, UNITS, WAIT, _left, _number, _only, _phrases, _tokens, _words, says_confirm)
from common.text import clean_name, norm, sound_hi  # noqa: E402

LONGEST = 3  # words in a name

# How common names are written in both scripts. A name that is not here is spelled letter by letter (from Devanagari), or
# spoken as it is typed (from Roman letters).
COMMON = {hi: name for pair in (
    "Aarti आरती,Abdul अब्दुल,Abhishek अभिषेक,Aditya आदित्य,Ajay अजय,Akash आकाश,Akhil अखिल,Alok आलोक,Aman अमन,Amit अमित,Amol अमोल,Anand आनंद,Anil अनिल,Anita अनीता,"
    "Anjali अंजलि,Ankit अंकित,Anu अनु,Arjun अर्जुन,Arun अरुण,Asha आशा,Ashok अशोक,Babita बबीता,Babu बाबू,Bharat भरत,Chandan चंदन,Chini चीनी,Deepa दीपा,Deepak दीपक,Dev देव,Dinesh दिनेश,"
    "Divya दिव्या,Farhan फरहान,Fatima फातिमा,Ganesh गणेश,Gaurav गौरव,Geeta गीता,Gopal गोपाल,Govind गोविंद,Gupta गुप्ता,Hari हरि,Harish हरीश,Imran इमरान,Iyer अय्यर,"
    "Jagdish जगदीश,Jain जैन,Jaya जया,Jyoti ज्योति,Kamal कमल,Kamla कमला,Karan करण,Kavita कविता,Khan खान,Kiran किरण,Kishan किशन,Krishna कृष्णा,Kumar कुमार,Kumari कुमारी,"
    "Lakshmi लक्ष्मी,Lal लाल,Lata लता,Madhu मधु,Mahesh महेश,Manish मनीष,Manoj मनोज,Meena मीना,Meera मीरा,Mehta मेहता,Mishra मिश्रा,Mohan मोहन,Mohammad मोहम्मद,Mukesh मुकेश,"
    "Nair नायर,Nandan नंदन,Naresh नरेश,Neeraj नीरज,Neha नेहा,Nisha निशा,Nitin नितिन,Pankaj पंकज,Patel पटेल,Patil पाटिल,Pinky पिंकी,Pooja पूजा,Prakash प्रकाश,Pramod प्रमोद,Prasad प्रसाद,"
    "Preeti प्रीति,Priya प्रिया,Radha राधा,Raghu रघु,Rahul राहुल,Raj राज,Raja राजा,Rajesh राजेश,Raju राजू,Rakesh राकेश,Ram राम,Ramesh रमेश,Rani रानी,Ravi रवि,Reddy रेड्डी,"
    "Rekha रेखा,Rita रीता,Ritu रितु,Rohan रोहन,Rohit रोहित,Roshan रोशन,Sachin सचिन,Salim सलीम,Salman सलमान,Sandeep संदीप,Sangeeta संगीता,Sanjay संजय,Santosh संतोष,Sarita सरिता,"
    "Satish सतीश,Savita सविता,Seema सीमा,Shalini शालिनी,Shankar शंकर,Sharma शर्मा,Shivam शिवम,Shyam श्याम,Singh सिंह,Sita सीता,Sneha स्नेहा,Sona सोना,Sonia सोनिया,Sonu सोनू,"
    "Subhash सुभाष,Sudha सुधा,Sunil सुनील,Sunita सुनीता,Suraj सूरज,Suresh सुरेश,Sushma सुषमा,Swati स्वाति,Uma उमा,Usha उषा,Varun वरुण,Verma वर्मा,Vijay विजय,Vikas विकास,Vikram विक्रम,"
    "Vinod विनोद,Vishal विशाल,Vivek विवेक,Yadav यादव,Yash यश,Zoya ज़ोया").split(",") for name, hi in [pair.split()]}
ROMAN_OF = {norm(hi): name for hi, name in reversed(COMMON.items())}
SPOKEN = {norm(name): hi for hi, name in COMMON.items()} | {"gita": "गीता"}
BY_SOUND = {sound_hi(hi): name for hi, name in reversed(COMMON.items())}  # "सूरेश", "ਸੁਰੇਸ਼"
# Names are written more simply than goods: राहुल is "Rahul", not "raahul"
LETTERS = dict(zip("अआइईउऊऋएऐओऔऑकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहािीुूृेैोौॉ",
                   "a a i i u u ri e ai o au o k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h "
                   "a i i u u ri e ai o au o".split()))


def _flat(phrases) -> set[str]:
    return {w for p in phrases for w in p}


# Words that are never somebody's name, unless the list above has them ("sona", "ram")
NOT_NAMES = (ORDINARY | NOISE | QUESTION | NOT | DOING | FILLER | ENGLISH | set(UNITS)
             | _flat([*CHATTER, *CONFIRM, *GREETING, *GIVE, *REMOVE, *SET, *ASKING, *DONE, *THANKS, *WAIT, *DECLINE]) | _words(
    "yaad likh likho likha likhna bhool khada khadi khush akela akeli bimar pareshan busy free late fine okay back hungry new regular student customer padosi "
    "bahar andar upar neeche yahin wahin udhar idhar khud pura poora wapas soch sochta sochti chahta chahti leti deta deti rehta rehti rahta rahti karta karti "
    "kehta kehti bolta bolti samajhta samajhti bhookha bhookhi thaka thaki tayyar taiyar driver owner malik dukandaar "
    "a an at just very too also so not done sure sorry ready with without looking making going coming here there vegetarian allergic "
    "याद लिख लिखो लिखा भूल खड़ा खड़ी खुश अकेला अकेली बीमार परेशान बिजी फ्री लेट नया पड़ोसी बाहर अंदर ऊपर नीचे यहीं वहीं उधर इधर खुद पूरा वापस सोच सोचता "
    "चाहता चाहती लेती देता देती रहता रहती करता करती कहता कहती बोलता बोलती समझता भूखा भूखी थका थकी तैयार मालिक")) - set(ROMAN_OF) - set(SPOKEN)
NOT_EVEN_TOLD = QUESTION | NOT | _words("bataun bataoon bataunga bataungi batana बताऊं बताऊंगा बताऊंगी बताना yaad pata maloom likh likho likha bhool same wahi yeh ye wo woh uska iska aapka tumhara याद पता मालूम लिख लिखो लिखा भूल वही यह ये वो वह उसका आपका")
# "mera naam", "main": what comes before a name
NAME_IS = _phrases("mera naam,mera nam,mera name,hamara naam,my name is,my names,my name s,my name,मेरा नाम,मेरा नेम,हमारा नाम,माय नेम इज़,माई नेम इज़,माय नेम,माई नेम")
I_AM = _phrases("main,mai,me,i am,i m,im,मैं,मै,आई एम,आय एम,आई ऍम")
INITIAL = re.compile(r"[^\W\d_]\.")  # "S."
BARE_NAME = _phrases("naam,name is,name,नाम,नेम इज़,नेम")  # only at the start: "biscuit ka naam" is not the customer's
IS = _words("hai hain h hoon hu hun hoo है हैं हूँ हूं हू")
SPEAKING = _phrases("bol raha,bol rahi,speaking,here,बोल रहा,बोल रही,स्पीकिंग")
POLITE = _words("ji bhai bhaiya bhaiyya didi sahab saab जी भाई भैया दीदी साहब साब")
JOIN = _words("aur and और")
FUTURE = re.compile("(unga|ungi|oonga|oongi|enge|ing|ूंगा|ूंगी|ेंगे|ऊंगा|ऊंगी)$")
ABOUT = _phrases("naam,name,mera,meri,my,it s,it is,its,likho,likh lo,likh do,likh dijiye,bolo,नाम,नेम,मेरा,लिखो,लिख लो,लिख दो,लिख दीजिए")

SAVE_IT = _phrases("likhna,likhiye,likh lijiye,save kar lo,save kar do,save karo,yaad rakhna,yaad rakho,note kar lo,note karo,bhi,ji,लिखना,लिखिए,लिख लीजिए,सेव कर लो,सेव कर दो,सेव करो,"
                   "याद रखना,याद रखो,नोट कर लो,नोट करो,भी,जी")

YES = [*CONFIRM, *_phrases("ji haan,haanji,sahi hai,sahi,bilkul sahi,bilkul,correct,right,that s right,that s me,wahi hoon,wahi,main wahi hoon,main hi hoon,save,save kar do,"
                           "जी हाँ,हाँजी,सही है,सही,बिल्कुल सही,बिल्कुल,बिलकुल,करेक्ट,राइट,वही हूँ,वही,मैं वही हूँ,मैं ही हूँ,सेव,सेव कर दो")]
NO = [*DECLINE, *_phrases("galat hai,galat,sahi nahi hai,sahi nahi,nahi hoon,main nahi hoon,main wo nahi hoon,main woh nahi hoon,wo nahi hoon,koi aur hoon,koi aur,not me,wrong,that s wrong,"
                          "no thanks,no thank you,naam nahi bataunga,naam nahi bataungi,naam nahi batana,nahi batana,nahi bataunga,nahi bataungi,zaroorat nahi hai,zaroorat nahi,"
                          "गलत है,गलत,सही नहीं है,सही नहीं,नहीं हूँ,मैं नहीं हूँ,मैं वो नहीं हूँ,वो नहीं हूँ,कोई और हूँ,कोई और,नो थैंक्स,नाम नहीं बताऊँगा,नाम नहीं बताऊँगी,नाम नहीं बताना,"
                          "नहीं बताना,नहीं बताऊँगा,नहीं बताऊँगी,ज़रूरत नहीं है,ज़रूरत नहीं")]
NO.sort(key=len, reverse=True)
YES.sort(key=len, reverse=True)


@dataclass(frozen=True)
class Told:
    name: dict
    rest: str  # the other words of the sentence, "" if they say nothing


@dataclass(frozen=True)
class _Word:
    key: str  # normalised
    raw: str


def says_yes(text: str) -> bool:
    tokens = _tokens(text)
    return _only(tokens, YES) or bool(tokens) and all(w in ("ji", "जी") for w in tokens)


def says_no(text: str) -> bool:
    return _only(_tokens(text), NO, [*CHATTER, *THANKS])


def plain_yes(text: str) -> bool:
    """"haan", "theek hai", but not "confirm kar do"."""
    return _only(_tokens(text), CONFIRM) and not says_confirm(text)


def _split(text: str) -> list[_Word]:
    """Words with their own spelling; "|" where a sentence ends or a comma stands. "S. Kumar" stays two words."""
    out = []
    text = re.sub(r"['’]", "", text)
    for raw in re.sub(r"([,;:।?!\n])", r" \1 ", re.sub(r"[^\w\s.,;:।?!\u0900-\u0dff\u200c\u200d]|_", " ", text)).split():
        if raw in ",;:।?!":
            out.append(_Word("|", raw))
            continue
        ends = raw.endswith(".") and "." not in raw[:-1] and len(raw) > 3
        raw = raw.rstrip(".") if ends else raw
        if key := norm(raw).replace(" ", ""):
            out.append(_Word(key, raw))
        if ends:
            out.append(_Word("|", "."))
    return out


def _at(words: list[_Word], i: int, phrases: list[list[str]]) -> int:
    """How many words of a phrase stand at i; 0 = none."""
    return next((len(p) for p in phrases if [w.key for w in words[i : i + len(p)]] == p), 0)


def written(words: list[str]) -> dict | None:
    """The name for the screen and for the voice, from the customer's own spelling."""
    screen, spoken = [], []
    for w in words:
        key = norm(w)
        hindi = DEVANAGARI.search(key)
        if hindi:
            screen.append(ROMAN_OF.get(key) or BY_SOUND.get(sound_hi(key)) or _roman(key))
            spoken.append(key)
        else:
            screen.append(w)
            spoken.append(SPOKEN.get(key))
    name = clean_name(" ".join(screen))
    return {"name": name, "spoken": " ".join(h or s for h, s in zip(spoken, screen)) if spoken[0] else None} if name else None


def typed(name: str) -> dict | None:
    """A name from the field on the page: kept as it was typed. None if it is not a name."""
    name = clean_name(name)
    return name and {"name": name, "spoken": (written(name.split()) or {}).get("spoken")}


def _roman(word: str) -> str:
    out = []
    for i, c in enumerate(word):
        nxt = word[i + 1 : i + 2]
        out.append("n" if c == "\u0902" else LETTERS.get(c, ""))
        if "क" <= c <= "ह" and nxt and (nxt == "\u0902" or "क" <= nxt <= "ह" or "अ" <= nxt <= "औ"):
            out.append("a")
    return "".join(out).capitalize()


def told(text: str, thing: Callable[[str], bool]) -> Told | None:
    """The name if the customer says it is theirs, and the rest of the sentence. None = no name."""
    words = _split(text)
    start = next((i for i, w in enumerate(words) if w.key not in FILLER and w.key != "|" and not _at(words, i, GREETING)), 0)
    for i in range(len(words)):
        n, sure = _at(words, i, NAME_IS), True
        if not n and i == start:
            n = _at(words, i, BARE_NAME)
        if not n:
            n, sure = _at(words, i, I_AM), False
        if n and (found := _name_from(words, i + n, sure, thing, needs_is=words[i].key == "me")):
            name, end = found
            before, after = words[:i], words[end:]
            return Told(name, _rest([*before, _Word("|", ","), *after] if before and after else before or after))
    return None


def _name_from(words: list[_Word], at: int, sure: bool, thing, needs_is: bool) -> tuple[dict, int] | None:
    """The name that starts here, and where the sentence goes on. sure = after "mera naam", not only after "main"."""
    no_name = NOT_EVEN_TOLD if sure else NOT_NAMES

    def fine(w: _Word) -> bool:
        return (w.key not in no_name or INITIAL.fullmatch(w.raw)) and w.key != "|" and (_number(w.key) is None) and not any(c.isdigit() for c in w.raw)

    if sure and at < len(words) and words[at].key in IS:  # "mera naam hai Suresh"
        at += 1
    end = next((i for i in range(at, min(at + LONGEST + 3, len(words))) if words[i].key in IS or _at(words, i, SPEAKING)), None)
    if end is not None:
        name = [w for w in words[at:end] if w.key not in POLITE]
        if 1 <= len(name) <= LONGEST and all(fine(w) for w in name) and (sure or not all(thing(w.key) for w in name)) and (out := written([w.raw for w in name])):
            end += _at(words, end, SPEAKING)
            return out, end + (end < len(words) and words[end].key in IS)
    if needs_is:  # "me" is an English word too
        return None
    name, i = [], at
    while i < len(words) and len(name) < (LONGEST if sure else 2):
        w = words[i]
        if w.key in POLITE and name:
            i += 1
            continue
        if not fine(w) or w.key in JOIN or w.key in NOT_NAMES or name and thing(w.key) or not sure and (thing(w.key) or FUTURE.search(w.key)):
            break
        name.append(w)
        i += 1
    after = words[i] if i < len(words) else None
    if not name or not sure and after and not (after.key in JOIN or after.key == "|" or _number(after.key) is not None or after.key in POLITE or thing(after.key)):
        return None  # "main abhi socha nahi": the sentence goes on with something else
    while i < len(words) and words[i].key in POLITE:
        i += 1
    out = written([w.raw for w in name])
    return (out, i) if out else None


def _rest(words: list[_Word]) -> str:
    """The other words, or "" if they are only a greeting or filler. A "haan" stays: it may confirm the bill."""
    text = " ".join(w.raw for w in words).strip(" ,;:।?!.")
    return text if _left(_tokens(text), CHATTER, GREETING, _phrases("aur,and,और")) else ""


def alone(text: str, thing: Callable[[str], bool]) -> tuple[dict, bool] | None:
    """The sentence is only a name: (name, True if one of its words is also something to buy). None = it says something else."""
    words, name, i = _split(text), [], 0
    while i < len(words):
        if n := _at(words, i, ABOUT) or _at(words, i, [["haan"], ["हां"]]):
            i += n
            continue
        w = words[i]
        i += 1
        if w.key == "|" or w.key in POLITE or w.key in IS:
            continue
        if INITIAL.fullmatch(w.raw):
            name.append(w)
            continue
        if w.key in NOT_NAMES or w.key in NOT_EVEN_TOLD or FUTURE.search(w.key) or _number(w.key) is not None or any(c.isdigit() for c in w.raw):
            return None
        name.append(w)
    goods = [thing(w.key) for w in name]
    if not 1 <= len(name) <= LONGEST or all(goods):
        return None
    out = written([w.raw for w in name])
    return (out, any(goods)) if out else None


def is_common(word: str) -> bool:
    return norm(word) in ROMAN_OF or norm(word) in SPOKEN


def about_the_name(text: str) -> bool:
    """"naam likh lo", "mera naam bhi likh do": there is no name in it yet."""
    tokens = _tokens(text)
    return any(w in ("naam", "नाम") for w in tokens) and _only(tokens, [*ABOUT, *SAVE_IT], [*CHATTER, *GIVE])


def corrected(text: str, thing: Callable[[str], bool]) -> dict | None:
    """"nahi, Ramesh", "Suresh nahi Ramesh": the name after the last "nahi"."""
    words = _split(text)
    last = max((i for i, w in enumerate(words) if w.key in NOT), default=None)
    found = alone(" ".join(w.raw for w in words[last + 1 :]), thing) if last is not None else None
    return found[0] if found else None


def same(a: dict, b: dict) -> bool:
    return norm(a["name"]) == norm(b["name"])
