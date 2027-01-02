"""Customer's words in, structured JSON out. Never prices, product ids or replies.

    result = await Parser().parse("do maggi aur ek doodh", bill_items=[])      # -> ParseResult, result.turn = Turn

Step A  rules, no LLM: a sentence made only of confirm / cancel / filler / greeting words, or that only asks about one or two
        products ("colgate hai?", "maggi kitne ki hai"; see ask_items).
Step B  one LLM call (PARSER_MODELS in order, then the Gemini fallback), with a cache and a daily budget.
Step C  rules for everything, when no model answered or PARSER_MODE=rules.

QUANTITIES. `qty` is the number the customer said and `unit` the measure, if they said one ("aadha kilo" = 0.5 kg,
"ek darjan" = 1 dozen). Turning that into whole packs needs the product's pack size, so agent/engine.py does it, always
rounding up: half a kilo of sugar is one 1 kg pack, 5 kg of atta is one 5 kg bag, a dozen eggs is two packs of 6.
For a removal, qty 0 means the whole line ("biscuit hata do").
For a quantity with no product ("haan, do kar do"), `say` is empty: the engine applies it to the last item.

CHATTER. Speech has no commas: "नहीं नहीं एक और मैगी" is one run of words. Step C takes chatter out first and cuts the sentence
at verbs and at "nahi" (_clauses). "nahi" after an item drops it ("maggi nahi, bread de do"); before a number it corrects what
was said ("nahi nahi, teen maggi" = make it 3). without_chatter() is the engine's guard for items a model returns.

OFFERS. After "Haan, Maggi hai, ₹14. Kitne doon?" the engine reads the next sentence with offer_answer() first: "haan" is then
yes to the offer, not to the bill.
"""
import asyncio
import hashlib
import json
import math
import os
import re
from functools import lru_cache
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import openai
from pydantic import BaseModel, Field, field_validator
from rapidfuzz import fuzz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import llm_budget  # noqa: E402
from agent.shop_words import DESCRIBING, NEEDS, SPELL, WHAT_IS_THERE, find_absent, find_rival, last_kind  # noqa: E402
from common import db  # noqa: E402,F401  (loads .env)
from common.text import norm, sound_hi, sounds_like  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODEL_TIMEOUT = 4.0  # seconds for one model
TOTAL_TIMEOUT = 8.0  # seconds for all of them
MIN_SKIP = 60.0  # a model that answered 429 is skipped at least this long


class Item(BaseModel):
    say: str = ""
    qty: int | float = Field(default=1, ge=0, le=1000)
    unit: Literal["kg", "g", "l", "ml", "dozen", "pack"] | None = None  # pack: only the engine sets it
    action: Literal["add", "remove", "set"] = "add"
    # weekly and this: only from the rules. this = the product touched or mentioned last ("yeh do de do"); then `say` is empty
    # and qty 0 means that no number was said
    ref: Literal["last_time", "usual", "weekly", "this"] | None = None

    @field_validator("say")
    @classmethod
    def _roman(cls, v: str) -> str:
        return romanise(v)

    @field_validator("qty")
    @classmethod
    def _whole(cls, v):
        return int(v) if math.isfinite(v) and v == int(v) else v


class Turn(BaseModel):
    intent: Literal["order", "change", "confirm", "cancel", "ask", "store", "greeting", "other",
                    # only from the rules (quick_parse):
                    "done", "repeat", "wait", "discount", "pay",  # "bas", "phir se bolo", "ruko", "discount milega", "UPI chalega"
                    "recall",  # "pichli baar kya liya tha"
                    "browse",  # "kaun sa biscuit hai"
                    "another",  # "koi aur doodh dikhao": a different one instead
                    "insist",  # "amul hi chahiye"
                    "price",  # "iska daam kya hai"
                    "list",  # "kya kya milta hai"
                    "menu_move",  # "neeche dikhao", "menu band karo"; `move` says which
                    "need",  # "kuch meetha"; the item's `say` is a name in NEEDS
                    "replace"]  # "yeh nahi, nandini de do"; item qty 0 = as many as before
    lang: Literal["hi", "en"] = "hi"
    items: list[Item] = Field(default_factory=list, max_length=30)
    store_topic: Literal["sales", "low_stock", "reorders", "due_today", "missed", "requests"] | None = None
    move: Literal["down", "up", "closed"] | None = None
    how: Literal["give", "show", "ask"] | None = None  # for "another": "de do", "dikhao" or only a question


@dataclass
class ParseResult:
    turn: Turn
    source: str  # rules | cache | llm | fallback (= rules, because no model answered)
    model: str | None = None
    ms: int = 0
    tokens: dict = field(default_factory=dict)  # {prompt, completion}
    errors: list[str] = field(default_factory=list)


# ---------- words ----------

DEVANAGARI = re.compile("[\u0900-\u097f]")


def _words(s: str) -> set[str]:
    return {norm(w) for w in s.split()}


def _phrases(s: str) -> list[list[str]]:
    """Comma-separated phrases as word lists, longest first."""
    return sorted((norm(p).split() for p in s.split(",")), key=len, reverse=True)


NUMBERS = {norm(w): n for n, words in {
    0.25: "paav pav pao पाव", 0.5: "aadha adha aadhi adhi half आधा आधी", 0.75: "pauna पौना", 1: "ek one a an एक वन",
    1.25: "sava sawa सवा", 1.5: "dedh डेढ़", 2: "do two दो टू दोन", 2.5: "dhai dhaai adhai ढाई", 3: "teen three तीन तिन थ्री team टीम",
    4: "char chaar four चार", 5: "paanch panch five पाँच पाच", 6: "chhe che chhah chah cheh six छह छः छे", 7: "saat seven सात",
    8: "aath ath eight आठ", 9: "nau nine नौ", 10: "das dus ten दस", 11: "gyarah gyara eleven ग्यारह",
    12: "barah bara twelve बारह", 15: "pandrah fifteen पंद्रह", 20: "bees twenty बीस", 25: "pachees pachchees पच्चीस",
    30: "tees thirty तीस", 50: "pachas pachaas fifty पचास", 100: "sau hundred सौ",
}.items() for w in words.split()}
UNITS = {norm(w): u for u, words in {
    "kg": "kg kgs kilo kilos kilogram किलो केजी", "g": "g gm gms gram grams ग्राम", "l": "l ltr litre litres liter liters लीटर",
    "ml": "ml एमएल", "dozen": "dozen dozens darjan darzan दर्जन",
}.items() for w in words.split()}

FILLER = _words("arey are arre arrey oye oh o um umm ummm uh uhh hm hmm hmmm yaar अरे अरें ओए ओह ओ उम उम्म हम्म यार "
                "bhaiya bhaiyya bhai didi behenji bahenji behanji ji please bas acha accha achha na hi to toh "
                "भैया भाई दीदी बहनजी बहन जी बस प्लीज़ अच्छा ना ही तो")
CONFIRM = _phrases("haan,ha,han,haa,ok,okay,theek hai,thik hai,theek,confirm,kar do,kardo,kar dijiye,kar dena,chalega,pakka,yes,"
                   "done,हाँ,हा,ओके,ठीक है,ठीक,कन्फर्म,कर दो,कर दीजिए,कर देना,चलेगा,पक्का,यस,डन")
CANCEL = _phrases("cancel,rehne do,rahne do,sab hata do,nahi chahiye,nahin chahiye,kuch nahi chahiye,chhodo,chhod do,"
                  "कैंसल,कैंसिल,रद्द,रहने दो,सब हटा दो,नहीं चाहिए,कुछ नहीं चाहिए,छोड़ो,छोड़ दो")
CANCEL_FILLER = [*CONFIRM, *_phrases("order,bill,pura,poora,sab,the,my,ko,karo,mera,ऑर्डर,बिल,पूरा,सब,को,करो,मेरा")]
NEGATION = _phrases("nahi,nahin,no,mat karo,mat,abhi nahi,ruko,नहीं,मत करो,मत,अभी नहीं,रुको")
NOT = _words("nahi nahin nahee no nope not mat नहीं नही नो नॉट मत")  # the same as single words, inside a longer sentence
NOT_THERE = _words("hai tha thi mila mili milta milti aaya है था थी मिला मिली मिलता मिलती आया")  # "doodh nahi hai"
TOTAL = _phrases("kitna hua,kitna hui,kitne hue,kitna ho gaya,kitne ho gaye,total kitna hua,total kitna,kitna total,total batao,total bataiye,"
                 "total bata do,total bolo,total,kul kitna hua,kul kitna,bill kitna hua,bill kitna,bill batao,kitne paise hue,kitne paise,"
                 "kitne rupaye hue,kitne rupaye,hisaab batao,hisaab kar do,hisaab,how much is it,how much is that,how much total,"
                 "what is the total,what s the total,कितना हुआ,कितने हुए,कितना हो गया,कितने हो गए,टोटल कितना हुआ,टोटल कितना,"
                 "कितना टोटल,टोटल बताओ,टोटल बताइए,टोटल बता दो,टोटल बोलो,टोटल,कुल कितना हुआ,कुल कितना,बिल कितना हुआ,बिल कितना,"
                 "बिल बताओ,कितने पैसे हुए,कितने पैसे,कितने रुपये हुए,कितने रुपये,हिसाब बताओ,हिसाब कर दो,हिसाब")
# English questions: this "do" is never the number 2
DO_YOU = _phrases("do you have,do you sell,do you keep,do you stock,do you got,have you got,have you,you have,"
                  "डू यू हैव,दो यू हैव,डू यू सेल,हैव यू गॉट")
