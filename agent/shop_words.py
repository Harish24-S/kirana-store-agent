"""Words for shopping here: what the shop's goods are called in general, what people ask for that it does not keep, and how they
ask what there is. Only words and how to look them up: no prices, no stock, no replies.

A word list is "roman words | Devanagari words", comma-separated. Words the parser drops ("ka", "ki") are left out.
"""
from common.text import closeness, norm, sound_hi, sounds_like


def _list(s: str) -> list[tuple[str, ...]]:
    return [tuple(norm(p).split()) for p in s.replace("|", ",").split(",") if p.strip()]


# ---------- what we sell, in general words ----------

KINDS = {  # category in the database -> its general words, never a brand. The order is the one she lists them in.
    "milk": "doodh, dudh, milk | दूध, मिल्क",
    "bread": "bread, breads, double roti, pav, paav, pao | ब्रेड, डबल रोटी, पाव",
    "eggs": "anda, ande, egg, eggs | अंडा, अंडे, अंडों, एग, एग्स",
    "noodles": "noodle, noodles, nudals | नूडल, नूडल्स",
    "biscuit": "biscuit, biscuits, biskut, biskit, biscut, cookies | बिस्किट, बिस्कुट, बिस्किट्स, कुकीज",
    "tea": "chai, chai patti, patti, tea, chaipatti | चाय, चाय पत्ती, पत्ती, चायपत्ती, टी",
    "atta": "atta, aata, flour | आटा",
    "dal": "dal, daal, daale, lentils | दाल, दालें",
    "soap": "sabun, saabun, soap, soaps | साबुन, सोप",
    "snacks": "chips, namkeen, snacks, snack | चिप्स, नमकीन, स्नैक्स",
    "rice": "chawal, chaawal, rice | चावल, राइस",
    "sugar": "cheeni, chini, shakkar, sugar | चीनी, शक्कर, शुगर",
    "oil": "tel, oil | तेल, ऑयल",
}
KIND_OF = {p: kind for kind, words in KINDS.items() for p in _list(words)}

# Brands we do not have, of a kind we do. Alone they are enough: "oreo hai kya" gets the biscuits we have.
RIVALS = {
    "biscuit": "oreo, monaco, hide and seek, hide seek, hide, seek, krackjack, crack jack, dark fantasy, jim jam, little hearts, milano, unibic, digestive, mcvities | "
               "ओरियो, मोनाको, मोनैको, हाइड एंड सीक, हाइड, सीक, क्रैकजैक, डार्क फैंटेसी, जिम जैम, लिटिल हार्ट्स, मिलानो, यूनिबिक, डाइजेस्टिव",
    "noodles": "wai wai, waiwai, chings, ching, knorr | वाई वाई, वाय वाय, चिंग्स, नॉर",
    "snacks": "bingo, pringles, doritos, cheetos, balaji, bikaji, mad angles, too yumm | बिंगो, प्रिंगल्स, डोरिटोस, चीटोस, बालाजी, बीकाजी, मैड एंगल्स",
    "soap": "dove, pears, santoor, cinthol, hamam, margo, medimix, rin, liril, savlon, mysore sandal | डव, पियर्स, संतूर, सिंथोल, हमाम, मार्गो, मेडिमिक्स, रिन, लिरिल, सैवलॉन, मैसूर सैंडल",
    "tea": "taj mahal, tajmahal, wagh bakri, tetley, lipton | ताज महल, ताजमहल, वाघ बकरी, टेटली, लिप्टन",
    "atta": "annapurna, rajdhani | अन्नपूर्णा, राजधानी",
    "oil": "sundrop, emami | सनड्रॉप, इमामी",
}
RIVAL_OF = {p: kind for kind, words in RIVALS.items() for p in _list(words)}

