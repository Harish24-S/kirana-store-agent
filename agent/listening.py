"""Is a sentence meant for her? The microphone stays open during an order, so a call hears the whole shop.

    judge("बिल भेज दो उसको")    -> False
    judge("कितना हुआ")          -> True
    judge("चाय पी के आते हैं")   -> Look: ask the product search first (StoreEngine.meant_for_her does)

Meant for her: a product we sell, or one that sounds like it; a change to the bill or a question about it; a greeting, a closing
word or a refusal; something we do not sell with an order word ("pepsi milega"). Everything else is ignored. Only rules, and only
for voice: a typed sentence always gets an answer. In doubt the answer is yes.
"""
from dataclasses import dataclass

from agent.parser import (ALL_ITEM_WORDS, ASKING, CHATTER, CONFIRM, DECLINE, GIVE, HAI, HOW_MUCH, NOISE, NOT, ORDINARY, PAV, REMOVE, SET, SHOW_ME,
                          THIS_ONE, TOTAL, UNITS, WAIT, WILL_GET, WITH_THIS, Turn, _has, _left, _number, _phrases, _take, _tokens, _words,
                          quick_parse, romanise, rule_parse, spoken_word)
from agent.shop_words import ABSENT, RIVAL_OF, find_absent

# With one of these even something that is not sold here gets an answer
ORDER_WORDS = [*WILL_GET, *_phrases(
    "de do,dedo,de dijiye,de dena,dena,dijiye,chahiye,give me,i want,i need,i would like,get me,can i have,can i get,can you give me,"
    "hai kya,hain kya,mil sakta hai,mil sakti hai,milta hai,milti hai,milte hain,rakhte ho,rakhte hain,rakhti ho,available,"
    "do you have,do you sell,do you keep,have you got,"
    "दे दो,दे दीजिए,दे देना,देना,दीजिए,चाहिए,है क्या,हैं क्या,मिल सकता है,मिल सकती है,मिलता है,मिलती है,मिलते हैं,रखते हो,रखते हैं,रखती हो,"
    "अवेलेबल,डू यू हैव,दो यू हैव,डू यू सेल")]
# What people do, and who they do it with. Such a word makes a product without an order word small talk ("chai pee ke aate hain"),
# and is never the name of something to buy ("jaane do")
DOING = _words(
    "pi pee peene peena piyo piye peeke peekar piya pi kha khaa khane khana khaya khao khake khaakar khayenge aa aao aana aate aati aata aaya aayi aaye aaja "
    "aajao aayega aayegi aayenge ja jaa jao jaana jaane jana jane jaate jaati jaata jata jate jati jayenge jaunga jaungi gaya gayi gaye chal chalo chalna chalte "
    "chalen chalenge chala chali baith baitho baithna uth utho so sona soja khel khelna dekh dekha dekhna dekhte sun suna bhej bhejo bhejna bheja "
    "likh padh padhai bula bulao bulana mil mila milna milte milenge bata batana pakdo pakad rakh rakho rakha rakhna le lekar karke kiya kiye usne isne unhone minute minutes "
    "ladka ladki bachcha bachche bacche bete beta beti mummy mammi mummi mammy papa uncle aunty chacha chachi dada dadi nana nani madam sir "
    "go come going coming leave went gone eat eating ate drink drinking drank sit wait call called calling talk send sent mom dad "
    "पी पीने पीना पियो पिए पीके पीकर पिया खा खाने खाना खाया खाओ खाके खाकर खाएंगे आ आओ आना आते आती आता आया आई आए आजा आजाओ आएगा आएगी आएंगे आऊँगा "
    "जा जाओ जाना जाने जाते जाती जाता जाएंगे जाऊँगा जाऊँगी गया गई गए चल चलो चलना चलने चलते चलें चलेंगे चला चली बैठ बैठो बैठना उठ उठो सो सोना सोने खेल खेलना खेलने "
    "देख देखा देखना देखते सुन सुना भेज भेजो भेजना भेजा लिख पढ़ पढ़ाई बुला बुलाओ बुलाना मिल मिला मिलना मिलते मिलेंगे बता बताना पकड़ो पकड़ रख रखो रखा रखना लेकर करके किया किए उसने इसने उन्होंने "
    "लड़का लड़की बच्चा बच्चे बेटे बेटा बेटी मम्मी पापा अंकल आंटी चाचा चाची दादा दादी नाना नानी मैडम सर")