WILL_GET = _phrases("milega,milegi,milenge,mil jayega,mil jaega,mil jayegi,mil jaegi,मिलेगा,मिलेगी,मिलेंगे,मिल जाएगा,मिल जायेगा,मिल जाएगी,मिल जायेगी")
# Words around an order that are never an item. Product names must not appear here (a test checks).
CHATTER = [*TOTAL, *DO_YOU, *WILL_GET, *_phrases(
    "thoda ruko,ruko zara,ruko,rukiye,ruk jao,ruk,ek minute,ek minat,ek min,ek second,ek sec,suno,suniye,sun lo,sunna,sunno,dekho,dekhiye,"
    "koi baat nahi,कोई बात नहीं,matlab,yaani,mera matlab,maaf karna,maaf kijiye,galti se,ek baat,abhi nahi,mat karo,abhi,batao,bataiye,bata do,bolo,boliye,"
    "shukriya,dhanyavaad,kuch nahi,itna hi,itna,wait,hold on,hang on,one minute,one second,one sec,just a minute,just a second,sorry,"
    "actually,listen,look,well,so,i mean,you know,let me see,let me think,excuse me,thank you,thanks,nothing else,nothing,that s all,that s it,"
    "थोड़ा रुको,रुको ज़रा,रुको,रुकिए,रुकिये,रुक जाओ,रुक,एक मिनट,एक मिनिट,एक सेकंड,एक सेकेंड,सुनो,सुनिए,सुनिये,सुन लो,सुनना,देखो,देखिए,देखिये,"
    "मतलब,यानी,मेरा मतलब,माफ़ करना,माफ़ कीजिए,गलती से,एक बात,अभी नहीं,मत करो,अभी,बताओ,बताइए,बता दो,बोलो,बोलिए,शुक्रिया,धन्यवाद,"
    "कुछ नहीं,इतना ही,इतना,वेट,होल्ड ऑन,वन मिनट,वन सेकंड,सॉरी,एक्चुअली,लिसन,थैंक यू,थैंक्स")]
GREETING = _phrases("namaste,namaskar,hello,hi,hey,good morning,good evening,ram ram,kaise ho,kaise hain,aap,"
                    "नमस्ते,नमस्कार,हेलो,हैलो,राम राम,कैसे हो,कैसे हैं,आप")
CHATTER += [p for p in GREETING if p != ["hi"]]  # "hi" is a Hindi word too, and already filler
CHATTER.sort(key=len, reverse=True)
GIVE = _phrases("de do,dedo,de dijiye,de dena,dena,dijiye,daal do,dal do,daal dijiye,laga do,pack kar do,bana do,likh do,chahiye,"
                "give me,give,i want,i need,i would like,get me,add,put,can i have,can i get,can you give me,"
                "दे दो,दे दीजिए,दे देना,देना,दीजिए,डाल दो,डाल दीजिए,लगा दो,पैक कर दो,बना दो,लिख दो,चाहिए")
REMOVE = _phrases("hata do,hata dijiye,hata dena,hatao,hata,nikal do,nikaal do,nikal dijiye,nikalo,nikaalo,kam kar do,kam karo,"
                  "nahi chahiye,nahin chahiye,mat dena,mat do,mat daalo,mat daalna,rehne do,don t want,dont want,do not want,don t need,"
                  "don t add,remove,delete,cancel kar do,cancel,take out,"
                  "हटा दो,हटा दीजिए,हटा देना,हटाओ,हटा,निकाल दो,निकाल दीजिए,निकालो,कम कर दो,कम करो,नहीं चाहिए,मत देना,मत दो,मत डालो,मत डालना,"
                  "रहने दो,कैंसल कर दो,कैंसल")
SET = _phrases("kar do,kardo,kar dijiye,kar dena,make it,make,change to,change,sirf,only,कर दो,कर दीजिए,कर देना,सिर्फ,सिर्फ़")
LAST_TIME = _phrases("pichli baar,pichhli baar,pichle baar,last time,last wala,wahi wala,wahi wali,wahi,woh wala,woh wali,wo wala,"
                     "wo wali,vo wala,same,पिछली बार,पिछले बार,वही वाला,वही वाली,वही,वो वाला,वो वाली,वह वाला")
USUAL = _phrases("usual,hamesha wala,hamesha wali,hamesha,roz wala,roz wali,har roz,har baar,every time,"
                 "हमेशा वाला,हमेशा वाली,हमेशा,रोज़ वाला,रोज़ वाली,हर रोज़,हर बार,यूज़ुअल,यूजुअल")
_DAYS = ("sunday sundays itvaar itwaar itwar ravivar raviwar monday somvaar somvar tuesday mangalvaar mangalvar wednesday budhvaar budhvar "
         "thursday guruvaar guruvar friday shukravaar shukravar saturday shanivaar shanivar hafte week weekend "
         "संडे सन्डे इतवार रविवार मंडे मन्डे सोमवार ट्यूज़डे मंगलवार वेडनेसडे बुधवार थर्सडे गुरुवार फ्राइडे शुक्रवार सैटरडे शनिवार हफ्ते हफ़्ते वीक वीकेंड").split()
WEEKLY = _phrases(",".join(f"{every} {d}" for d in _DAYS for every in ("har", "every", "हर")))  # "jo har Sunday leta hoon"
MISHEARD = _words("महंगी महँगी मेहंगी मेहँगी mahangi mahngi mehngi mehangi")  # "expensive": with a number before it, it was "maggi"
NOISE = _words("mujhe mujhko humein hume mereko ko ka ki ke wala wali wale woh wo vo jo liya li lia tha thi the hai hain bhi aur "
               "mera mere main mai hamara hamari apna apni yeh ye yah lete "
               "zara kya ek-dam packet packets pack pouch piece pieces pcs of some i we from in it my bill me lena leta leti hoon hu "
               "kal aaj par lekin wahan se phir ya "
               "मुझे हमें क्या को का की के वाला वाली वाले वो वह जो लिया ली था थी है हैं भी और ज़रा पैकेट पैक पाउच पीस लेना लेता लेती हूँ "
               "मेरा मेरी मेरे मैं हमारा हमारी अपना अपनी यह ये लेते हूं "
               "बिल में से फिर पर लेकिन या") | FILLER  # "या" is also what is left of "भैया" when its start is cut off
MORE = _phrases("more,another,extra,bhi,aur,मोर,भी,और")
QUESTION = _words("kya kitna kitne kitni kab kahan kaun kyun price rate daam what how when where who "
                  "क्या कितना कितने कितनी कब कहाँ कौन क्यों दाम रेट")
WHETHER = _phrases("ki nahi,ya nahi,कि नहीं,या नहीं")  # "maggi hai ki nahi"
HOW_MUCH = _phrases("what is the price of,what s the price of,what is the rate of,price of,price,rate,daam,how much is,how much are,how much for,"
                    "how much does,how much do,how much,cost,costs,kitne,kitna,kitni,"
                    "कितने,कितना,कितनी,दाम,रेट,प्राइस,हाउ मच इज़ द,हाउ मच इज,हाउ मच")
ASKING = sorted([*DO_YOU, *WILL_GET, *HOW_MUCH, *_phrases(
    "hai ki nahi,hai ya nahi,hain ki nahi,nahi hai kya,nahi milega kya,nahi milegi kya,kya,mil sakta hai,mil sakti hai,milta hai,milti hai,"
    "milte hain,rakhte ho,rakhte hain,rakhti ho,available,got any,is there,are there,any,"
    "है कि नहीं,है या नहीं,हैं कि नहीं,नहीं है क्या,नहीं मिलेगा क्या,नहीं मिलेगी क्या,क्या,मिल सकता है,मिल सकती है,मिलता है,मिलती है,"
    "मिलते हैं,रखते हो,रखते हैं,रखती हो,अवेलेबल")], key=len, reverse=True)
ASK_AROUND = _phrases("aap ke paas,aapke paas,apke paas,tumhare paas,aap ke yahan,aapke yahan,dukaan mein,dukan mein,in the shop,in your shop,"
                      "in stock,stock mein,right now,tell me,rupaye,rupay,rupees,paise,paas,aap,aapke,yahan,koi,the,is,are,a,an,does,here,there,"
                      "bacha,bachi,bache,आप के पास,आपके पास,तुम्हारे पास,आपके यहाँ,दुकान में,स्टॉक में,रुपये,रुपए,पैसे,पास,आप,आपके,यहाँ,कोई,बचा,बची,बचे")
HAI = _words("hai hain है हैं")
# A question with one of these is not (only) about a product: about the bill, the shop, the customer, or an order after all
NOT_ASKING = _words(
    "hua hue hui huye huyi gaya gaye gayi total bill kul hisaab order bikri bika biki bike becha sell sold did sale "
    "khatam zyada jyada bahut bohot sasta sasti mehnga mehngi mahanga sahi galat badhiya mast bura naya special "
    "time baje naam haal garmi thand thandi baarish barish mausam dukaan dukan shop khula khuli band open closed discount offer delivery "
    "udhaar udhar khata upi gpay paytm card cash chutta khulla change problem dikkat kaam ghar customer customers grahak log aaya aaye "
    "mujhe mujhko humein hume mera meri mere main mai hum i my me we it this that these those yeh ye wo woh vo iska uska iski uski isme yahi "
    "kuch sab itna itne lena leni lene khana peena pina banana banani jana jaana karna kharidna khareedna mangwana lunga loonga "
    "हुआ हुए हुई गया गए गई टोटल बिल कुल हिसाब ऑर्डर बिक्री बिका बिकी बेचा खत्म ज़्यादा बहुत सस्ता सस्ती महंगा सही गलत बढ़िया मस्त नया "
    "टाइम बजे नाम हाल गर्मी ठंड ठंडी बारिश मौसम दुकान खुला खुली बंद डिस्काउंट ऑफर डिलीवरी उधार खाता कार्ड कैश छुट्टा खुल्ला घर ग्राहक लोग "
    "मुझे हमें मेरा मेरी मेरे मैं हम यह ये वो वह इसका उसका इसकी उसकी यही कुछ सब इतना इतने लेना लेनी लेने खाना पीना बनाना जाना करना खरीदना "
    "मंगवाना लूँगा") | MISHEARD
# ---------- sentences that are not orders: answered without an LLM ----------
DONE = _phrases("bas itna hi,bas itna,itna hi,bas ho gaya,ho gaya,ho gaya bas,bas bas,aur kuch nahi chahiye,aur kuch nahi,aur kuch nahin,"
                "kuch aur nahi chahiye,kuch aur nahi,aur nahi chahiye,nothing else,nothing more,that s all,that s it,that is all,that will be all,"
                "बस इतना ही,बस इतना,इतना ही,बस हो गया,हो गया,बस बस,और कुछ नहीं चाहिए,और कुछ नहीं,कुछ और नहीं चाहिए,कुछ और नहीं,और नहीं चाहिए")