# Around a product's name and never a brand: "accha biscuit", "chhota packet", "bachchon ke liye biscuit"
DESCRIBING = {w for p in _list(
    "accha, acha, achha, achhe, acche, acchi, achhi, badhiya, best, good, nice, sasta, sasti, saste, mehnga, mehngi, mahanga, chhota, chhoti, chhote, chota, choti, chote, "
    "bada, badi, bade, wala, wali, wale, packet, packets, pack, pouch, dabba, dibba, box, bottle, fresh, taza, taaza, naya, nayi, purana, asli, pure, "
    "garam, meetha, meethi, mitha, teekha, plain, normal, simple, regular, family, size, full, half, mini, small, big, large, cheap, cheapest, tasty, khula, loose, "
    "khilao, khilana, pilao, lao, laao, laana, "
    "liye, saath, sath, bachchon, bachcho, bachche, bacchon, ghar, mehmaan, mehmano, kids, home, koi, kuch, some, any, zaroor, jaldi, other, brand, company, kisi, "
    "अच्छा, अच्छे, अच्छी, बढ़िया, बेस्ट, सस्ता, सस्ती, सस्ते, महंगा, महंगी, छोटा, छोटी, छोटे, बड़ा, बड़ी, बड़े, वाला, वाली, वाले, पैकेट, पैकिट, पैक, पाउच, डब्बा, डिब्बा, "
    "बॉक्स, बोतल, फ्रेश, ताज़ा, नया, नई, पुराना, असली, प्योर, गरम, मीठा, मीठी, तीखा, प्लेन, नॉर्मल, सिंपल, रेगुलर, फैमिली, साइज, फुल, हाफ, मिनी, खुला, "
    "खिलाओ, खिलाना, पिलाओ, लाओ, लाना, "
    "लिए, लिये, साथ, बच्चों, बच्चे, घर, मेहमान, मेहमानों, कोई, कुछ, जल्दी, ब्रांड, कंपनी, किसी") for w in p}

# How the recogniser's Devanagari is written in captions: names that are not in the parser's ROMAN table
SPELL = {norm(k): v for k, v in {
    "मोनाको": "monaco", "मोनैको": "monaco", "वाई": "wai", "वाय": "wai", "ताज": "taj", "ताजमहल": "tajmahal", "महल": "mahal", "बिंगो": "bingo", "रिन": "rin",
    "पतंजलि": "patanjali", "गोकुल": "gokul", "सनफीस्ट": "sunfeast", "ओरियो": "oreo", "हाइड": "hide", "एंड": "and", "सीक": "seek", "मसूर": "masoor", "उड़द": "urad", "राजधानी": "rajdhani",
    "संतूर": "santoor", "पियर्स": "pears", "डव": "dove", "हमाम": "hamam", "मार्गो": "margo", "सिंथोल": "cinthol", "वाघ": "wagh", "बकरी": "bakri", "सोसाइटी": "society",
    "चिंग्स": "chings", "नॉर": "knorr", "अंकल": "uncle", "प्रिंगल्स": "pringles", "बालाजी": "balaji", "क्रैकजैक": "krackjack", "टाइगर": "tiger", "मल्टीग्रेन": "multigrain",
}.items()}


# ---------- what we do not sell ----------

