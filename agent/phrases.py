"""Everything the agent says, as templates. No LLM writes a reply.

    compose("hi", [("swap", {"a": P(amul), "b": P(mother_dairy)})], ("total_ask", {"total": Rs(85)}))
    -> Say(voice="अमूल दूध खत्म है, मदर डेयरी दूध डाल दिया। कुल पचासी रुपये, पक्का कर दूँ?",
           screen="Amul Taaza Milk khatam hai, Mother Dairy Toned Milk daal diya. Kul ₹85, pakka kar doon?")

`voice` is spoken: Devanagari, numbers as words, no ₹, digits, emoji or brackets. `screen` is the caption: Roman
Hinglish (or English) with digits and ₹. Env VOICE_SCRIPT=roman speaks Hinglish instead, to compare by ear.
"""
import os
import re
from dataclasses import dataclass, field

# ---------- numbers ----------

HI = ("शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
      "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस "
      "चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
      "साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी "
      "अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे").split()
RO = ("shunya ek do teen chaar paanch chhah saat aath nau das gyaarah baarah terah chaudah pandrah solah satrah athaarah unnees "
      "bees ikkees baees teees chaubees pachchees chhabbees sattaees atthaees untees tees ikattees battees taintees chauntees paintees chhattees saintees adtees untaalees "
      "chaalees iktaalees bayaalees taintaalees chauvaalees paintaalees chhiyaalees saintaalees adtaalees unchaas pachaas ikyaavan baavan tirpan chauvan pachpan chhappan sattaavan atthaavan unsath "
      "saath iksath baasath tirsath chaunsath painsath chhiyaasath sadsath adsath unhattar sattar ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athhattar unaasi "
      "assi ikyaasi bayaasi tiraasi chauraasi pachaasi chhiyaasi sattaasi atthaasi navaasi nabbe ikyaanve baanve tiraanve chauraanve pachaanve chhiyaanve sattaanve atthaanve ninyaanve").split()
EN_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
           "eighteen nineteen").split()
EN_TENS = ["", "", *"twenty thirty forty fifty sixty seventy eighty ninety".split()]
assert len(HI) == len(RO) == 100