KAR_DO = _phrases("kar do,kardo,kar dijiye,कर दो,कर दीजिए")
THANKS = _phrases("shukriya,dhanyavaad,dhanyavad,thank you,thanks,शुक्रिया,धन्यवाद,थैंक यू,थैंक्स")
REPEAT = _phrases("kya,kya bola,kya bole,kya boli,kya kaha,kya kahaa,kya bol rahi ho,phir se,phir se bolo,phir se boliye,phir bolo,phirse bolo,phirse,fir se,"
                  "fir se bolo,firse bolo,dobara,dobara bolo,dobara boliye,dubara,dubara bolo,ek baar phir,ek baar phir bolo,ek baar aur bolo,ek baar phir se bolo,"
                  "repeat,repeat karo,samajh nahi aaya,samjha nahi,samjhi nahi,sunai nahi diya,suna nahi,what,what did you say,say that again,"
                  "say it again,say again,come again,pardon,can you repeat,"
                  "क्या,क्या बोला,क्या बोली,क्या बोले,क्या कहा,फिर से,फिर से बोलो,फिर से बोलिए,फिर से बोलिये,फिर बोलो,दोबारा,दोबारा बोलो,दोबारा बोलिए,"
                  "दुबारा,दुबारा बोलो,एक बार फिर,एक बार फिर बोलो,एक बार फिर से बोलो,एक बार और बोलो,रिपीट,रिपीट करो,समझ नहीं आया,समझा नहीं,समझी नहीं,सुनाई नहीं दिया,सुना नहीं")
WAIT = _phrases("thoda ruko,ruko zara,zara ruko,ruko,rukiye,rukna,ruk jao,ruk jaiye,ruk,ek minute ruko,ek minute,ek minat,ek min,ek second,ek sec,wait,hold on,hang on,"
                "one minute,one second,one sec,just a minute,just a second,kuch aur,something else,"
                "थोड़ा रुको,रुको ज़रा,ज़रा रुको,रुको,रुकिए,रुकिये,रुकना,रुक जाओ,रुक जाइए,रुक,एक मिनट,एक मिनिट,एक सेकंड,एक सेकेंड,वेट,होल्ड ऑन,वन मिनट,वन सेकंड,कुछ और")
DISCOUNT = _phrases("discount,concession,chhoot,chhut,offer,offers,sasta,sasti,saste,mehnga,mahanga,cheaper,too expensive,expensive,reduce the price,"
                    "kam karo,kam kar do,kam kijiye,kam kar dijiye,kam karna,kam lagao,kam mein de do,kam mein do,kam karoge,kam karogi,kam karenge,"
                    "डिस्काउंट,छूट,ऑफर,सस्ता,सस्ती,सस्ते,महंगा,महँगा,कम करो,कम कर दो,कम कीजिए,कम कर दीजिए,कम करना,कम लगाओ,कम में दे दो,कम में दो,कम करोगे,कम करोगी,कम करेंगे")
CHEAP = _words("sasta sasti saste cheap सस्ता सस्ती सस्ते")  # "sasta biscuit dikhao" is a question about biscuits
DISCOUNT_WORDS = _words("discount concession chhoot chhut offer offers डिस्काउंट छूट ऑफर")
PAY = _phrases("upi,u p i,bhim,gpay,g pay,google pay,phonepe,phone pe,paytm,card,credit card,debit card,cash,online payment,online,payment,pay,"
               "qr code,qr,scan,udhaar,udhar,khata,nakad,"
               "यूपीआई,यू पी आई,जीपे,जी पे,गूगल पे,फोनपे,फोन पे,पेटीएम,कार्ड,क्रेडिट कार्ड,डेबिट कार्ड,कैश,ऑनलाइन,पेमेंट,पे,क्यूआर,स्कैन,उधार,खाता,नकद")
# Words around these that say nothing more. A sentence with any other word is not (only) about this.
AROUND = _words("thoda thodi thode kuch koi kuchh price rate daam paisa paise rupaye itna itne zyada jyada bahut bohot sa si se sakta sakti sakte "
                "doge dogi denge dena dijiye karo karna karoge karogi karenge kijiye kar loge logi lenge lete leti le lo lijiye de do du doon dun hoga hogi "
                "can could will you your any give make it the this that is are do does accept take on by through with for to "
                "थोड़ा थोड़ी थोड़े कुछ कोई दाम रेट पैसा पैसे रुपये इतना इतने ज़्यादा बहुत सा सी सकता सकती सकते दोगे दोगी देंगे देना दीजिए करो करना करोगे "
                "करोगी करेंगे कीजिए कर लोगे लोगी लेंगे लेते लेती ले लो लीजिए दे दो दूँ होगा होगी")
LAST_VISIT = _phrases("pichli baar,pichhli baar,pichle baar,last time,pichla order,pichhla order,last order,pichle hafte,pichli dafa,"
                      "पिछली बार,पिछले बार,पिछला ऑर्डर,लास्ट टाइम,लास्ट ऑर्डर,पिछले हफ्ते,पिछली दफा")
TELL = _words("kya what batao bataiye क्या बताओ बताइए")
TOOK = _words("meri liya liye li lia le gaya gayi kharida kharide khareeda mangaya mangwaya order saamaan samaan saman tha the thi batao bataiye "
              "did i buy bought get got take have had was were my in tell me "
              "लिया लिये लिए ली ले गया गई खरीदा खरीदे मंगाया मंगवाया ऑर्डर सामान था थे थी बताओ बताइए")
OTHER_ONE = _phrases("koi aur wala,koi aur wali,koi aur,koi doosra,koi dusra,koi doosri,koi dusri,aur koi,aur kaun sa,aur kaunsa,aur kaun si,doosra wala,doosri wali,"
                     "dusra wala,dusri wali,doosra,dusra,doosri,dusri,doosre,dusre,koi alag,alag wala,some other,any other,a different,different,other one,another one,"
                     "another brand,other brand,other,"
                     "कोई और वाला,कोई और वाली,कोई और,कोई दूसरा,कोई दूसरी,और कोई,और कौन सा,और कौन सी,दूसरा वाला,दूसरी वाली,दूसरा,दूसरी,दूसरे,कोई अलग,अलग वाला,डिफरेंट")
SHOW_ME = _phrases("dikhao,dikha do,dikhaiye,dikhana,dikha dijiye,show me,show,दिखाओ,दिखा दो,दिखाइए,दिखाइये,दिखाना,दिखा दीजिए")
WHICH = [*SHOW_ME, *_phrases("kaun kaun sa,kaun kaun se,kaun kaun si,kaun sa,kaun si,kaun se,kaunsa,kaunsi,kaunse,konsa,konsi,konse,kon sa,kon si,kya kya,which all,which,"
                             "what kind of,what,कौन कौन सा,कौन कौन से,कौन कौन सी,कौन सा,कौन सी,कौन से,कौनसा,कौनसी,कौनसे,क्या क्या")]
THIS_NOT = _phrases(",".join(f"{this} {no}" for this in ("yeh", "ye", "yah", "yeh wala", "ye wala", "yeh wali", "ye wali", "isko", "ise")
                             for no in ("nahi chahiye", "nahin chahiye", "nahi", "nahin", "mat do", "mat dena", "mat", "hata do", "hatao"))
                    + "," + ",".join(f"{this} {no}" for this in ("यह", "ये", "यह वाला", "ये वाला", "यह वाली", "ये वाली", "इसको", "इसे")
                                     for no in ("नहीं चाहिए", "नहीं", "मत दो", "मत देना", "मत", "हटा दो", "हटाओ"))
                    + ",iski jagah,iske badle,instead of this,instead,not this one,not this,इसकी जगह,इसके बदले")
NOT_WANTED = _phrases("nahi chahiye,nahin chahiye,nahi lena,mat dena,mat do,नहीं चाहिए,नहीं लेना,मत देना,मत दो")
# The product touched or mentioned last: "yeh do de do", "isko do kar do", "yeh wala hata do", "iska daam kya hai"
WITH_THIS = _phrases("iske saath mein,iske saath,iske sath,is ke saath,is ke sath,along with this,with this,इसके साथ में,इसके साथ,इस के साथ")
THIS_ONE = _phrases("yeh wala,yeh wali,yeh wale,ye wala,ye wali,ye wale,yah wala,yah wali,is wale ko,is wali ko,is wale ka,is wali ka,is wale,is wali,yeh,ye,yah,"
                    "isko,ise,isse,isme se,isme,iska,iski,iske,this one,this,"
                    "यह वाला,यह वाली,यह वाले,ये वाला,ये वाली,ये वाले,इस वाले को,इस वाली को,इस वाले का,इस वाली का,इस वाले,इस वाली,यह,ये,"
                    "इसको,इसे,इससे,इसमें से,इसमें,इसका,इसकी,इसके")
ONLY_THAT = _words("hi ही")  # "amul hi chahiye"
# Everyday words: never "X is not sold here"
ORDINARY = NOT_ASKING | QUESTION | AROUND | TOOK | {w for ps in (DONE, THANKS, REPEAT, WAIT, DISCOUNT, PAY, OTHER_ONE, WHICH, WEEKLY, USUAL, LAST_TIME)
                                                    for p in ps for w in p} | _words(
    "har kal parso subah shaam raat din roz abhi baad pehle sunao gaana kahani joke madad help achhe theek bye alvida chalo chalta chalti jaldi der "
    "pata nahin maloom samajh bolna bol raha rahi rahe ho hota hoti hona tum aap tera teri tumhara naam kaisa kaisi kaise aisa waisa sach jhooth "
    "pehla pehli pahla pahli doosra doosri dusra dusri teesra teesri tisra tisri aakhri first second third पहला पहली दूसरा दूसरी तीसरा तीसरी आखिरी "
    "milake milakar dunga dungi denge stock ready khatam again today tomorrow morning evening know think want need good bye robot computer "
    "मिलाके मिलाकर दूँगा दूँगी स्टॉक रेडी खत्म हर कल परसों सुबह शाम रात दिन रोज़ अभी बाद पहले सुनाओ गाना कहानी मदद अच्छे ठीक बाय अलविदा चलो चलता चलती जल्दी देर पता मालूम समझ बोलना बोल "
    "रहा रही रहे हो होता होती होना तुम आप तेरा तेरी तुम्हारा नाम कैसा कैसी कैसे ऐसा वैसा सच झूठ") - _words("good रोटी")