GROCERIES = [  # a shop like this could keep it: saved for the owner under the first Roman name. Brands first, because "colgate
    # toothpaste" is a wish for Colgate.
    "colgate, colget | कोलगेट", "pepsodent | पेप्सोडेंट", "sensodyne | सेंसोडाइन", "close up, closeup | क्लोज अप, क्लोजअप",
    "pepsi | पेप्सी", "coca cola, coke, coca | कोका कोला, कोक, कोकाकोला", "thums up, thumbs up | थम्स अप, थम्सअप", "sprite | स्प्राइट", "fanta | फैंटा",
    "limca | लिम्का", "maaza, maza | माज़ा", "frooti | फ्रूटी", "7up | सेवनअप", "red bull, redbull | रेड बुल",
    "surf excel, surf | सर्फ एक्सेल, सर्फ़", "ariel | एरियल", "tide | टाइड", "ghadi detergent | घड़ी डिटर्जेंट", "wheel detergent, nirma | निरमा",
    "vim bar, vim | विम बार, विम", "harpic | हार्पिक", "lizol | लाइज़ोल", "colin | कॉलिन",
    "clinic plus | क्लिनिक प्लस", "sunsilk | सनसिल्क", "dove shampoo | डव शैंपू", "head shoulders | हेड शोल्डर्स",
    "horlicks | हॉर्लिक्स", "bournvita | बॉर्नविटा, बोर्नविटा", "complan | कॉम्प्लान", "boost | बूस्ट", "nescafe | नेस्कैफे, नेस्कैफ़े", "bru | ब्रू",
    "dairy milk, cadbury | डेयरी मिल्क, कैडबरी", "kitkat, kit kat | किटकैट", "5 star, five star | फाइव स्टार",
    "everest masala, mdh masala, mdh, everest | एवरेस्ट मसाला, एवरेस्ट, एमडीएच", "bisleri | बिसलेरी", "all out, good knight, mortein | ऑल आउट, गुड नाइट, मॉर्टिन",
    "whisper, stayfree, sanitary pad, sanitary pads, pads | व्हिस्पर, स्टेफ्री, सैनिटरी पैड, पैड", "pampers, huggies, diaper, diapers | पैंपर्स, हगीज़, डायपर",
    "toothpaste, tooth paste, manjan, dant manjan | टूथपेस्ट, टूथ पेस्ट, मंजन, दंत मंजन", "toothbrush, tooth brush | टूथब्रश, टूथ ब्रश",
    "shampoo, shampu, shampo | शैंपू, शैम्पू, शेम्पू", "conditioner | कंडीशनर", "face wash, facewash | फेस वॉश, फेसवॉश", "handwash, hand wash | हैंडवॉश, हैंड वॉश",
    "hair oil, baal tel, nariyal tel, coconut oil, parachute | हेयर ऑयल, नारियल तेल, नारियल का तेल, पैराशूट",
    "cream, fair lovely | क्रीम", "powder, talcum powder | पाउडर, टैल्कम पाउडर", "razor, blade | रेज़र, ब्लेड", "tissue, tissue paper | टिशू, टिशू पेपर",
    "detergent, washing powder, kapde dhone sabun, kapde dhone powder | डिटर्जेंट, वॉशिंग पाउडर, कपड़े धोने साबुन, कपड़े धोने पाउडर",
    "dishwash, bartan sabun, bartan dhone sabun | डिशवॉश, बर्तन साबुन, बर्तन धोने साबुन", "phenyl, finail | फिनाइल", "jhaadu, jhadu, broom | झाड़ू", "pocha, mop | पोछा",
    "namak, salt, tata salt, tata namak | नमक, साल्ट, टाटा नमक, टाटा साल्ट",
    "pyaaz, pyaj, pyaz, onion, onions, kanda | प्याज़, प्याज, कांदा, अनियन", "aloo, aaloo, alu, potato, potatoes | आलू, पोटैटो", "tamatar, tomato, tomatoes | टमाटर, टोमैटो",
    "adrak, ginger | अदरक", "lehsun, lahsun, garlic | लहसुन", "nimbu, lemon | नींबू, नीबू", "mirchi, mirch, lal mirch, hari mirch, chilli, red chilli | मिर्ची, मिर्च, लाल मिर्च, हरी मिर्च",
    "dhaniya, dhania, coriander | धनिया", "sabzi, sabji, vegetables | सब्ज़ी, सब्जी", "phal, fruit, fruits | फल, फ्रूट", "kela, kele, banana, bananas | केला, केले", "seb, apple, apples | सेब",
    "paneer, panir | पनीर", "ghee, desi ghee, ghi | घी, देसी घी", "butter, makkhan, makhan | बटर, मक्खन", "dahi, curd, yogurt | दही, कर्ड", "cheese | चीज़", "lassi | लस्सी",
    "chaas, chhaas, buttermilk | छाछ, मट्ठा", "milk powder, doodh powder | मिल्क पाउडर, दूध पाउडर", "ice cream, icecream, kulfi | आइसक्रीम, आइस क्रीम, कुल्फी",
    "cold drink, cold drinks, colddrink, soft drink, soda, kuch thanda, thanda | कोल्ड ड्रिंक, कोल्ड ड्रिंक्स, कोल्डड्रिंक, सोडा, कुछ ठंडा, ठंडा",
    "juice, real juice | जूस", "paani, pani, pani bottle, paani bottle, water, water bottle, mineral water | पानी, पानी बोतल, वॉटर, मिनरल वॉटर",
    "coffee, kaufi | कॉफी, कॉफ़ी", "chocolate, chocolates, choclate, choco | चॉकलेट", "toffee, toffees, candy, chocolate toffee | टॉफी, टॉफ़ी, कैंडी", "chewing gum, chingum | च्युइंग गम, चिंगम",
    "cake, cakes, pastry | केक, पेस्ट्री", "rusk, toast | रस्क, टोस्ट", "jam | जैम", "ketchup, sauce, tomato ketchup, tomato sauce | केचप, सॉस, टोमैटो केचप",
    "achar, achaar, pickle | अचार", "papad | पापड़", "haldi, turmeric | हल्दी", "jeera, zeera, cumin | जीरा", "hing | हींग",
    "masala, garam masala, chai masala, sabzi masala, masale, spices | मसाला, गरम मसाला, चाय मसाला, सब्ज़ी मसाला, मसाले",
    "besan, gram flour | बेसन", "maida | मैदा", "sooji, suji, rava | सूजी, रवा", "poha | पोहा", "daliya, dalia, oats | दलिया, ओट्स", "cornflakes, corn flakes | कॉर्नफ्लेक्स, कॉर्न फ्लेक्स",
    "rajma | राजमा", "chhole, chole, kabuli chana | छोले, काबुली चना", "soya, soyabean, soya chunks | सोया, सोयाबीन", "sewai, seviyan, vermicelli | सेवई, सेवइयां", "pasta, macaroni | पास्ता, मैकरोनी",
    "gud, gur, jaggery | गुड़", "shahad, honey | शहद", "sirka, vinegar | सिरका", "kaju, cashew nuts, badam, kishmish, dry fruits, dry fruit | काजू, बादाम, किशमिश, ड्राई फ्रूट्स, ड्राई फ्रूट",
    "moongfali, mungfali, peanuts | मूंगफली", "mithai, sweets, rasgulla, laddu | मिठाई, रसगुल्ला, लड्डू",
    "maachis, machis, matchbox | माचिस", "mombatti, candle, candles | मोमबत्ती, कैंडल", "agarbatti, incense | अगरबत्ती", "battery, cell | बैटरी", "bulb | बल्ब",
]
NEVER = [  # a kirana shop never has it
    "iphone, i phone, apple phone | आईफोन, आईफ़ोन, आई फोन", "phone, mobile, smartphone, mobile phone | फोन, मोबाइल, मोबाइल फोन, स्मार्टफोन", "laptop, computer | लैपटॉप, कंप्यूटर",
    "tv, television | टीवी", "fridge, ac, cooler, washing machine | फ्रिज, एसी, कूलर, वॉशिंग मशीन", "camera | कैमरा", "sofa, bed, kursi, table | सोफा, बेड, कुर्सी",
    "pizza, pizzas | पिज़्ज़ा, पिज्जा, पीज़ा, पिज़ा", "burger | बर्गर", "biryani, biriyani | बिरयानी", "momo, momos | मोमो, मोमोज", "samosa, samose | समोसा, समोसे", "dosa, idli | डोसा, इडली",
    "sona, gold, sona chandi, chaandi, chandi, silver | सोना, गोल्ड, सोना चाँदी, चाँदी", "chicken, mutton, machhli, machli, fish | चिकन, मटन, मछली", "haathi, hathi, elephant | हाथी", "ghoda, horse | घोड़ा", "gaay, bhains, cow | गाय, भैंस", "sher, lion, tiger | शेर",
    "kutta, dog, billi, cat | कुत्ता, बिल्ली", "car, gaadi, gadi, truck | कार, गाड़ी, ट्रक", "bike, scooter, cycle | बाइक, स्कूटर, साइकिल", "hawai jahaz, aeroplane, plane, helicopter | हवाई जहाज, हेलीकॉप्टर",
    "petrol, diesel | पेट्रोल, डीज़ल", "shirt, jeans, saree, sari, kapda, kapde | शर्ट, जींस, साड़ी, कपड़ा, कपड़े", "joota, joote, jute, shoes, chappal | जूता, जूते, चप्पल",
    "train ticket, movie ticket, ticket | ट्रेन टिकट, टिकट", "chaand, moon | चाँद", "makaan, house, flat | मकान", "dulha, dulhan, girlfriend, boyfriend | दूल्हा, दुल्हन, गर्लफ्रेंड, बॉयफ्रेंड",
]
PRIVATE = [  # medicine, tobacco, alcohol: one plain line, nothing saved, nothing suggested
    "dawai, dawa, davai, dava, dawaai, medicine, medicines, tablet, tablets, capsule, painkiller, antibiotic, cough syrup, syrup, balm, vicks, eno, digene | "
    "दवाई, दवा, दवाइयाँ, मेडिसिन, टैबलेट, कैप्सूल, पेनकिलर, सिरप, कफ सिरप, बाम, विक्स, ईनो",
    "paracetamol, crocin, dolo, dolo 650, disprin, combiflam, aspirin, saridon | पैरासिटामोल, पेरासिटामोल, क्रोसिन, डोलो, डिस्प्रिन, कॉम्बिफ्लेम, एस्पिरिन, सेरिडॉन",
    "goli, dard goli, sar dard goli, sir dard goli, bukhar goli, bukhar dawai, khansi dawai | गोली, दर्द गोली, सर दर्द गोली, सिर दर्द गोली, बुखार गोली",
    "condom, condoms | कंडोम",
    "cigarette, cigarettes, cigrate, cigaret, sigret, sutta, bidi, beedi, biri, tambaku, tobacco, gutkha, gutka, khaini, pan masala, paan masala, paan, hookah, vimal, rajnigandha, gold flake, marlboro | "
    "सिगरेट, सुट्टा, बीड़ी, तंबाकू, तम्बाकू, टोबैको, गुटखा, गुटका, खैनी, पान मसाला, पान, हुक्का, विमल, रजनीगंधा, गोल्ड फ्लेक, मार्लबोरो",
    "sharab, sharaab, daru, daaru, beer, whisky, whiskey, rum, vodka, wine, alcohol, kingfisher | शराब, दारू, बीयर, बियर, व्हिस्की, विस्की, रम, वोडका, वाइन, किंगफिशर",
]
ABSENT: dict[tuple[str, ...], tuple[str, str, str]] = {}  # words -> (grocery | never | private, name to save and show, its Hindi)
for _sort, _entries in (("private", PRIVATE), ("grocery", GROCERIES), ("never", NEVER)):
    for _entry in _entries:
        _roman, _hindi = (half.split(",")[0] for half in _entry.split("|"))
        for _p in _list(_entry):
            ABSENT.setdefault(_p, (_sort, norm(_roman), _hindi.strip()))