def _en(n: int) -> str:
    return EN_ONES[n] if n < 20 else EN_TENS[n // 10] + (f"-{EN_ONES[n % 10]}" if n % 10 else "")


def number_words(n: int, script: str = "deva") -> str:
    """Whole numbers up to 99,99,999 in words. script: deva | roman | en."""
    small = {"deva": HI.__getitem__, "roman": RO.__getitem__, "en": _en}[script]
    hundred, thousand, lakh = {"deva": ("सौ", "हज़ार", "लाख"), "roman": ("sau", "hazaar", "laakh"),
                               "en": ("hundred", "thousand", "lakh")}[script]
    if n < 100:
        return small(n)
    parts = []
    for size, word in [(100_000, lakh), (1000, thousand), (100, hundred)]:
        if n >= size:
            parts.append(f"{small(n // size)} {word}")
            n %= size
    return " ".join(parts + ([small(n)] if n else []))


# ---------- values in templates: each knows how to be spoken and how to be shown ----------

def short_name(name: str) -> str:
    """Product name without its size: "Maggi 2-Minute Noodles 70g" -> "Maggi Noodles"."""
    return " ".join(re.sub(r"\([^)]*\)|\b\d+-Minute\b|\b\d+(\.\d+)?\s*(kg|g|ml|l|pcs)\b", "", name, flags=re.I).split())


@dataclass(frozen=True)
class P:
    """A product: {"name", "spoken_hi"}."""
    product: dict

    def voice(self, script: str) -> str:
        hindi = self.product.get("spoken_hi") if script == "deva" else None
        return hindi or " ".join(re.sub(r"[\d()₹]", " ", short_name(self.product["name"])).split())

    def screen(self) -> str:
        return short_name(self.product["name"])


@dataclass(frozen=True)
class Heard:
    """The customer's own word for something we do not sell: Roman, and how to say it in Hindi."""
    roman: str
    hindi: str

    def voice(self, script: str) -> str:
        text = self.hindi if script == "deva" else self.roman
        text = re.sub(r"\d+", lambda m: f" {number_words(int(m[0]) % 10_000_000, script)} ", text)
        return " ".join(re.sub(r"[()₹]", " ", text).split())

    def screen(self) -> str:
        return self.roman


@dataclass(frozen=True)
class N:
    """A count, or a pack size with its unit: N(1, "kg")."""
    n: int
    unit: str | None = None
    UNITS = {"kg": ("किलो", "kilo", "kilo"), "g": ("ग्राम", "gram", "grams"), "l": ("लीटर", "litre", "litre"),
             "ml": ("मिलीलीटर", "ml", "ml"), "pcs": ("पीस", "piece", "pieces")}

    def voice(self, script: str) -> str:
        unit = self.UNITS[self.unit][("deva", "roman", "en").index(script)] if self.unit else ""
        return f"{number_words(self.n, script)} {unit}".strip()

    def screen(self) -> str:
        return f"{self.n} {self.unit}" if self.unit else str(self.n)


@dataclass(frozen=True)
class Rs:
    rupees: int

    def voice(self, script: str) -> str:
        one = self.rupees == 1
        word = {"deva": "रुपया" if one else "रुपये", "roman": "rupaya" if one else "rupaye", "en": "rupee" if one else "rupees"}[script]
        return f"{number_words(self.rupees, script)} {word}"

    def screen(self) -> str:
        return f"₹{self.rupees:,}"


@dataclass(frozen=True)
class Name:
    """A customer's first name: {"name", "spoken_hi"}. "S. Kumar" has none, so that is said whole."""
    customer: dict

    def voice(self, script: str) -> str:
        return (self.customer.get("spoken_hi") if script == "deva" else None) or self.screen()

    def screen(self) -> str:
        return first_name(self.customer["name"])


def first_name(name: str) -> str:
    first = name.split()[0]
    return name if "." in first or len(first) < 2 else first


@dataclass(frozen=True)
class FullName:
    """The name a customer has just told her: {"name", "spoken"} from agent/names.py."""
    told: dict

    def voice(self, script: str) -> str:
        return (self.told.get("spoken") if script == "deva" else None) or self.told["name"]

    def screen(self) -> str:
        return self.told["name"]


@dataclass(frozen=True)
class Names:
    """Products in a row: "Maggi, Bread aur Lux Soap". called=True: as people call them, "Parle-G, Good Day aur Marie Gold"."""
    products: list[dict]
    called: bool = False

    def _name(self, product: dict) -> str:
        return self.called and product.get("call_name") or P(product).screen()

    def voice(self, script: str) -> str:
        return self._join([P(p).voice(script) if script == "deva" else self._name(p) for p in self.products], {"deva": "और", "roman": "aur", "en": "and"}[script])

    def screen(self, lang: str = "hi") -> str:
        return self._join([self._name(p) for p in self.products], "and" if lang == "en" else "aur")

    @staticmethod
    def _join(names: list[str], last: str) -> str:
        return f"{', '.join(names[:-1])} {last} {names[-1]}" if len(names) > 1 else names[0]


@dataclass(frozen=True)
class Called:
    """One product as people call it: "Good Day"."""
    product: dict

    def voice(self, script: str) -> str:
        return Names([self.product], called=True).voice(script)

    def screen(self) -> str:
        return Names([self.product], called=True).screen()


@dataclass(frozen=True)
class Words:
    """The customer's own words for two or more things: "Pepsi aur shampoo"."""
    heard: list[Heard]

    def voice(self, script: str) -> str:
        return Names._join([h.voice(script) for h in self.heard], {"deva": "और", "roman": "aur", "en": "and"}[script])

    def screen(self, lang: str = "hi") -> str:
        return Names._join([h.screen() for h in self.heard], "and" if lang == "en" else "aur")


@dataclass(frozen=True)
class Kinds:
    """Categories in general words: "Doodh, bread aur ande", or with "ya"."""
    categories: list[str]
    either: bool = False
    NAMES = {"milk": ("दूध", "doodh", "milk"), "bread": ("ब्रेड", "bread", "bread"), "eggs": ("अंडे", "ande", "eggs"), "noodles": ("नूडल्स", "noodles", "noodles"),
             "biscuit": ("बिस्किट", "biscuit", "biscuits"), "tea": ("चाय", "chai", "tea"), "atta": ("आटा", "atta", "atta"), "dal": ("दाल", "dal", "dal"),
             "soap": ("साबुन", "sabun", "soap"), "snacks": ("नमकीन", "namkeen", "snacks"), "rice": ("चावल", "chawal", "rice"), "sugar": ("चीनी", "cheeni", "sugar"),
             "oil": ("तेल", "tel", "oil")}
    LAST = {False: ("और", "aur", "and"), True: ("या", "ya", "or")}

    def _in(self, column: int) -> str:
        return Names._join([self.NAMES[c][column] for c in self.categories], self.LAST[self.either][column])

    def voice(self, script: str) -> str:
        return self._in(("deva", "roman", "en").index(script))

    def screen(self, lang: str = "hi") -> str:
        return self._in(2 if lang == "en" else 1)


@dataclass(frozen=True)
class Wali:
    """"wali" or "wala" in front of a product, as its Hindi name needs."""
    product: dict
    FEMININE = {"noodles", "bread", "dal", "tea", "sugar"}  # मैगी, ब्रेड, दाल, चाय, चीनी

    def voice(self, script: str) -> str:
        she = self.product.get("category") in self.FEMININE
        return ("वाली" if she else "वाला") if script == "deva" else ("wali" if she else "wala")

    def screen(self) -> str:
        return self.voice("roman")


@dataclass(frozen=True)
class Sold:
    """"biki", "bika" or "bike" after a product, as its Hindi name needs: मैगी बिकी, आटा बिका, अंडे बिके."""
    product: dict

    def voice(self, script: str) -> str:
        kind = self.product.get("category")
        form = 0 if kind in Wali.FEMININE else 2 if kind == "eggs" else 1
        return (("बिकी", "बिका", "बिके") if script == "deva" else ("biki", "bika", "bike"))[form]

    def screen(self) -> str:
        return self.voice("roman")


@dataclass(frozen=True)
class Count:
    """A number with what is counted: Count(1, "times") is "ek baar", and "1 time" in English."""
    n: int
    of: str
    WORDS = {"times": ("बार", "baar", "time", "times"), "bills": ("बिल", "bill", "bill", "bills"), "things": ("चीज़ें", "cheezein", "item", "items"),
             "customers": ("ग्राहक", "graahak", "regular", "regulars"), "messages": ("मैसेज", "message", "message", "messages")}

    def _word(self, column: int) -> str:
        return self.WORDS[self.of][3 if column == 2 and self.n != 1 else column]

    def voice(self, script: str) -> str:
        return f"{number_words(self.n, script)} {self._word(('deva', 'roman', 'en').index(script))}"

    def screen(self, lang: str = "hi") -> str:
        return f"{self.n} {self._word(2 if lang == 'en' else 1)}"


@dataclass(frozen=True)
class People:
    """Customers in a row: "Vikram ji aur Neha ji"."""
    customers: list[dict]

    def _in(self, script: str) -> str:
        ji, last = {"deva": (" जी", "और"), "roman": (" ji", "aur"), "en": ("", "and")}[script]
        return Names._join([Name(c).voice(script) + ji for c in self.customers], last)

    def voice(self, script: str) -> str:
        return self._in(script)

    def screen(self, lang: str = "hi") -> str:
        return self._in("en" if lang == "en" else "roman")


@dataclass(frozen=True)
class Say:
    voice: str
    screen: str
    ending: str = field(default="", compare=False, repr=False)  # the key in ENDINGS


# ---------- templates: Devanagari, Roman Hinglish, English ----------
# The voice is a woman's: wherever the agent speaks about herself, use the feminine form (रही हूँ, not रहा हूँ).

NOTES = {  # short clauses, joined with commas into the first sentence
    "have": ("{a} है, {price}", "{a} hai, {price}", "we have {a}, {price}"),
    "swap": ("{a} खत्म है, {b} डाल दिया", "{a} khatam hai, {b} daal diya", "{a} is out of stock, so I added {b}"),
    "no_stock": ("{a} खत्म है", "{a} khatam hai", "{a} is out of stock"),
    "limited": ("{a} सिर्फ {n} बचे हैं", "{a} sirf {n} bache hain", "only {n} {a} left"),
    "not_sold": ("{a} हमारे यहाँ नहीं मिलता", "{a} hamare yahan nahi milta", "we don't sell {a}"),
    "noted": ("{a} हम नहीं रखते, पर नोट कर लिया", "{a} hum nahi rakhte, par note kar liya", "we don't keep {a}, but I've noted it"),  # only if it is saved
    "not_kept": ("{a} हम नहीं रखते", "{a} hum nahi rakhte", "we don't keep {a}"),
    "brand_gone": ("{a} नहीं है", "{a} nahi hai", "we don't have {a}"),
    "this_not_kept": ("यह हम नहीं रखते", "yeh hum nahi rakhte", "we don't keep that"),
    "none_of": ("{many} नहीं हैं", "{many} nahi hain", "we don't have {many}"),
    "no_record": ("पिछली बार का रिकॉर्ड नहीं मिला, {b} डाल दिया", "pichli baar ka record nahi mila, {b} daal diya",
                  "I have no record of last time, so I added {b}"),
    "pack": ("{a} का पैकेट {size} का है", "{a} ka packet {size} ka hai", "{a} comes in packs of {size}"),
    "removed": ("{a} हटा दिया", "{a} hata diya", "removed {a}"),
    "set": ("{a} अब {n} हैं", "{a} ab {n} hain", "{a} is now {n}"),
    "not_on_bill": ("{a} बिल में नहीं है", "{a} bill mein nahi hai", "{a} is not on the bill"),
    "replaced": ("{a} की जगह {b} डाल दिया", "{a} ki jagah {b} daal diya", "I put in {b} instead of {a}"),
    "no_other": ("इसके अलावा कोई और नहीं है", "iske alawa koi aur nahi hai", "there is no other choice"),
    "fixed_price": ("दाम फिक्स हैं", "daam fixed hain", "our prices are fixed"),
    "pay_counter": ("पेमेंट काउंटर पर कर दीजिए", "payment counter par kar dijiye", "please pay at the counter"),
    "last_visit": ("पिछली बार {items} लिया था", "pichli baar {items} liya tha", "last time you took {items}"),
    "more_on_screen": ("बाकी स्क्रीन पर देखिए", "baaki screen par dekhiye", "the rest is on the screen"),
}
ENDINGS = {  # the last sentence, or a whole reply of at most two
    "total_ask": ("कुल {total}, पक्का कर दूँ?", "Kul {total}, pakka kar doon?", "That's {total}, shall I confirm?"),
    # Offers: answers to "maggi hai kya". The engine takes the next "haan" as yes to these, not to the bill.
    "offer": ("हाँ, {a} है, {price}। कितने दूँ?", "Haan, {a} hai, {price}. Kitne doon?", "Yes, we have {a}, {price}. How many would you like?"),
    "offer_instead": ("{a} खत्म है। {b} है, {price}, दूँ?", "{a} khatam hai. {b} hai, {price}. Doon?",
                      "{a} is out of stock. We have {b}, {price}, shall I add it?"),
    "offer_these": ("दूँ?", "Doon?", "Shall I add that?"),
    "offer_next": ("{b} है, {price}, दूँ?", "{b} hai, {price}. Doon?", "We have {b}, {price}, shall I add it?"),
    "offer_usual": ("हमेशा {w} {a} दूँ, या कुछ और?", "Hamesha {w} {a} doon, ya kuch aur?", "Your usual {a}, or something else?"),
    "did_you_mean": ("{items} चाहिए?", "{items} chahiye?", "Did you mean {items}?"),  # the name was misheard
    "look_here": ("यह देखिए। क्या दूँ?", "Yeh dekhiye. Kya doon?", "Here is more. What would you like?"),
    "as_you_like": ("ठीक है जी। कुछ चाहिए हो तो बताइए।", "Theek hai ji. Kuch chahiye ho to bataiye.", "No problem. Just tell me if you need anything."),
    "what_else": ("बताइए, क्या चाहिए?", "Bataiye, kya chahiye?", "Tell me, what would you like?"),  # people talk, but not to her
    "offer_same": ("वही दे दूँ?", "Wahi de doon?", "Shall I give you the same?"),
    "keep_it": ("{a} खत्म है। {b} रखूँ?", "{a} khatam hai. {b} rakhoon?", "{a} is out of stock. Shall I keep {b}?"),
    "which_one": ("{items} हैं। कौन सा दूँ?", "{items} hain. Kaun sa doon?", "We have {items}. Which one would you like?"),
    # A brand we do not have. The caption has the short sentences the owner wrote; spoken it is two.
    "other_brand": ("{a} नहीं है, पर {called} हैं। कौन सा दूँ?", "{a} nahi hai. {called} hain. Kaun sa doon?", "We don't have {a}, but we have {called}. Which one would you like?"),
    "other_brands": ("{many} नहीं हैं, पर {called} हैं। कौन सा दूँ?", "{many} nahi hain. {called} hain. Kaun sa doon?",
                     "We don't have {many}, but we have {called}. Which one would you like?"),
    "brand_asked": ("{a} नहीं है। {called} हैं।", "{a} nahi hai. {called} hain.", "We don't have {a}. We have {called}."),
    "brands_asked": ("{many} नहीं हैं। {called} हैं।", "{many} nahi hain. {called} hain.", "We don't have {many}. We have {called}."),
    "one_brand": ("{a} नहीं है, पर {one} है, {price}। दूँ?", "{a} nahi hai. {one} hai, {price}. Doon?", "We don't have {a}, but we have {one}, {price}. Shall I add it?"),
    "one_brands": ("{many} नहीं हैं, पर {one} है, {price}। दूँ?", "{many} nahi hain. {one} hai, {price}. Doon?",
                   "We don't have {many}, but we have {one}, {price}. Shall I add it?"),
    "which_called": ("{called} हैं। कौन सा दूँ?", "{called} hain. Kaun sa doon?", "We have {called}. Which one would you like?"),
    "pick_one": ("{called} में से कौन सा दूँ?", "{called} mein se kaun sa doon?", "Which one would you like: {called}?"),  # after another sentence
    "we_have": ("{kinds} है। क्या दूँ?", "{kinds} hai. Kya doon?", "We have {kinds}. What would you like?"),
    "only_grocery": ("यह तो किराने की दुकान है जी! {kinds} चाहिए?", "Yeh toh kirana ki dukaan hai ji! {kinds} chahiye?", "This is just a grocery shop! Would you like {kinds}?"),
    "not_kept_private": ("यह हम नहीं रखते।", "Yeh hum nahi rakhte.", "We don't keep that."),
    "none_of_them": ("{many} नहीं हैं।", "{many} nahi hain.", "We don't have {many}."),
    "anything_else": ("और कुछ चाहिए?", "Aur kuch chahiye?", "Anything else?"),
    "confirmed": ("शुक्रिया, ऑर्डर पक्का हो गया। कुल {total} हुए।", "Shukriya, order pakka ho gaya. Kul {total} hue.",
                  "Thank you, your order is confirmed. The total is {total}."),
    # A new customer's name: asked once after the order, never before it
    "name_ask": ("शुक्रिया, ऑर्डर पक्का हो गया। नाम बता दीजिए, अगली बार याद रखूँगी।", "Shukriya, order pakka ho gaya. Naam bata dijiye, agli baar yaad rakhoongi.",
                 "Thank you, your order is confirmed. Tell me your name and I'll remember you next time."),
    "confirmed_name": ("शुक्रिया, ऑर्डर पक्का हो गया। {name} जी, सही है?", "Shukriya, order pakka ho gaya. {name} ji, sahi hai?",
                       "Thank you, your order is confirmed. {name}, is that right?"),
    "confirmed_known": ("शुक्रिया, ऑर्डर पक्का हो गया। एक {name} पहले आ चुके हैं, आप वही हैं?", "Shukriya, order pakka ho gaya. Ek {name} pehle aa chuke hain. Aap wahi hain?",
                        "Thank you, your order is confirmed. We know one {name} already, is that you?"),
    "name_check": ("{name} जी, सही है?", "{name} ji, sahi hai?", "{name}, is that right?"),
    "name_known": ("एक {name} पहले आ चुके हैं। आप वही हैं?", "Ek {name} pehle aa chuke hain. Aap wahi hain?", "We know one {name} already. Is that you?"),
    "name_please": ("जी, नाम बताइए।", "Ji, naam bataiye.", "Yes, tell me your name."),
    "name_again": ("अच्छा, एक बार फिर नाम बताइए।", "Achha, ek baar phir naam bataiye.", "Okay, please tell me your name once more."),
    "name_full": ("अच्छा जी, पूरा नाम बताइए।", "Achha ji, poora naam bataiye.", "Okay, please tell me your full name."),
    "name_type": ("कोई बात नहीं, नाम स्क्रीन पर लिख दीजिए।", "Koi baat nahi, naam screen par likh dijiye.", "No problem, please type your name on the screen."),
    "name_look": ("नाम स्क्रीन पर देखिए, सही हो तो सेव दबाइए।", "Naam screen par dekhiye, sahi ho to Save dabaiye.", "Look at the name on the screen, and press Save if it is right."),
    "name_bad": ("नाम में सिर्फ़ अक्षर हों, दो से चौबीस।", "Naam mein sirf akshar hon, do se chaubees.", "A name has only letters, two to twenty-four of them."),
    "name_kept": ("जी {name} जी, क्या दे दूँ?", "Ji {name} ji, kya de doon?", "Hello {name}, what can I get you?"),
    "name_saved": ("धन्यवाद {name} जी, अगली बार याद रखूँगी।", "Dhanyavaad {name} ji, agli baar yaad rakhoongi.", "Thank you {name}, I'll remember you next time."),
    "already_confirmed": ("पिछला ऑर्डर पक्का हो चुका है। और कुछ चाहिए?", "Pichla order pakka ho chuka hai. Aur kuch chahiye?",
                          "Your last order is already confirmed. Anything else?"),
    "confirm_failed": ("माफ़ कीजिए, ऑर्डर पूरा नहीं हुआ। एक बार फिर हाँ बोलिए।", "Maaf kijiye, order poora nahi hua. Ek baar phir haan boliye.",
                       "Sorry, the order did not go through. Please say yes once more."),
    "cancelled": ("ठीक है, बिल रद्द कर दिया।", "Theek hai, bill cancel kar diya.", "Okay, I cancelled the bill."),
    "bill_empty": ("अब बिल खाली है।", "Ab bill khaali hai.", "The bill is empty now."),
    "no_bill": ("अभी कोई बिल खुला नहीं है। बताइए, क्या चाहिए?", "Abhi koi bill khula nahi hai. Bataiye, kya chahiye?",
                "There is no open bill yet. What would you like?"),
    "greeting": ("नमस्ते! बताइए, क्या चाहिए?", "Namaste! Bataiye, kya chahiye?", "Hello! What would you like?"),
    "welcome_back": ("नमस्ते {name} जी, आज क्या दे दूँ?", "Namaste {name} ji, aaj kya de doon?", "Hello {name}, what can I get you today?"),
    "welcome_usual": ("नमस्ते {name} जी! हमेशा {w} {a} दूँ, या कुछ और?", "Namaste {name} ji! Hamesha {w} {a} doon, ya kuch aur?",
                      "Hello {name}! Your usual {a}, or something else?"),
    # After one visit: the last order again. Spoken it is two sentences.
    "welcome_last": ("नमस्ते {name} जी! पिछली बार {last} लिया था, वही दूँ?", "Namaste {name} ji! Pichli baar {last} liya tha. Wahi doon?",
                     "Hello {name}! Last time you took {last}, the same again?"),
    "welcome_last_many": ("नमस्ते {name} जी! पिछली बार {last} वगैरह लिया था, वही दूँ?", "Namaste {name} ji! Pichli baar {last} wagairah liya tha. Wahi doon?",
                          "Hello {name}! Last time you took {last} and more, the same again?"),
    "welcome_open": ("नमस्ते {name} जी! कुल {total}, पक्का कर दूँ?", "Namaste {name} ji! Kul {total}, pakka kar doon?", "Hello {name}! That's {total}, shall I confirm?"),
    "welcome_new": ("नमस्ते जी, आज क्या दे दूँ?", "Namaste ji, aaj kya de doon?", "Hello, what can I get you today?"),
    "go_on": ("जी, बोलिए।", "Ji, boliye.", "Yes, go on."),
    "idle": ("मैं सुन रही हूँ, जो चाहिए बता दीजिए।", "Main sun rahi hoon, jo chahiye bata dijiye.", "I'm listening, just tell me what you need."),
    "goodbye": ("अच्छा जी, फिर मिलते हैं। नमस्ते!", "Achha ji, phir milte hain. Namaste!", "Alright, see you soon. Goodbye!"),
    "time_up": ("आज की बातचीत का समय पूरा हो गया। फिर मिलते हैं, नमस्ते!", "Aaj ki baatcheet ka samay poora ho gaya. Phir milte hain, namaste!",
                "We are out of time for this call. See you soon, goodbye!"),
    "other": ("माफ़ कीजिए, समझ नहीं आया। सामान का नाम और गिनती बताइए।", "Maaf kijiye, samajh nahi aaya. Saamaan ka naam aur ginti bataiye.",
              "Sorry, I didn't get that. Please tell me the item and how many."),
    "other_open": ("बिल अभी खुला है, कुल {total}। कुछ बदलना है या पक्का कर दूँ?", "Bill abhi khula hai, kul {total}. Kuch badalna hai ya pakka kar doon?",
                   "Your bill is still open, {total}. Change something, or shall I confirm?"),
    "which_item": ("कौन सा सामान? नाम बताइए।", "Kaun sa saamaan? Naam bataiye.", "Which item do you mean?"),
    "no_usual": ("आपका पुराना रिकॉर्ड नहीं मिला। बताइए, क्या चाहिए?", "Aapka purana record nahi mila. Bataiye, kya chahiye?",
                 "I have no record of your earlier orders. What would you like?"),
    # Questions of the owner. One number per answer; the rest is on the store page.
    "welcome_owner": ("जी, दुकान के बारे में पूछिए।", "Ji, dukaan ke baare mein poochiye.", "Yes, ask me about the shop."),
    "store_sales": ("आज {bills}, कुल {total}। {a} सबसे ज़्यादा {sold}।", "Aaj {bills}, kul {total}. {a} sabse zyada {sold}.", "{bills} today, {total} in total. {a} sold the most."),
    "store_sales_only": ("आज {bills}, कुल {total}।", "Aaj {bills}, kul {total}.", "{bills} today, {total} in total."),
    "store_no_sales": ("आज अभी तक कोई बिल नहीं बना।", "Aaj abhi tak koi bill nahi bana.", "There are no bills yet today."),
    "store_low": ("{things} मँगवानी हैं, सबसे पहले {a}।", "{things} mangwani hain, sabse pehle {a}.", "{things} to order, {a} first."),
    "store_low_one": ("सिर्फ़ एक चीज़ मँगवानी है, {a}।", "Sirf ek cheez mangwani hai, {a}.", "There is only one thing to order, {a}."),
    "store_low_none": ("अभी कुछ खत्म नहीं हो रहा, सब ठीक है।", "Abhi kuch khatam nahi ho raha, sab theek hai.", "Nothing is running out, all is well."),
    "store_drafts": ("सप्लायर को {messages} भेजने बाकी हैं।", "Supplier ko {messages} bhejne baaki hain.", "{messages} to suppliers still to send."),
    "store_draft_one": ("सप्लायर को एक मैसेज भेजना बाकी है।", "Supplier ko ek message bhejna baaki hai.", "One message to a supplier still to send."),
    "store_drafts_of": ("{s} जी को {messages} भेजने बाकी हैं।", "{s} ji ko {messages} bhejne baaki hain.", "{messages} to {s} still to send."),
    "store_draft_one_of": ("{s} जी का ऑर्डर तैयार है, एक मैसेज भेजना बाकी है।", "{s} ji ka order taiyaar hai, ek message bhejna baaki hai.", "The order for {s} is ready, one message to send."),
    "store_draft_none_of": ("{s} जी को अभी कुछ भेजना बाकी नहीं है।", "{s} ji ko abhi kuch bhejna baaki nahi hai.", "There is nothing to send to {s} right now."),
    "store_draft_none": ("अभी कोई मैसेज बाकी नहीं है, पर {things} मँगवानी हैं।", "Abhi koi message baaki nahi hai, par {things} mangwani hain.", "No message is waiting, but there are {things} to order."),
    "store_draft_nothing": ("अभी कोई मैसेज बाकी नहीं है।", "Abhi koi message baaki nahi hai.", "No message is waiting."),
    "store_due": ("आज {customers} आने वाले हैं, {people}।", "Aaj {customers} aane wale hain, {people}.", "{customers} due today, {people}."),
    "store_due_none": ("आज किसी पुराने ग्राहक का दिन नहीं है।", "Aaj kisi purane graahak ka din nahi hai.", "No regular is due today."),
    "store_missed": ("इस हफ़्ते {times} खत्म सामान माँगा गया, करीब {total} का। सबसे ज़्यादा {a}।", "Is hafte {times} khatam saamaan maanga gaya, kareeb {total} ka. Sabse zyada {a}.",
                     "Out-of-stock items were asked for {times} this week, about {total}. Mostly {a}."),
    "store_missed_none": ("इस हफ़्ते किसी ने खत्म सामान नहीं माँगा।", "Is hafte kisi ne khatam saamaan nahi maanga.", "Nobody asked for an out-of-stock item this week."),
    "store_requests": ("इस हफ़्ते {w} {times} माँगा गया। रखना शुरू करें?", "Is hafte {w} {times} maanga gaya. Rakhna shuru karein?", "Customers asked for {w} {times} this week. Shall we start keeping it?"),
    "store_requests_none": ("इस हफ़्ते किसी ने नई चीज़ नहीं माँगी।", "Is hafte kisi ne nayi cheez nahi maangi.", "Nobody asked for anything new this week."),
    "store_listed": ("ठीक है जी, यह सूची में सबसे ऊपर है।", "Theek hai ji, yeh list mein sabse upar hai.", "All right, it is at the top of the list."),
    "error": ("माफ़ कीजिए, अभी दिक्कत आ रही है। एक बार फिर बोलिए।", "Maaf kijiye, abhi dikkat aa rahi hai. Ek baar phir boliye.",
              "Sorry, something went wrong. Please say that again."),
}
ASKS_TO_CONFIRM = {"total_ask", "other_open", "welcome_open"}
TAKES_YES = ASKS_TO_CONFIRM | {"confirm_failed"}  # after these a spoken "haan" confirms the bill
LATE = {"hi": "बस एक मिनट, देख रही हूँ।", "en": "Just a moment, I'm checking."}  # the brain says this when a turn is slow
MAX_SPOKEN_NOTES = 3  # the spoken reply stays short; the caption always has everything


def _voice_script() -> str:
    return "roman" if (os.getenv("VOICE_SCRIPT") or "deva").lower() == "roman" else "deva"


def _fill(template: tuple[str, str, str], column: int, values: dict, speak: str | None) -> str:
    def screen(v):
        return v.screen("en" if column == 2 else "hi") if isinstance(v, (Names, Words, Kinds, Count, People)) else v.screen()

    return template[column].format(**{k: v.voice(speak) if speak else screen(v) for k, v in values.items()})


def _capitals(text: str) -> str:
    return re.sub(r"(^|[.!?] )([a-z])", lambda m: m[1] + m[2].upper(), text)


def _join(clauses: list[str], ending: str, stop: str) -> str:
    if not clauses:
        return ending
    first = ", ".join(clauses)
    return f"{first[0].upper()}{first[1:]}{stop} {ending}".strip()


def compose(lang: str, notes: list[tuple[str, dict]], ending: tuple[str, dict] | str) -> Say:
    """notes = [(key in NOTES, values)], ending = (key in ENDINGS, values) or just the key."""
    end_key, end_values = (ending, {}) if isinstance(ending, str) else ending
    script = "en" if lang == "en" else _voice_script()
    voice_col = ("deva", "roman", "en").index(script)
    screen_col = 2 if lang == "en" else 1
    spoken = notes if len(notes) <= MAX_SPOKEN_NOTES else [*notes[: MAX_SPOKEN_NOTES - 1], ("more_on_screen", {})]
    return Say(
        voice=_join([_fill(NOTES[k], voice_col, v, script) for k, v in spoken],
                    _fill(ENDINGS[end_key], voice_col, end_values, script), "।" if script == "deva" else "."),
        screen=_join([_fill(NOTES[k], screen_col, v, None) for k, v in notes],
                     _capitals(_fill(ENDINGS[end_key], screen_col, end_values, None)), "."),
        ending=end_key,
    )