STORE = [(topic, _phrases(p)) for topic, p in [
    ("requests", "log kya maang,log kya mang,log kya kya maang,log kya kya mang,graahak kya maang,grahak kya mang,grahak kya maang,customer kya maang,customer kya mang,customers kya maang,"
                 "kya maang rahe,kya mang rahe,kya kya maang rahe,kya kya mang rahe,people asking for,customers asking for,people ask for,customers ask for,"
                 "लोग क्या मांग,लोग क्या क्या मांग,ग्राहक क्या मांग,कस्टमर क्या मांग,क्या मांग रहे,क्या क्या मांग रहे"),
    ("due_today", "kaun aayega,kaun aane wala,kaun aane wale,kaun aa raha,kaun kaun aayega,kaun kaun aane wala,kaun kaun aa raha,due today,who is coming,who comes today,who is due,"
                  "कौन आएगा,कौन आयेगा,कौन आने वाला,कौन आने वाले,कौन आ रहा,कौन कौन आएगा,कौन कौन आने वाला,कौन कौन आ रहा"),
    ("missed", "missed,miss hua,miss hui,nahi mila,nahi de paye,nahi bech,nahin bech,nahi bika,nahin bika,khali haath,could not sell,couldn t sell,not able to sell,lost sales,"
               "मिस,नहीं मिला,नहीं दे पाए,नहीं बेच,नहीं बिका,खाली हाथ"),
    ("reorders", "reorder,reorders,supplier,suppliers,mangwana,mangana,ji ka order,ji ke order,ji ko order,ji ka message,ji ko message,"
                 "रीऑर्डर,सप्लायर,मंगवाना,मंगाना,जी का ऑर्डर,जी के ऑर्डर,जी को ऑर्डर,जी का मैसेज,जी को मैसेज"),
    ("low_stock", "low stock,stock kam,kam stock,stock mein kya kam,kya khatam,kya kam,running low,running out,out of stock,"
                  "स्टॉक कम,कम स्टॉक,लो स्टॉक,क्या खत्म,क्या कम"),
    ("sales", "bikri,sale,sales,kamai,kitna becha,kitna bika,galla,kitne ka bika,kitna maal bika,did we sell,have we sold,we sell today,kitne bill,how many bills,बिक्री,सेल,कमाई,कितना बेचा,कितना बिका,कितने का बिका,कितने बिल,गल्ला"),
]]
ENGLISH = _words("any which show i we want need please give me get the and add remove take can could have would like my what how is are make it "
                 "last time some something breakfast sell else what's for with of two three four five six ten yes no cancel order hello same usual only who when")
HINGLISH = (_words("bhaiya bhai didi behenji bahenji behanji ji haan nahi aur hai hain wala wali woh do teen char chaar paanch ek dena chahiye hata nikal kar de "
                   "ka ki ke ko kya pichli baar liya tha mujhe aadha kilo darjan kitna kitni aaj doodh ande cheeni chawal sabun biskut"))

# Devanagari item words -> how `say` spells them. Other words are transliterated letter by letter.
ROMAN = {norm(k): v for k, v in {
    "मैगी": "maggi", "मेगी": "maggi", "मग्गी": "maggi", "मैग्गी": "maggi", "नूडल्स": "noodles", "नूडल": "noodles", "यिप्पी": "yippee", "दूध": "doodh",
    "मिल्क": "milk", "अमूल": "amul", "अमुल": "amul", "मदर": "mother", "डेयरी": "dairy", "डेरी": "dairy", "नंदिनी": "nandini",
    "बिस्किट": "biscuit", "बिस्कुट": "biscuit", "पारले": "parle", "पार्ले": "parle", "गुड": "good", "डे": "day", "मैरी": "marie", "गोल्ड": "gold",
    "बॉर्बन": "bourbon", "चावल": "chawal", "बासमती": "basmati", "आटा": "atta", "आशीर्वाद": "aashirvaad", "दाल": "dal", "अरहर": "arhar",
    "तूर": "toor", "मूंग": "moong", "चना": "chana", "तेल": "tel", "सरसों": "sarson", "चाय": "chai", "पत्ती": "patti", "चीनी": "cheeni",
    "शक्कर": "shakkar", "साबुन": "sabun", "लक्स": "lux", "डेटॉल": "dettol", "लाइफबॉय": "lifebuoy", "चिप्स": "chips", "लेज़": "lays",
    "कुरकुरे": "kurkure", "नमकीन": "namkeen", "भुजिया": "bhujia", "अंडा": "anda", "अंडे": "ande", "अंडों": "ande", "ट्रे": "tray",
    "ब्रेड": "bread", "ब्राउन": "brown", "डबल": "double", "रोटी": "roti", "टाटा": "tata", "रेड": "red", "लेबल": "label",
    "पनीर": "paneer", "दही": "dahi", "घी": "ghee", "मक्खन": "makkhan", "बटर": "butter", "नमक": "namak", "आलू": "aloo", "प्याज": "pyaaz",
    "टमाटर": "tamatar", "शैम्पू": "shampoo", "कोक": "coke", "पेप्सी": "pepsi", "कोलगेट": "colgate", "पानी": "paani", "माचिस": "maachis", "कॉफी": "coffee",
    "हल्दी": "haldi", "मिर्च": "mirch", "मसाला": "masala", "चॉकलेट": "chocolate", "केक": "cake", "सिगरेट": "cigarette",
}.items()}
LETTERS = dict(zip("अआइईउऊऋएऐओऔऑकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहािीुूृेैोौॉ",
                   "a aa i ee u oo ri e ai o au o k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h "
                   "aa i ee u oo ri e ai o au o".split()))


ALL_ITEM_WORDS = set(ROMAN.values())  # what people buy in such a shop, sold here or not
ROMAN_SOUNDS = {}  # sound of a known word -> how `say` spells it
for _w, _say in ROMAN.items():
    ROMAN_SOUNDS.setdefault(sound_hi(_w), _say)
# Words of the sentence, not items: "डाल दो" (put it in) sounds like "दाल"
_SENTENCE = {w for ps in (GIVE, REMOVE, SET, CONFIRM, CANCEL, NEGATION, GREETING, LAST_TIME, USUAL) for p in ps for w in p} | NOISE | QUESTION | set(NUMBERS) | set(UNITS) | MISHEARD


@lru_cache(4096)
def _known(word: str) -> str | None:
    """The `say` of a known item word, also if the recogniser spelled it its own way (मॅगी, मेग्गि, మ్యాగీ)."""
    if word in ROMAN or word in _SENTENCE:
        return ROMAN.get(word)
    heard = sound_hi(word)
    return ROMAN_SOUNDS.get(heard) if len(heard) >= 3 and heard in ROMAN_SOUNDS else \
        next((say for known, say in ROMAN_SOUNDS.items() if sounds_like(heard, known)), None)


def romanise(text: str) -> str:
    """Lowercase Roman version of item words: known words from ROMAN (by spelling, then by sound), the rest letter by letter."""
    return " ".join(w if not DEVANAGARI.search(w) else SPELL.get(w) or _known(w) or _letters(w) for w in norm(text).split())


def _letters(word: str) -> str:
    out = []
    for i, c in enumerate(word):
        nxt = word[i + 1] if i + 1 < len(word) else ""
        out.append("n" if c == "\u0902" else LETTERS.get(c, ""))
        vowel_follows = unicodedata.category(nxt) in ("Mc", "Mn") and nxt != "\u0902" if nxt else True  # no "a" at the end
        if "क" <= c <= "ह" and not vowel_follows:
            out.append("a")
    return "".join(out)


def spoken_word(say: str, heard: str) -> str:
    """How to say the customer's own word in Hindi: a known spelling, or the word they said if they spoke Devanagari."""
    known = {v: k for k, v in reversed([*ROMAN.items(), *SPELL.items()])}
    original = {romanise(w): w for w in norm(heard).split() if DEVANAGARI.search(w)}
    return " ".join(original.get(w) or known.get(w) or w for w in say.split())


def _tokens(text: str) -> list[str]:
    """Normalised words; decimals stay whole and "2kg" becomes "2 kg"."""
    text = re.sub(r"(\d)\.(?=\d)", r"\1xpointx", text)
    out = []
    for w in norm(text).split():
        m = re.fullmatch(r"(\d+(?:xpointx\d+)?)(\D*)", w)
        if m and (not m[2] or m[2] in UNITS):
            out += [m[1].replace("xpointx", "."), *([m[2]] if m[2] else [])]
        else:
            out.append("भैया" if _is_bhaiya(w) else w.replace("xpointx", ""))
    return out


def _is_bhaiya(word: str) -> bool:
    """The recogniser also writes "भैरया"."""
    return word[0] == "भ" and fuzz.ratio(word, "भैया") >= 75


def _number(word: str) -> float | None:
    if word in NUMBERS:
        return NUMBERS[word]
    try:
        return float(word) if word[0].isdigit() else None
    except ValueError:
        return None


def _take(tokens: list[str], phrases: list[list[str]], mark: str | None = None) -> tuple[list[str], bool]:
    """Remove every phrase found (longest first). `mark` is left in its place."""
    out, i, found = [], 0, False
    while i < len(tokens):
        p = next((p for p in phrases if tokens[i : i + len(p)] == p), None)
        if p:
            found, i = True, i + len(p)
            out += [mark] if mark else []
        else:
            out.append(tokens[i])
            i += 1
    return out, found


def _has(tokens: list[str], phrases: list[list[str]]) -> bool:
    return _take(tokens, phrases)[1]


def _only(tokens: list[str], phrases: list[list[str]], filler: list[list[str]] = []) -> bool:
    """True if the sentence has at least one of the phrases, and nothing else but filler."""
    rest, found = _take(tokens, phrases)
    rest, _ = _take(rest, filler)
    return found and all(w in FILLER for w in rest)


def detect_lang(text: str) -> str:
    """"en" only for a really English sentence; Hinglish in Roman letters is "hi"."""
    words, asked = _take(norm(text).split(), DO_YOU)
    if DEVANAGARI.search(text) or any(w in HINGLISH for w in words):
        return "hi"
    return "en" if asked or any(w in ENGLISH for w in words) else "hi"


# ---------- step A: no LLM ----------

LIST_ALL = _phrases(WHAT_IS_THERE)
WITH_TEA = _phrases(next(words for name, _, _, words, _ in NEEDS if name == "tea"))
NEED = [(name, _phrases(words), alone) for name, _, _, words, alone in NEEDS]
SOMETHING = _phrases("kuch,something,anything,कुछ")
AROUND_NEED = _phrases("dikhao,batao,khane ko,khane ka,khane ke liye,peene ke saath,ke liye,mein,accha sa,to eat,khilao,something,anything,for,kuch,koi,kya,loon,loonga,lena,"
                       "दिखाओ,बताओ,खाने को,खाने का,खाने के लिए,के लिए,के लिये,में,कुछ,कोई,क्या,लूँ,लेना")