BRANDS = {w for p in RIVAL_OF for w in p}  # "oreo", "wai wai": not sold here, and still meant for her
SOMETHING_ELSE = _phrases("kuch aur,something else,कुछ और")


@dataclass(frozen=True)
class Look:
    """The answer depends on whether one of `products` is sold here."""
    products: list[str]
    misheard: list[str]  # those of them that also count if they only sound close to a product
    if_sold: bool
    if_not_sold: bool


def judge(text: str, bill_items: list[str] = ()) -> bool | Look:
    tokens = _tokens(text)
    if not tokens:
        return False
    turn = quick_parse(text, bill_items)
    if turn and turn.intent == "wait":
        return _has(tokens, SOMETHING_ELSE)  # "ruko" wants her quiet, and may be for somebody else
    if turn and turn.intent == "other":  # only small words
        quiet = _has(tokens, WAIT)
        return _has(tokens, TOTAL) or not quiet and (_has(tokens, DECLINE) or _has(tokens, CONFIRM))
    turn = turn or rule_parse(text, bill_items)
    if turn.intent in ("confirm", "cancel", "done", "repeat", "greeting", "discount", "pay", "recall", "price", "store", "list", "need"):
        return True
    if _has(tokens, TOTAL) and len(_content(tokens)) <= 1:
        return True
    if turn.items and all(not i.say for i in turn.items) or turn.intent == "another" and not turn.items:
        return True  # "do kar do", "mera usual de do", "koi aur dikhao"
    return _look(text, tokens, turn)


def _content(tokens: list[str]) -> list[str]:
    """The words that could be a product or are what the sentence is about."""
    return [w for w in _left(tokens, TOTAL, CHATTER, WITH_THIS, THIS_ONE, REMOVE, GIVE, SET, SHOW_ME, CONFIRM, ASKING)
            if w not in NOT and w not in UNITS and (_number(w) is None or w in PAV)]


def _look(text: str, tokens: list[str], turn: Turn) -> bool | Look:
    words = _content(tokens)
    if not words or _has(tokens, SOMETHING_ELSE):  # "nahi rehne do", "nahi nahi teen", "kuch aur chahiye"
        return True
    absent = find_absent([romanise(w) for w in words], words)
    phrase = set(words[absent[0] : absent[1]]) if absent and absent[1] - absent[0] > 1 else set()  # the "drink" of "cold drink" is nothing anybody does
    things = [w for w in words if w in phrase or w not in ORDINARY and w not in DOING]
    names = [n for i in turn.items if i.say and not any(w in DOING_ROMAN for w in i.say.split()) for n in (i.say, spoken_word(i.say, text))]
    if not names and not things:
        return False
    ordered = _has(tokens, ORDER_WORDS)
    counted = any(_number(w) is not None for w in _take(tokens, [*GIVE, *SET, *REMOVE])[0] if w not in ("a", "an"))
    signal = ordered or counted or any(_has(tokens, p) for p in (GIVE, SET, REMOVE, HOW_MUCH, ASKING, SHOW_ME)) or any(w in NOT for w in tokens)
    story = any(w in DOING and w not in phrase for w in words)  # somebody does something
    brand = bool(things) and all(romanise(w) in BRANDS for w in things)
    grocery = brand or bool(things) and all(
        romanise(w) in ALL_ITEM_WORDS or w in phrase or ABSENT.get((w,), " ")[0] == "grocery" for w in things)  # "do pepsi", "pepsi dikhao"
    nameable = 1 <= len(things) <= 3 and not story
    return Look(list(dict.fromkeys([*names, *things])), [] if story else names, if_sold=signal or not story,
                if_not_sold=nameable and (ordered or grocery and (signal or tokens[-1] in HAI) or brand and len(things) == len(tokens)))


DOING_ROMAN = {romanise(w) for w in DOING}