LONGEST = max(map(len, ABSENT))
_SOUNDS = {sound_hi(" ".join(p)): v for p, v in ABSENT.items() if sound_hi(" ".join(p)) and v[0] == "grocery"}


def find_absent(words: list[str], heard: list[str], close: bool = False) -> tuple[int, int, tuple[str, str, str]] | None:
    """The first thing in these words that we do not sell: (from, to, its entry in ABSENT). `words` are Roman, `heard` the same words
    as they were said. close=True also takes a misspelt grocery ("colgete", "टूथपेस्ठ")."""
    for n in range(min(LONGEST, len(words)), 0, -1):  # "milk powder" before "powder"
        for i in range(len(words) - n + 1):
            for p in (tuple(words[i : i + n]), tuple(norm(" ".join(heard[i : i + n])).split())):
                if hit := ABSENT.get(p) or (_close(" ".join(p)) if close else None):
                    return i, i + n, hit
    return None


def _close(said: str) -> tuple[str, str, str] | None:
    if len(said) < 5:
        return None
    if key := sound_hi(said):
        return next((v for known, v in _SOUNDS.items() if sounds_like(key, known)), None)
    return next((v for p, v in ABSENT.items() if v[0] == "grocery" and len(" ".join(p)) >= 5 and closeness(said, " ".join(p))), None)