MENU = {w for p in _phrases("menu,menus,menuu,मेन्यू,मेनू,मेन्यु,मेनु,मीनू,मैन्यू,मैनू") for w in p}
MOVES = {  # the menu on screen, without hands
    "down": _phrases("neeche dikhao,niche dikhao,neeche dikha do,neeche jao,niche jao,neeche karo,niche karo,aur neeche,aur niche,thoda neeche,neeche,niche,scroll karo,scroll down,scroll,aur saamaan dikhao,"
                     "aur saaman dikhao,aur samaan dikhao,aur saman dikhao,aage dikhao,aage ka dikhao,aage badho,agla page,next page,go down,show more,show me more,more items,"
                     "नीचे दिखाओ,नीचे दिखा दो,नीचे जाओ,नीचे करो,और नीचे,थोड़ा नीचे,नीचे,स्क्रॉल करो,स्क्रॉल डाउन,स्क्रॉल,और सामान दिखाओ,आगे दिखाओ,आगे का दिखाओ,आगे बढ़ो,अगला पेज,नेक्स्ट पेज"),
    "up": _phrases("upar dikhao,oopar dikhao,upar dikha do,upar jao,oopar jao,upar karo,oopar karo,wapas upar,aur upar,thoda upar,upar,oopar,scroll up,go up,shuru se dikhao,pehle wala page,"
                   "ऊपर दिखाओ,ऊपर दिखा दो,ऊपर जाओ,ऊपर करो,वापस ऊपर,और ऊपर,थोड़ा ऊपर,ऊपर,स्क्रॉल अप,शुरू से दिखाओ"),
}
CLOSE = _phrases("band karo,band kar do,band kar dijiye,band karein,close karo,close kar do,close it,close,hatao,hata do,hata dijiye,hide karo,hide,"
                 "बंद करो,बंद कर दो,बंद कर दीजिए,बन्द करो,बन्द कर दो,क्लोज़ करो,क्लोज करो,क्लोज कर दो,क्लोज,हटाओ,हटा दो")
BARE_CLOSE = _phrases("band karo,band kar do,close karo,close kar do,close it,बंद करो,बंद कर दो,बन्द करो,बन्द कर दो,क्लोज करो,क्लोज कर दो")
ALL_ITEMS = _phrases("items dikhao,item dikhao,show items,show me items,आइटम दिखाओ,आइटम्स दिखाओ,all items,all the items,all item,all products,all the products,full list,whole list,item list,items list,product list,price list,rate list,all things,everything you have,"
                     "saare items,sare items,saara saamaan,sara saman,saare saamaan,sab items,sab saamaan,sab saman,poora saamaan,pura saamaan,pura saman,poori list,puri list,poora list,"
                     "ऑल आइटम्स,ऑल आइटम,ऑल प्रोडक्ट्स,फुल लिस्ट,आइटम लिस्ट,प्राइस लिस्ट,रेट लिस्ट,सारे आइटम,सारे आइटम्स,सारा सामान,सारे सामान,सब आइटम,सब सामान,पूरा सामान,पूरी लिस्ट")


def names_the_menu(text: str) -> bool:
    """"menu band karo", "neeche dikhao", "scroll down": said to her, also if she does not know that the menu is open."""
    tokens = _tokens(text)
    return _has(tokens, SHOW_ME) or any(w in MENU or w in ("list", "scroll", "लिस्ट", "स्क्रॉल") for w in tokens)


def _what_is_there(tokens: list[str]) -> Turn | None:
    """"kya kya milta hai?" and "kuch meetha": they want to hear what there is. None if the sentence names anything else."""
    chatter = [p for p in CHATTER if p not in TOTAL and p not in DO_YOU and p not in WILL_GET]
    around = [*chatter, *CONFIRM, *SHOW_ME, *[[w] for w in MENU], *_phrases("list,the,ise,isko,इसे,इसको,लिस्ट")]
    for move, phrases in MOVES.items():
        rest, found = _take(tokens, phrases)
        if found and not _left(rest, around):
            return Turn(intent="menu_move", move=move)
    rest, found = _take(tokens, CLOSE)
    if found and not _left(rest, around) and (any(w in MENU or w in ("list", "लिस्ट") for w in tokens) or _has(tokens, BARE_CLOSE)):
        return Turn(intent="menu_move", move="closed")
    rest, found = _take(tokens, LIST_ALL)
    if found and not _left(rest, ASK_AROUND, chatter, CONFIRM, _phrases("aur,sab,aaj,और,सब,आज")):
        return Turn(intent="list")
    # "show full menu", "poora menu dikhao na", "all items dikhao": however it is said, if nothing else is named
    if (any(w in MENU for w in tokens) or _has(tokens, ALL_ITEMS)) and not any(w in NOT for w in tokens) and not _has(tokens, HOW_MUCH) \
            and not any(romanise(w) in ALL_ITEM_WORDS for w in tokens if w not in MENU):
        return Turn(intent="list")
    for name, phrases, alone in NEED:
        rest, found = _take(tokens, phrases)
        if found and (alone or _has(tokens, SOMETHING) or name == "tea" and any(w in QUESTION for w in tokens)) \
                and not any(w in NOT for w in tokens) and not any(_number(w) for w in rest[:-1]) \
                and not _left(rest, GIVE, ASKING, AROUND_NEED, ASK_AROUND, chatter, CONFIRM):
            return Turn(intent="need", items=[Item(say=name)])
    return None


def _nothing_to_ask_a_model(text: str, bill_items: list[str]) -> Turn | None:
    """An order of only things we do not sell ("pepsi aur shampoo de do"), or of one brand of something we do ("monaco biscuit
    de do"): the rules read those well enough."""
    turn = _read_items(text, bill_items)
    if turn.intent not in ("order", "change") or any(i.action != "add" or i.ref or not i.say for i in turn.items):
        return None
    for i in turn.items:
        words = i.say.split()
        heard = spoken_word(i.say, text).split()
        if len(heard) != len(words):
            return None
        gone, kind = find_absent(words, heard), last_kind(words, heard)
        named = [w for w in words if w not in DESCRIBING and w not in _ORDINARY_ROMAN]
        if not (gone and len(named) <= 4 or find_rival(words, heard) and len(named) <= 3 or len(turn.items) == 1 and kind and kind[1] == len(words) and 2 <= len(named) <= 4):
            return None
    return turn

def _enough(tokens: list[str]) -> bool:
    """"bas kar do": stop, not yes."""
    return any(w in ("bas", "बस") for w in tokens) and _only(tokens, KAR_DO)


def quick_parse(text: str, bill_items: list[str] = ()) -> Turn | None:
    """Everything that is never an LLM call: confirm, cancel, a bare "nahi", a greeting, filler, small talk about the order
    ("bas", "UPI chalega", "koi aur doodh dikhao") and questions about a product. None = the sentence says more than that."""
    tokens = _tokens(text)
    while len(tokens) > 2 and tokens[-1] == tokens[-2] and tokens[-1] in ("do", "दो") and tokens[-3] in ("kar", "कर"):
        tokens.pop()  # "haan kar do do": the recogniser doubled the last word. "Make it two" is "do kar do"
    lang = detect_lang(text)
    if asks := _what_is_there(tokens):
        asks.lang = lang
        return asks
    no = [[w] for w in NOT]
    bare_bas = any(w in ("bas", "बस") for w in tokens) and all(w in FILLER or w in NOT for w in _take(tokens, THANKS)[0])
    if bare_bas or _enough(tokens) or _only(tokens, DONE, [*CONFIRM, *THANKS, *no]):  # "haan bas" confirms, "haan bas itna hi" asks once more
        return Turn(intent="done", lang=lang)
    if _only(tokens, REPEAT):
        return Turn(intent="repeat", lang=lang)
    if _only(tokens, WAIT, [*CONFIRM, *no]):
        return Turn(intent="wait", lang=lang)
    if _only(tokens, CANCEL, CANCEL_FILLER):  # first: "haan cancel kar do" has confirm words too
        return Turn(intent="cancel", lang=lang)
    if _only(tokens, CONFIRM):
        return Turn(intent="confirm", lang=lang)
    if _only(tokens, GREETING):
        return Turn(intent="greeting", lang=lang)
    rest = [w for w in _take(_take(tokens, CHATTER)[0], CONFIRM)[0] if w not in NOT]
    if _only(tokens, NEGATION, CONFIRM) or all(w in NOISE for w in rest):  # "haan, ruko" too: never confirm on that
        return Turn(intent="other", lang=lang)
    if special := _special(text, tokens, bill_items):
        special.lang = lang
        return special
    if topic := _store_topic(tokens):
        return Turn(intent="store", lang=lang, store_topic=topic)
    if asked := ask_items(text):
        return Turn(intent="ask", lang=lang, items=[Item(say=say) for say in asked])
    if _has(tokens, WITH_THIS) or _has(tokens, THIS_ONE):
        turn = _read_items(text, bill_items)
        if turn.items and (_has(tokens, WITH_THIS) or any(i.ref == "this" for i in turn.items)):
            return turn
    return _nothing_to_ask_a_model(text, bill_items)


def _store_topic(tokens: list[str]) -> str | None:
    """What the owner asks about the shop. Not with an amount or "de do" in it: that is an order. Not with a product: "maggi nahi
    mila" is a customer's complaint."""
    rest = _take(tokens, SHOW_ME)[0]  # the "do" of "dikha do" is not a 2
    if any(_number(w) is not None for w in rest if w not in ("a", "an")) or _has(rest, GIVE) or any(romanise(w) in ALL_ITEM_WORDS for w in rest):
        return None
    return next((topic for topic, phrases in STORE if _has(tokens, phrases)), None)


def _left(tokens: list[str], *phrases: list[list[str]], drop: set[str] = frozenset()) -> list[str]:
    """The words that say something, after taking these phrases away. A "do" at the end is "give", not 2."""
    for p in phrases:
        tokens = _take(tokens, p)[0]
    if tokens and tokens[-1] in ("do", "दो"):
        tokens = tokens[:-1]
    return [w for w in tokens if w not in NOISE and w not in drop]


def _item_words(words: list[str]) -> bool:
    """1 to 4 words that can be a product: no amount, no "nahi", not an everyday word."""
    return 1 <= len(words) <= 4 and not any(_number(w) is not None and w not in PAV or w in NOT or w in UNITS for w in words) \
        and not all(w in ORDINARY for w in words)


def _special(text: str, tokens: list[str], bill_items: list[str]) -> Turn | None:
    """Sentences that used to be read as an order for a strange product."""
    chatter = [p for p in CHATTER if p not in TOTAL]
    gives, asks = _has(tokens, GIVE) or tokens[-1] in ("do", "दो"), _has(tokens, ASKING)

    # "discount milega?", "thoda kam karo", "UPI chalega?"
    numbers = any(_number(w) is not None and w not in ("a", "an", "ek", "एक") for w in _left(tokens, DISCOUNT, GIVE, SET))
    rest = _left(tokens, PAY, ASKING, GIVE, CONFIRM, chatter, drop=AROUND | QUESTION)
    if _has(tokens, PAY) and not rest:
        return Turn(intent="pay")
    rest = _left(tokens, DISCOUNT, ASKING, GIVE, CONFIRM, chatter, drop=AROUND | QUESTION)
    about_item = len(rest) <= 2 and not gives and any(w in DISCOUNT_WORDS for w in tokens)  # "maggi pe discount milega"
    if _has(tokens, DISCOUNT) and not numbers and (not rest or about_item):
        return Turn(intent="discount")

    # "pichli baar kya liya tha?"
    asked_what = any(w in TELL for w in tokens)
    if asked_what and not _has(tokens, GIVE) and (_has(tokens, LAST_VISIT) or _has(tokens, WEEKLY)) \
            and not _left(tokens, LAST_VISIT, WEEKLY, chatter, drop=TOOK | QUESTION):
        return Turn(intent="recall")

    # "jo har Sunday leta hoon wo de do", "mera usual de do": no item is named
    if not asked_what and (_has(tokens, WEEKLY) or _has(tokens, USUAL)) \
            and not _left(tokens, WEEKLY, USUAL, LAST_TIME, GIVE, CONFIRM, chatter, drop=TOOK):
        return Turn(intent="order", items=[Item(ref="weekly" if _has(tokens, WEEKLY) else "usual")])

    # "koi aur doodh dikhao", "doosra doodh de do", "yeh nahi, doosra"
    if _has(tokens, OTHER_ONE):
        rest = _left(tokens, THIS_NOT, OTHER_ONE, SHOW_ME, GIVE, ASKING, ASK_AROUND, chatter, CONFIRM)
        if not rest or _item_words(rest):
            how = "give" if gives else "show" if _has(tokens, SHOW_ME) or not asks and tokens[-1] not in HAI else "ask"
            return Turn(intent="another", how=how, items=[Item(say=" ".join(rest))] if rest else [])

    # "yeh nahi, nandini de do"
    after, this_not = _take(tokens, THIS_NOT)
    if this_not and not _has(after, REMOVE):
        words = _take(_take(after, GIVE)[0], chatter)[0]
        pairs = _pairs(words[:-1] if words and words[-1] in ("do", "दो") and len(words) > 1 else words)
        if len(pairs) == 1 and _item_words(pairs[0][0]):
            words, n, unit = pairs[0]
            return Turn(intent="replace", items=[Item(say=" ".join(words), qty=n or 0, unit=unit)])

    # "amul hi chahiye"
    at = next((i for i, w in enumerate(tokens) if w in ONLY_THAT), None)
    if at and gives and not _left(tokens[at + 1 :], GIVE, CONFIRM, drop=AROUND):
        rest = _left(tokens[:at], chatter, CONFIRM)
        if _item_words(rest):
            return Turn(intent="insist", items=[Item(say=" ".join(rest))])

    # "yeh nahi chahiye", "mother dairy nahi chahiye" with a bill open
    if bill_items and this_not and _has(tokens, NOT_WANTED) and not _left(after, chatter, CONFIRM):
        return Turn(intent="change", items=[Item(qty=0, action="remove")])
    for p in NOT_WANTED:
        if bill_items and tokens[-len(p) :] == p and _item_words(rest := _left(tokens[: -len(p)], chatter, CONFIRM)) \
                and not any(w in ("aur", "and", "और") for w in tokens) and not _has(tokens[: -len(p)], [*GIVE, *REMOVE, *LAST_TIME]):
            return Turn(intent="change", items=[Item(say=" ".join(rest), qty=0, action="remove")])

    # "iska daam kya hai?", "yeh kitne ka hai"
    if _has(tokens, THIS_ONE) and _has(tokens, HOW_MUCH) and not _has(tokens, TOTAL) \
            and not _left(tokens, THIS_ONE, HOW_MUCH, ASKING, ASK_AROUND, chatter):
        return Turn(intent="price")

    # "kaun sa biscuit hai?", "biscuit dikhao"
    if _has(tokens, WHICH) and not _has(tokens, GIVE) and not _has(tokens, HOW_MUCH) and not any(w in NOT_ASKING - NOISE - CHEAP for w in tokens) and not any(_has(tokens, p) for _, p in STORE):
        rest = _left(tokens, WHICH, ASKING, ASK_AROUND, chatter, CONFIRM, drop=CHEAP)
        if _item_words(rest) and not any(w in QUESTION for w in rest):
            return Turn(intent="browse", items=[Item(say=" ".join(rest))])
    return None


def ask_items(text: str) -> list[str]:
    """The one or two products a sentence asks about ("maggi hai kya", "how much is the bread"), Roman, only the item words.
    [] if it is not a question, or says anything else too: an amount, "de do", "pichli baar", something about the bill."""
    tokens: list[str] = []
    for part in re.split(r"[,;।?!\n]|\.(?!\d)", text):
        tokens += [*_tokens(part), "|"]
    if any(w in NOT_ASKING for w in tokens) or any(_has(tokens, p) for p in (GIVE, REMOVE, LAST_TIME, USUAL, *(p for _, p in STORE))):
        return []
    tokens, asking = _take(tokens, ASKING)
    tokens = _take(tokens, [p for p in CHATTER if p not in TOTAL])[0]
    tokens = [w for w in _take(tokens, CONFIRM)[0] if w not in FILLER]  # "haan, maggi hai kya"
    words = [w for w in tokens if w != "|"]
    bare = not asking and bool(words) and words[-1] in HAI  # "colgate hai?", and the recogniser may leave out the "?"
    if not (asking or bare) or any(w in QUESTION or w in NOT for w in words):
        return []
    if asking and len(tokens) > 1:  # "ek maggi kitne ki hai", "ek kilo cheeni kitne ki hai": the price of one
        tokens = _take(tokens, [[one, u] for one in ("ek", "1", "one", "एक") for u in UNITS] + [[one] for one in ("ek", "1", "one", "एक")])[0]
    items, item = [], []
    for w in _take(tokens, ASK_AROUND)[0] + ["|"]:
        if w in ("|", "aur", "and", "ya", "or", "और", "या"):
            items += [item] if item else []
            item = []
        elif _number(w) is not None and w not in PAV:
            return []
        elif w not in NOISE:
            item.append(w)
    if not 1 <= len(items) <= 2 or any(len(i) > (2 if bare else 4) for i in items):
        return []
    return [romanise(" ".join(i)) for i in items]


DECLINE = _phrases("nahi chahiye,nahin chahiye,nahi,nahin,no,nope,mat do,mat dena,mat karo,mat,rehne do,rahne do,chhodo,chhod do,kuch nahi,"
                   "नहीं चाहिए,नहीं,मत दो,मत देना,मत करो,मत,रहने दो,छोड़ो,छोड़ दो,कुछ नहीं")


def declines(text: str) -> bool:
    """"nahi", "nahi rehne do", "no thanks": a plain no, and nothing else."""
    return _only(_tokens(text), [*_phrases("kuch nahi chahiye,कुछ नहीं चाहिए"), *DECLINE], [*CHATTER, *THANKS])


# These are about the whole bill, also right after an offer. The page's button sends "haan, confirm kar do".
ABOUT_BILL = _words("confirm confirmed pakka done cancel sab order bill कन्फर्म पक्का डन कैंसल कैंसिल रद्द सब ऑर्डर बिल")
OFFER_AROUND = _phrases("i ll take,i will take,le lo,lelo,le lunga,le loonga,sure,dono,both,packet,packets,pack,pouch,"
                        "ले लो,ले लूँगा,दोनों,पैकेट,पैक,पाउच")


def offer_answer(text: str) -> Item | None:
    """The answer to "Kitne doon?": an Item without a name, qty 0 = no. None = the sentence is about something else.
    "haan", "de do" -> 1 with ref "usual" (no number said: as many as was offered); "do de do" -> 2; "aadha kilo" -> 0.5 kg."""
    tokens = _tokens(text)
    while len(tokens) > 2 and tokens[-1] == tokens[-2] and tokens[-1] in ("do", "दो") and tokens[-3] in ("kar", "कर", "de", "दे"):
        tokens.pop()  # a doubled "do", see quick_parse
    if any(w in ABOUT_BILL for w in tokens) or _enough(tokens):
        return None
    if _only(tokens, DECLINE, [*CONFIRM, *_phrases("yeh,ye,wo,woh,यह,ये,वो")]):
        return Item(qty=0)
    numbers, units, said_yes = [], [], False
    for phrases in (OFFER_AROUND, GIVE, CONFIRM):
        tokens, found = _take(tokens, phrases)
        said_yes = said_yes or found
    for w in tokens:
        if (n := _number(w)) is not None and w not in ("a", "an"):
            numbers.append(n)
        elif w in UNITS:
            units.append(UNITS[w])
        elif w not in NOISE:
            return None
    if len(numbers) > 1 or len(units) > len(numbers) or not (numbers or said_yes) or numbers and not 0 < numbers[0] <= 1000:
        return None
    return Item(qty=numbers[0] if numbers else 1, unit=units[0] if units else None, ref=None if numbers else "usual")


ORDINALS = [_phrases(p) for p in (
    "pehla,pehli,pehle,pahla,pahli,first,number one,पहला,पहली,पहले,फर्स्ट", "doosra,doosri,doosre,dusra,dusri,dusre,second,number two,दूसरा,दूसरी,दूसरे,सेकंड",
    "teesra,teesri,tisra,tisri,third,number three,तीसरा,तीसरी,थर्ड", "aakhri,akhri,aakhiri,last,आखिरी,आख़िरी,लास्ट")]