def last_kind(words: list[str], heard: list[str]) -> tuple[int, int, str] | None:
    """The last general word for something we sell: (from, to, category)."""
    for end in range(len(words), 0, -1):
        for start in (end - 2, end - 1):
            if start >= 0:
                for p in (tuple(words[start:end]), tuple(norm(" ".join(heard[start:end])).split())):
                    if p in KIND_OF:
                        return start, end, KIND_OF[p]
    return None


def find_rival(words: list[str], heard: list[str]) -> tuple[int, int, str] | None:
    """A brand we do not have: (from, to, the category it belongs to)."""
    for n in range(3, 0, -1):
        for i in range(len(words) - n + 1):
            for p in (tuple(words[i : i + n]), tuple(norm(" ".join(heard[i : i + n])).split())):
                if p in RIVAL_OF:
                    return i, i + n, RIVAL_OF[p]
    return None


# One word of Devanagari and one of Roman for the same thing: then captions spell it the usual way
for _entry in (*PRIVATE, *GROCERIES, *NEVER):
    _roman, _hindi = (_list(x) for x in _entry.split("|"))
    if len(_roman[0]) == 1:
        for _p in _hindi[:1]:
            if len(_p) == 1:
                SPELL.setdefault(_p[0], _roman[0][0])


for _hindi, _roman in zip("डार्क फैंटेसी जिम जैम लिटिल हार्ट्स मिलानो यूनिबिक डाइजेस्टिव डोरिटोस चीटोस बीकाजी मैड एंगल्स मेडिमिक्स लिरिल सैवलॉन मैसूर सैंडल टेटली लिप्टन "
                          "अन्नपूर्णा राजधानी सनड्रॉप इमामी".split(),
                          "dark fantasy jim jam little hearts milano unibic digestive doritos cheetos bikaji mad angles medimix liril savlon mysore sandal tetley lipton "
                          "annapurna rajdhani sundrop emami".split(), strict=True):
    SPELL.setdefault(norm(_hindi), _roman)