def choice(text: str) -> tuple[int | None, str, Item] | None:
    """The answer to "Kaun sa doon?": (place in the list or None, the name they said, how many; ref "usual" = no number said).
    -1 = the last one. None = not a choice: a question, a "nahi", two things, or nothing that names one."""
    tokens = _tokens(text)
    if any(w in NOT or w in ("aur", "and", "और") for w in tokens) or any(_has(tokens, p) for p in (ASKING, REMOVE, USUAL, WHICH, WITH_THIS)):
        return None
    words = _take(tokens, [*GIVE, *SET, *OFFER_AROUND, *CONFIRM])[0]
    if len(words) > 1 and words[-1] in ("do", "दो"):
        words = words[:-1]  # "good day do" = give
    place = next((i for i, p in enumerate(ORDINALS) if _has(words, p)), None)
    if place is not None:
        words = [w for w in _take(words, ORDINALS[place])[0] if w != "one"]  # "the first one"
    elif _has(tokens, LAST_TIME):
        return None
    numbers = [n for w in words if (n := _number(w)) is not None and w not in ("a", "an") and w not in PAV]
    measure = {i for i in range(1, len(words)) if words[i] in UNITS and _number(words[i - 1]) is not None}  # not the "g" of "parle g"
    units = [UNITS[words[i]] for i in sorted(measure)]
    name = [w for i, w in enumerate(words) if (_number(w) is None or w in PAV) and i not in measure and w not in NOISE]
    if len(numbers) > 1 or len(units) > len(numbers) or numbers and not 0 < numbers[0] <= 1000 or place is None and not name:
        return None
    return None if place is None and len(name) > 4 else (
        -1 if place == 3 else place, " ".join(name), Item(qty=numbers[0] if numbers else 1, unit=units[0] if units else None, ref=None if numbers else "usual"))


SAYS_CONFIRM = _words("confirm confirmed pakka कन्फर्म पक्का")


def says_confirm(text: str) -> bool:
    """"confirm kar do", "pakka kar do" and the page's button ("haan, confirm kar do"): more than a plain "haan"."""
    return any(w in SAYS_CONFIRM for w in _tokens(text))


_CHATTER_ROMAN = sorted({tuple(romanise(" ".join(p)).split()) for p in [*CHATTER, *CONFIRM, *([w] for w in NOT | FILLER if w not in ("ji", norm("जी")))]},
                        key=len, reverse=True)
_NOT_ITEM = {romanise(w) for w in NOISE | set(NUMBERS) | {p[0] for p in MORE}} - {"paav", "pav", "pao", ""}  # pav is bread


_ORDINARY_ROMAN = {romanise(w) for w in ORDINARY} | _NOT_ITEM
_BEFORE_ITEM = {romanise(w) for w in "mera mere koi kuch apna apni hamara yeh ye मेरा मेरे कोई कुछ अपना अपनी हमारा यह ये".split()}


def without_chatter(say: str) -> str:
    """The item words of a `say`, without chatter around them; "" if chatter, numbers and everyday words ("mera", "ho gaya")
    are all there is."""
    words = [w for w in _take(say.split(), [list(p) for p in _CHATTER_ROMAN])[0] if w not in _BEFORE_ITEM]
    return "" if all(w in _ORDINARY_ROMAN or _number(w) is not None and w not in PAV for w in words) else " ".join(words)


# ---------- step C: rules ----------

PAV = ("pav", "paav", "pao", norm("पाव"))
LAST_, USUAL_, REMOVE_, GIVE_ = MARKS = ("<last>", "<usual>", "<remove>", "<give>")
THIS_ = "<this>"  # stands in the place of an item word


def _segments(text: str) -> list[list[str]]:
    """Split on commas, aur, and, और, and sentence ends, without chatter. "ek aur doodh" (one more milk) stays together,
    with its "aur"."""
    out = []
    for part in re.split(r"[,;+&।?!\n]|\.(?!\d)", text):
        seg: list[str] = []
        tokens = _take(_take(_tokens(part), CHATTER)[0], WITH_THIS)[0]
        if tea := next((p for p in WITH_TEA if tokens[: len(p)] == p and _has_item(tokens[len(p) :])), None):
            tokens = tokens[len(tea) :]  # "chai ke saath biscuit de do" is no order for tea
        for w in _take(tokens, THIS_ONE, THIS_)[0]:
            if w in ("aur", "and", "और", "or"):
                lead = [x for x in seg if x not in NOISE and x not in NOT and x != THIS_ and not any(x == p[0] for p in CONFIRM)]
                if len(lead) == 1 and _number(lead[0]) is not None or not lead and THIS_ in seg:  # "yeh aur do de do"
                    seg.append("aur")  # number + aur = "more"
                    continue
                out.append(seg)
                seg = []
            else:
                seg.append(w)
        out.append(seg)
    return [s for s in out if s]


def _has_item(tokens: list[str]) -> bool:
    return any(w not in NOISE and w not in MARKS and w not in NOT and [w] not in MORE and (_number(w) is None or w in PAV) for w in tokens)


def _clauses(segments: list[list[str]]) -> list[tuple[list[str], bool, bool]]:
    """Cut each segment after a verb ("biscuit hata do | ek bread de do") and at "nahi". Returns (tokens with verbs as marks,
    this was turned down, this corrects something said before)."""
    out, correcting = [], False
    for seg in segments:
        for phrases, mark in ((LAST_TIME, LAST_), ([*WEEKLY, *USUAL], USUAL_), (REMOVE, REMOVE_), (GIVE, GIVE_)):
            seg = _take(seg, phrases, mark)[0]
        cur: list[str] = []
        for i, w in enumerate(seg):
            if w in NOT:
                if _has_item(cur):
                    if seg[i + 1 : i + 2] and seg[i + 1] in NOT_THERE:
                        cur = []  # "doodh nahi hai": a remark, not a wish
                    else:
                        out.append((cur, True, False))
                elif not out:
                    correcting = True  # "nahi nahi, teen maggi", "do nahi teen maggi"
                cur = []
                continue
            cur.append(w)
            if w in (REMOVE_, GIVE_) and _has_item(cur) and _has_item(seg[i + 1 :]):
                out.append((cur, False, correcting))
                cur = []
        if cur:
            out.append((cur, False, correcting))
    return out


def _pairs(tokens: list[str]) -> list[tuple[list[str], float | None, str | None]]:
    """(item words, number, unit) in one segment: "do maggi ek doodh" -> two pairs, "doodh 2" -> one."""
    runs: list = []  # ("n", number, unit) and ("w", words) in turn
    for i, w in enumerate(tokens):
        n = _number(w)
        if w in ("a", "an", "pav", "pao", norm("पाव")) and not (i + 1 < len(tokens) and (w in ("a", "an") or tokens[i + 1] in UNITS)):
            n = None  # "pav" alone is bread
        if n is not None:
            if runs and runs[-1][0] == "n" and runs[-1][2] is None:  # "do sau gram", "ek aadha"
                runs[-1] = ("n", runs[-1][1] * n if n == 100 else n, None)
            else:
                runs.append(("n", n, None))
        elif w in UNITS and runs and runs[-1][0] == "n" and runs[-1][2] is None:
            runs[-1] = ("n", runs[-1][1], UNITS[w])
        elif w in NOISE:
            continue
        elif runs and runs[-1][0] == "w":
            runs[-1][1].append(w)
        else:
            runs.append(("w", [w]))
    if runs and runs[0][0] == "w" and runs[-1][0] == "n":  # item first: "maggi do", "maggi 2 doodh 1"
        runs = [r for i in range(0, len(runs), 2) for r in (runs[i + 1], runs[i])]
    out, num = [], None
    for r in runs:
        if r[0] == "n":
            num = r
        else:
            out.append((r[1], num[1] if num else None, num[2] if num else None))
            num = None
    if num:
        out.append(([], num[1], num[2]))
    return out


def rule_parse(text: str, bill_items: list[str] = ()) -> Turn:
    """The whole job without a model. Less clever than one: unknown words become the item."""
    return quick_parse(text, bill_items) or _read_items(text, bill_items)


def _read_items(text: str, bill_items: list[str] = ()) -> Turn:
    """rule_parse for a sentence that quick_parse does not know."""
    lang, heard = detect_lang(text), _tokens(text)
    all_tokens = _take(heard, CHATTER)[0]
    if _has(heard, DO_YOU) and not _has(all_tokens, GIVE):
        return Turn(intent="other", lang=lang)  # "do you have two maggi": a question is never an order
    numbers = any(_number(w) is not None for w in _take(all_tokens, GIVE + SET + REMOVE)[0] if w not in ("a", "an"))
    for topic, phrases in STORE:
        if not numbers and _has(heard, phrases):
            return Turn(intent="store", lang=lang, store_topic=topic)
    if not numbers and (any(w in QUESTION for w in all_tokens) or _has(all_tokens, WHETHER)):
        return Turn(intent="other", lang=lang)

    on_bill = {w for name in bill_items for w in norm(name).split()}
    found = []  # (words, number, unit, action, ref, segment had a verb)
    refused = None  # the item a "nahi" just turned down
    for seg, turned_down, correcting in _clauses(_segments(text)):
        last, usual, remove, give = (m in seg for m in MARKS)
        seg, more = _take([w for w in seg if w not in MARKS], MORE)
        before_set = seg
        seg, set_ = _take(seg, SET)
        if not remove and not set_ and not give and len(seg) > 1 and seg[-1] in ("do", "दो"):
            seg, give = seg[:-1], True  # "maggi do" = give Maggi; "maggi do kar do" above = make it two
        # Confirm words are never part of an item: "haan, do kar do"
        seg = _take(seg, [p for p in CONFIRM if p[0] not in ("kar", "कर")])[0]
        pairs = _pairs(seg)
        if refused and len(pairs) == 1 and pairs[0][1] is not None and romanise(" ".join(pairs[0][0])) in ("", romanise(" ".join(refused[0]))):
            pairs, correcting = [(refused[0], *pairs[0][1:])], True  # "maggi do nahi teen", "do maggi nahi teen maggi"
            if refused in found:
                found.remove(refused)
        refused = None
        if any(THIS_ in words for words, _, _ in pairs):
            verb = give or set_ or remove or more or turned_down or correcting
            counted = _number(seg[-1]) is not None  # "yeh teen", but not "yeh 50 ka hai"
            for words, n, unit in [p for p in pairs if p[0] == [THIS_]]:
                if (verb or counted) and (n is not None or remove or turned_down or len(pairs) == 1):
                    action = "remove" if remove or turned_down else "set" if n is not None and not more else "add"
                    qty = n if n is not None else 1 if more and action == "add" else 0
                    found.append([words, qty, unit, action, "this", True])
            pairs = [([w for w in words if w != THIS_], n, unit) for words, n, unit in pairs if words != [THIS_]]  # "yeh maggi do de do"
            if not pairs:
                continue
        if (last or usual) and not pairs:
            pairs = [([], None, None)]
        for words, n, unit in pairs:
            if n is not None and len(words) == 1 and words[0] in MISHEARD:
                words = ["maggi"]
            correct = correcting and n is not None and not more and not remove and bool(bill_items)
            if not words and not (last or usual or set_ or remove or correct):
                continue
            action = "remove" if remove or turned_down else "set" if correct else "add"
            if set_ and n is not None and not remove:
                # "doodh do kar do" = make it two. "do maggi kar do" is an order, unless Maggi is on the bill.
                number_last = before_set != seg and bool(words) and seg and _number(seg[-1]) is not None
                if not words or number_last or on_bill & {*words, *romanise(" ".join(words)).split()}:
                    action = "set"
            found.append([words, n, unit, action, "last_time" if last else "usual" if usual else None,
                          give or set_ or remove or turned_down])
            if turned_down:
                refused = found[-1]
                if not bill_items:  # nothing to take off
                    found.pop()
    # "biscuit aur doodh hata do": the verb at the end also covers bare items before it
    for i in range(len(found) - 2, -1, -1):
        if found[i + 1][3] == "remove" and found[i][1] is None and not found[i][5] and bill_items:
            found[i][3], found[i][5] = "remove", True

    items = [Item(say="" if ref == "this" else romanise(" ".join(w)), qty=n if n is not None else (0 if action == "remove" else 1),
                  unit=unit, action=action, ref=ref) for w, n, unit, action, ref, _ in found]
    # A long sentence with one "item", no number, no verb like "dena" and no "pichli baar" is just talk
    length = len(heard) if items and len(items[0].say.split()) > 1 else len([w for w in all_tokens if w not in FILLER])
    chatty = len(items) == 1 and length > 5 and not numbers and not found[0][5] and not items[0].ref
    if not items or chatty:
        return Turn(intent="other", lang=lang)
    change = bool(bill_items) or any(i.action != "add" for i in items)
    return Turn(intent="change" if change else "order", lang=lang, items=items)


# ---------- step B: the LLM ----------

SYSTEM_PROMPT = """Turn one sentence from an Indian grocery counter into JSON only. Omit null fields.
{"intent":"order|change|confirm|cancel|store|greeting|other","lang":"hi|en","items":[{"say","qty","unit":"kg|g|l|ml|dozen|null","action":"add(default)|remove|set","ref":"last_time|usual|null"}],"store_topic":"sales|low_stock|reorders|due_today|missed|null"}
say: only the item words, lowercase Roman, not translated (दूध = doodh).
qty: default 1, aadha 0.5, ek darjan = 1 dozen. "do" before an item is 2; in "de do", "kar do" it is a verb. "X do kar do": set X to 2. "do X kar do": add.
hata do, rehne do: remove, qty 0 if no number.
change: edits the bill. store: owner asks about the shop. Questions, chat: other.
lang: en only for real English.
"दो मैगी और आधा किलो चीनी" {"intent":"order","lang":"hi","items":[{"say":"maggi","qty":2},{"say":"cheeni","qty":0.5,"unit":"kg"}]}
"pichli baar wala biscuit, do ande de do" {"intent":"order","lang":"hi","items":[{"say":"biscuit","qty":1,"ref":"last_time"},{"say":"ande","qty":2}]}
"sabun hata do, ek chai" {"intent":"change","lang":"hi","items":[{"say":"sabun","qty":0,"action":"remove"},{"say":"chai","qty":1}]}
"how much did we sell today" {"intent":"store","lang":"en","items":[],"store_topic":"sales"}"""
MODEL_INTENTS = ("order", "change", "confirm", "cancel", "ask", "store", "greeting", "other")
PROMPT_VERSION = hashlib.sha1(SYSTEM_PROMPT.encode()).hexdigest()[:8]  # a new prompt never reads old cache entries


def _providers() -> list[dict]:
    names = os.getenv("PARSER_MODELS") or os.getenv("GROQ_MODELS") or ""
    main = openai.AsyncOpenAI(base_url=os.getenv("OPENAI_BASE_URL"), api_key=os.getenv("OPENAI_API_KEY") or "none",
                              max_retries=0, timeout=MODEL_TIMEOUT)
    out = [{"model": m.strip(), "client": main} for m in names.split(",") if m.strip()]
    if os.getenv("FALLBACK_API_KEY") and os.getenv("FALLBACK_MODEL"):
        out.append({"model": os.getenv("FALLBACK_MODEL"), "fallback": True,
                    "client": openai.AsyncOpenAI(base_url=os.getenv("FALLBACK_BASE_URL"), api_key=os.getenv("FALLBACK_API_KEY"),
                                                 max_retries=0, timeout=MODEL_TIMEOUT)})
    return out


def _model_kwargs(p: dict) -> dict:
    if p.get("fallback"):
        return {"max_tokens": 1024}  # Gemma has no JSON mode
    kw: dict = {"max_tokens": 700, "response_format": {"type": "json_object"}}
    if "gpt-oss" in p["model"]:
        kw["extra_body"] = {"reasoning_effort": "low"}
    return kw


def read_reply(content: str | None, text: str, bill_items: list[str] = ()) -> Turn:
    """Model output -> Turn. Raises ValueError (pydantic's too) if it is not usable."""
    s = re.sub(r"<(think|thought|reasoning)>.*?</\1>", "", content or "", flags=re.S | re.I)
    s = re.sub(r"^.*</(think|thought|reasoning)>", "", s, flags=re.S | re.I)  # closing tag without an opening one
    m = re.search(r"\{.*\}", s, re.S)  # also drops code fences
    if not m:
        raise ValueError("no JSON in the reply")
    data = json.loads(m.group(0))
    data["items"] = [{k: v for k, v in i.items() if v is not None} for i in data.get("items") or []]
    turn = Turn.model_validate({k: v for k, v in data.items() if v is not None})
    if turn.intent not in MODEL_INTENTS:
        raise ValueError(f"intent {turn.intent} is not for models")
    # Cheap checks that do not need a model
    for i in turn.items:
        if i.ref not in ("last_time", "usual"):
            i.ref = None  # the others are only for the rules
    if DEVANAGARI.search(text):
        turn.lang = "hi"
    if not any(_number(w) is not None for w in _take(_tokens(text), REMOVE + GIVE + SET)[0] if w not in ("a", "an")):
        for i in turn.items:
            if i.action == "remove":
                i.qty = 0  # no number said: the whole line
    said = {_number(w) for w in _tokens(text)}
    for i in turn.items:
        if i.unit == "dozen" and i.qty >= 12 and i.qty % 12 == 0 and i.qty not in said:
            i.qty = int(i.qty // 12)  # "ek darjan" read as 12 dozen: that would bill 144 eggs
    if bill_items and turn.intent in ("order", "change") and all(i.action != "remove" for i in turn.items):
        # Models sometimes miss "biscuit rehne do" next to an order, and the customer would pay for it
        missed = [i for i in rule_parse(text, bill_items).items if i.action == "remove" and i.say]
        turn.items = [*missed, *(i for i in turn.items if i.say not in {m.say for m in missed})]
    if turn.intent in ("confirm", "cancel", "greeting", "other") and turn.items:
        turn.intent = "change"  # never confirm or drop a bill when items were mentioned too
    if turn.intent in ("order", "change", "ask") and not turn.items:
        turn.intent = "other"
    if turn.intent == "store" and not turn.store_topic:
        turn.intent = "other"
    return turn


class Parser:
    """Keeps the rate-limit state between turns, so one instance should live as long as the app."""

    def __init__(self, providers: list[dict] | None = None):
        self._providers = providers
        self._skip_until: dict[str, float] = {}

    @property
    def providers(self) -> list[dict]:
        if self._providers is None:
            self._providers = _providers()
        return self._providers

    @staticmethod
    def cache_path() -> Path:
        return Path(os.getenv("PARSE_CACHE_FILE") or ROOT / "data" / "parse_cache.json")

    @staticmethod
    def cache_key(text: str, bill_items: list[str]) -> str:
        # _tokens, not norm: "1.5 kg" and "15 kg" must not share an entry
        return "|".join([PROMPT_VERSION, " ".join(_tokens(text)), ",".join(sorted(bill_items))])

    async def parse(self, text: str, bill_items: list[str] = ()) -> ParseResult:
        t0 = time.perf_counter()
        bill_items = list(bill_items)

        def result(turn: Turn, source: str, **kw) -> ParseResult:
            return ParseResult(turn, source, ms=round((time.perf_counter() - t0) * 1000), **kw)

        if quick := quick_parse(text, bill_items):
            return result(quick, "rules")
        if (os.getenv("PARSER_MODE") or "auto").lower() == "rules":
            return result(rule_parse(text, bill_items), "rules")
        key = self.cache_key(text, bill_items)
        if hit := llm_budget.read_json(self.cache_path()).get(key):
            return result(Turn.model_validate(hit), "cache")

        errors: list[str] = []
        for p in self.providers:
            left = TOTAL_TIMEOUT - (time.perf_counter() - t0)
            if left <= 0.2:
                errors.append("out of time")
                break
            model = p["model"]
            if time.monotonic() < self._skip_until.get(model, 0):
                errors.append(f"{model}: skipped after a 429")
                continue
            if not llm_budget.available(model):
                errors.append(f"{model}: daily cap reached")
                continue
            try:
                turn, tokens = await asyncio.wait_for(self._ask(p, text, bill_items), min(MODEL_TIMEOUT, left))
            except Exception as e:  # noqa: BLE001  whatever went wrong, the next model or the rules answer
                if isinstance(e, openai.RateLimitError):
                    self._skip_until[model] = time.monotonic() + _retry_after(e)
                errors.append(f"{model}: {type(e).__name__}: {str(e)[:160]}")
                continue
            with llm_budget.edit_json(self.cache_path()) as cache:
                cache[key] = turn.model_dump()
            return result(turn, "llm", model=model, tokens=tokens, errors=errors)
        return result(rule_parse(text, bill_items), "fallback", errors=errors)

    async def _ask(self, p: dict, text: str, bill_items: list[str]) -> tuple[Turn, dict]:
        user = f"Open bill: {', '.join(bill_items)}\n{text}" if bill_items else text
        llm_budget.record(p["model"])
        resp = await p["client"].chat.completions.create(
            model=p["model"], temperature=0,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}], **_model_kwargs(p))
        u = resp.usage
        tokens = {"prompt": getattr(u, "prompt_tokens", 0) or 0, "completion": getattr(u, "completion_tokens", 0) or 0}
        return read_reply(resp.choices[0].message.content, text, bill_items), tokens


def _retry_after(e: openai.RateLimitError) -> float:
    try:
        return max(MIN_SKIP, float(e.response.headers.get("retry-after")))
    except (TypeError, ValueError, AttributeError):
        return MIN_SKIP