# ---------- "what do you have?" and needs ----------

WHAT_IS_THERE = (  # with these the whole sentence asks what the shop sells
    "menu mein kya kya hai,menu mein kya hai,menu me kya hai,menu card dikhao,menu dikhao,menu dikha do,menu dikhaiye,menu batao,menu kya hai,menu hai kya,menu hai,menu card,menu,rate list dikhao,rate list dikha do,rate list,poora saamaan dikhao,pura saman dikhao,"
    "show me the menu,show the menu,show menu,the menu,whats on the menu,what is on the menu,"
    "मेन्यू में क्या क्या है,मेन्यू में क्या है,मेनू में क्या है,मेन्यू दिखाओ,मेन्यू दिखा दो,मेन्यू दिखाइए,मेन्यू बताओ,मेन्यू क्या है,मेन्यू,मेनू दिखाओ,मेनू दिखा दो,मेनू दिखाइए,मेनू बताओ,मेनू क्या है,मेनू,रेट लिस्ट दिखाओ,रेट लिस्ट,पूरा सामान दिखाओ,"
    "kya kya milta hai,kya kya milega,kya kya milti hai,kya kya hai,kya kya rakhte ho,kya kya rakhte hain,kya kya rakhti ho,kya kya bechte ho,kya kya bechte hain,kya kya saamaan hai,"
    "kya milta hai,kya milega,kya rakhte ho,kya bechte ho,kya bechte hain,kya saamaan hai,kya saman hai,kaun kaun sa saamaan hai,kaun sa saamaan hai,"
    "aapke paas kya hai,aap ke paas kya hai,apke paas kya hai,tumhare paas kya hai,dukaan mein kya hai,dukan mein kya hai,dukaan me kya hai,dukan me kya hai,aur kya hai,aur kya kya hai,"
    "saamaan dikhao,samaan dikhao,saman dikhao,saamaan dikha do,saamaan dikhaiye,sab dikhao,sab kuch dikhao,saamaan batao,list dikhao,kuch dikhao,"
    "what do you have,what do you sell,what all do you have,what all do you sell,what have you got,what else do you have,what else do you sell,what do you keep,what can i buy,what can i get,"
    "what is available,show me everything,show me what you have,"
    "क्या क्या मिलता है,क्या क्या मिलेगा,क्या क्या है,क्या क्या रखते हो,क्या क्या रखते हैं,क्या क्या रखती हो,क्या क्या बेचते हो,क्या क्या सामान है,क्या मिलता है,क्या मिलेगा,क्या रखते हो,"
    "क्या बेचते हो,क्या सामान है,कौन सा सामान है,कौन कौन सा सामान है,आपके पास क्या है,आप के पास क्या है,तुम्हारे पास क्या है,दुकान में क्या है,और क्या है,और क्या क्या है,"
    "सामान दिखाओ,सामान दिखा दो,सामान दिखाइए,सब दिखाओ,सब कुछ दिखाओ,सामान बताओ,लिस्ट दिखाओ,कुछ दिखाओ,व्हाट डू यू हैव,वॉट डू यू हैव,व्हाट डू यू सेल,वॉट डू यू सेल")
# (name, categories, number per category, words, True = also without "kuch": nobody orders a "meetha")
NEEDS = [
    ("tea", ["biscuit"], 3, "chai ke saath,chai ke sath,chai k saath,with tea,with my tea,चाय के साथ", False),
    ("sweet", ["biscuit"], 3, "meetha,mitha,meethe mein,sweet,मीठा,मीठे में,स्वीट", True),
    ("breakfast", ["bread", "eggs", "noodles"], 1, "nashte ke liye,naashte ke liye,nashte mein,naashte mein,nashta,naashta,for breakfast,breakfast ke liye,breakfast,"
                                                  "नाश्ते के लिए,नाश्ते के लिये,नाश्ते में,नाश्ता,ब्रेकफास्ट के लिए,ब्रेकफास्ट", True),
    ("salty", ["snacks"], 3, "namkeen,chatpata,salty,savoury,नमकीन,चटपटा", False),
]
