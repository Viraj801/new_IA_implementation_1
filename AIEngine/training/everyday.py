"""Short everyday rules, like those in real notices, with questions about them.

Wikipedia text has few fees, timings and phone numbers. Here each passage states some facts
about one place. Half of the questions ask for a fact that it states. The others ask for a
fact about the same place that is missing, which is what the first model confused.
No subject here is used in the exam or the practice questions.
"""
import random
from dataclasses import dataclass

from .hinglish import to_hinglish

# English name, Hindi name
PLACES = [
    ("bakery", "बेकरी"), ("taxi service", "टैक्सी सेवा"), ("music class", "संगीत कक्षा"),
    ("plant nursery", "पौधों की नर्सरी"), ("medicine shop", "दवा की दुकान"),
    ("blood bank", "ब्लड बैंक"), ("zoo", "चिड़ियाघर"), ("cinema", "सिनेमाघर"),
    ("ferry", "नाव सेवा"), ("car wash", "गाड़ी धुलाई केंद्र"), ("laundry", "धोबी घर"),
    ("student mess", "छात्र भोजनालय"), ("photo studio", "फोटो स्टूडियो"),
    ("driving school", "ड्राइविंग स्कूल"), ("water tanker service", "पानी टैंकर सेवा"),
    ("gas agency", "गैस एजेंसी"), ("book shop", "किताबों की दुकान"), ("temple trust", "मंदिर ट्रस्ट"),
    ("marathon", "दौड़ प्रतियोगिता"), ("poultry farm", "मुर्गी पालन केंद्र"),
    ("dance academy", "नृत्य अकादमी"), ("eye camp", "नेत्र शिविर"), ("science fair", "विज्ञान मेला"),
    ("tractor hire centre", "ट्रैक्टर किराया केंद्र"), ("seed store", "बीज भंडार"),
    ("repair workshop", "मरम्मत कार्यशाला"), ("chess club", "शतरंज क्लब"),
    ("fish market", "मछली बाजार"), ("night shelter", "रैन बसेरा"), ("art gallery", "कला दीर्घा"),
]
# Used only to check the model, never to train it.
CHECK_PLACES = [("mobile repair shop", "मोबाइल मरम्मत दुकान"), ("boat club", "नौका क्लब"),
                ("ice factory", "बर्फ कारखाना"), ("toy library", "खिलौना घर"),
                ("honey farm", "शहद केंद्र"), ("pottery class", "कुम्हारी कक्षा")]

NAMES = [("Ramesh Yadav", "रमेश यादव"), ("Seema Joshi", "सीमा जोशी"), ("Abdul Khan", "अब्दुल खान"),
         ("Lata Patil", "लता पाटिल"), ("George Mathew", "जॉर्ज मैथ्यू"), ("Kiran Rao", "किरण राव"),
         ("Harpreet Gill", "हरप्रीत गिल"), ("Mohan Das", "मोहन दास")]
DAYS = [("Monday", "सोमवार"), ("Tuesday", "मंगलवार"), ("Wednesday", "बुधवार"),
        ("Thursday", "गुरुवार"), ("Friday", "शुक्रवार"), ("Saturday", "शनिवार"), ("Sunday", "रविवार")]
PLACES_NEAR = [("the bus stand", "बस अड्डे"), ("the old bridge", "पुराने पुल"),
               ("the post office", "डाकघर"), ("the main market", "मुख्य बाजार"),
               ("the railway station", "रेलवे स्टेशन"), ("the water tank", "पानी की टंकी")]
ITEMS = [("tea", "चाय"), ("sugar", "चीनी"), ("rice", "चावल"), ("soap", "साबुन"), ("oil", "तेल"),
         ("honey", "शहद"), ("candles", "मोमबत्ती"), ("apples", "सेब"), ("rope", "रस्सी"),
         ("paint", "रंग"), ("blanket", "कंबल"), ("bucket", "बाल्टी"), ("lamp", "दीपक"),
         ("onions", "प्याज"), ("umbrella", "छाता"), ("notebook", "कॉपी")]
PAPERS = [("a photo and an address proof", "एक फोटो और पते का प्रमाण"),
          ("the old receipt", "पुरानी रसीद"), ("a birth certificate", "जन्म प्रमाणपत्र"),
          ("a letter from the village head", "सरपंच का पत्र"), ("the ration card", "राशन कार्ड")]


@dataclass
class Fact:
    """Sentences and questions for one kind of fact. {v} is the value and {p} the place."""
    value: object                 # rng -> (English, Hindi)
    english: list[str]
    hindi: list[str]
    ask_english: list[str]
    ask_hindi: list[str]
    ask_hinglish: list[str]       # about an English text, so with English words
    label: tuple[str, str]        # for lists such as "Fee: 300 rupees"


def _same(make):
    return lambda rng: (make(rng),) * 2


def _rupees(low, high, step):
    def make(rng):
        amount = f"{rng.randrange(low, high, step):,}"
        return f"{amount} rupees", f"{amount} रुपये"
    return make


def _count(low, high, english, hindi):
    def make(rng):
        number = rng.randint(low, high)
        return f"{number} {english}", f"{number} {hindi}"
    return make


def _pick(values):
    return lambda rng: rng.choice(values)


def _hour(low, high):
    def make(rng):
        hour, half = rng.randint(low, high), rng.random() < 0.3
        english = f"{(hour - 1) % 12 + 1}{':30' if half else ''} {'am' if hour < 12 else 'pm'}"
        part = "सुबह" if hour < 12 else "दोपहर" if hour < 16 else "शाम" if hour < 20 else "रात"
        return english, f"{part} {(hour - 1) % 12 + 1}{':30' if half else ''} बजे"
    return make


FACTS = {
    "opens": Fact(_hour(5, 11), ["The {p} opens at {v}.", "Work starts at {v} every day."],
                  ["{p} {v} खुलता है।", "काम {v} शुरू होता है।"],
                  ["When does the {p} open?", "What is the opening time?", "From what time is it open?"],
                  ["{p} कब खुलता है?", "खुलने का समय क्या है?", "{p} कितने बजे खुलता है?"],
                  ["{p} kab open hota hai", "opening time kya hai", "{p} kitne baje khulta hai"],
                  ("Opening time", "खुलने का समय")),
    "closes": Fact(_hour(16, 22), ["It closes at {v}.", "The gates are shut at {v}."],
                   ["यह {v} बंद होता है।", "दरवाजे {v} बंद कर दिए जाते हैं।"],
                   ["When does the {p} close?", "Until what time is it open?", "What is the closing time?"],
                   ["{p} कब बंद होता है?", "बंद होने का समय क्या है?"],
                   ["{p} kitne baje band hota hai", "closing time kya hai"],
                   ("Closing time", "बंद होने का समय")),
    "holiday": Fact(_pick(DAYS), ["The {p} is closed on {v}.", "{v} is the weekly holiday."],
                    ["{v} को {p} बंद रहता है।", "{v} को साप्ताहिक छुट्टी होती है।"],
                    ["On which day is the {p} closed?", "What is the weekly holiday?"],
                    ["{p} किस दिन बंद रहता है?", "साप्ताहिक छुट्टी कब होती है?"],
                    ["{p} kis din closed hai", "weekly holiday kab hai"],
                    ("Weekly holiday", "साप्ताहिक छुट्टी")),
    "fee": Fact(_rupees(20, 5000, 10), ["The fee is {v}.", "Each person pays {v}.", "You pay {v} for one visit."],
                ["शुल्क {v} है।", "हर व्यक्ति को {v} देने होते हैं।"],
                ["What is the fee?", "How much does the {p} charge?", "How much do I have to pay?"],
                ["{p} का शुल्क कितना है?", "फीस कितनी है?", "कितने पैसे देने होते हैं?"],
                ["{p} ki fees kitni hai", "kitna charge hai", "kitne paise lagte hain"],
                ("Fee", "शुल्क")),
    "advance": Fact(_rupees(100, 3000, 50), ["An advance of {v} is taken when you book.",
                                            "Pay {v} in advance to keep your place."],
                    ["बुकिंग के समय {v} अग्रिम लिए जाते हैं।", "जगह पक्की करने के लिए {v} पहले जमा करें।"],
                    ["How much advance is needed?", "What must be paid in advance?"],
                    ["अग्रिम कितना देना होता है?", "बुकिंग के समय कितने रुपये देने हैं?"],
                    ["advance kitna dena hai", "booking ke time kitna dena hota hai"],
                    ("Advance", "अग्रिम")),
    "fine": Fact(_rupees(10, 900, 10), ["People who come late pay a fine of {v}.", "The fine for breaking a rule is {v}."],
                 ["देर करने पर {v} जुर्माना लगता है।", "नियम तोड़ने पर {v} का जुर्माना है।"],
                 ["How much is the fine?", "What is the penalty?"],
                 ["जुर्माना कितना है?", "कितना दंड लगता है?"],
                 ["fine kitna hai", "penalty kitni lagti hai"], ("Fine", "जुर्माना")),
    "discount": Fact(_count(5, 50, "percent", "प्रतिशत"), ["Old people get {v} off.", "A discount of {v} is given to members."],
                     ["बुजुर्गों को {v} छूट मिलती है।", "सदस्यों को {v} की छूट है।"],
                     ["How much discount is given?", "Is there any discount?"],
                     ["कितनी छूट मिलती है?", "छूट कितने प्रतिशत है?"],
                     ["discount kitna milta hai", "kya koi discount hai"], ("Discount", "छूट")),
    "phone": Fact(_same(lambda rng: f"{rng.randint(70000, 99999)} {rng.randint(10000, 99999)}"),
                  ["Call {v} for help.", "The number of the office is {v}."],
                  ["मदद के लिए {v} पर फोन करें।", "दफ्तर का नंबर {v} है।"],
                  ["What is the contact number?", "What number can I call?", "How can I contact the {p}?"],
                  ["{p} का नंबर क्या है?", "संपर्क कैसे करें?", "किस नंबर पर बात करें?"],
                  ["{p} ka contact number kya hai", "kis number par call kare"], ("Phone", "फोन")),
    "head": Fact(_pick(NAMES), ["{v} runs the {p}.", "The person in charge is {v}."],
                 ["{p} की देखरेख {v} करते हैं।", "यहाँ के प्रभारी {v} हैं।"],
                 ["Who is in charge?", "Who runs the {p}?", "What is the name of the person in charge?"],
                 ["प्रभारी कौन है?", "{p} कौन चलाता है?", "प्रभारी का नाम क्या है?"],
                 ["incharge kaun hai", "{p} kaun chalata hai", "incharge ka naam kya hai"], ("In charge", "प्रभारी")),
    "place": Fact(_pick(PLACES_NEAR), ["The {p} is next to {v}.", "You find us behind {v}."],
                  ["{p} {v} के पास है।", "हमारी जगह {v} के पीछे है।"],
                  ["Where is the {p}?", "What is the address?"],
                  ["{p} कहाँ है?", "पता क्या है?"], ["{p} kahan hai", "address kya hai"], ("Address", "पता")),
    "size": Fact(_count(8, 400, "people", "लोग"), ["There is room for {v}.", "At most {v} can come at one time."],
                 ["यहाँ {v} बैठ सकते हैं।", "एक बार में ज्यादा से ज्यादा {v} आ सकते हैं।"],
                 ["How many people can come at one time?", "How many people fit inside?"],
                 ["एक बार में कितने लोग आ सकते हैं?", "कितने लोगों की जगह है?"],
                 ["ek time me kitne log aa sakte hain", "kitne logo ki jagah hai"], ("Places", "जगह")),
    "age": Fact(_count(4, 21, "years", "साल"), ["Nobody younger than {v} is admitted.", "You must be {v} old to join."],
                ["{v} से छोटे लोगों को अनुमति नहीं है।", "शामिल होने के लिए उम्र {v} होनी चाहिए।"],
                ["What is the minimum age?", "From what age can one join?"],
                ["कम से कम उम्र कितनी है?", "किस उम्र से शामिल हो सकते हैं?"],
                ["minimum age kitni hai", "kitni umar honi chahiye"], ("Minimum age", "न्यूनतम उम्र")),
    "paper": Fact(_pick(PAPERS), ["Bring {v} with you.", "You have to show {v}."],
                  ["अपने साथ {v} लाएँ।", "{v} दिखाना जरूरी है।"],
                  ["Which documents are needed?", "What do I have to bring?"],
                  ["कौन से दस्तावेज चाहिए?", "साथ में क्या लाना है?"],
                  ["kaun se documents chahiye", "sath me kya lana hai"], ("Documents", "दस्तावेज")),
    "length": Fact(_count(2, 90, "minutes", "मिनट"), ["One visit takes about {v}.", "It is over after {v}."],
                   ["एक बार में करीब {v} लगते हैं।", "यह {v} में पूरा हो जाता है।"],
                   ["How long does it take?", "How many minutes does it take?"],
                   ["कितना समय लगता है?", "इसमें कितने मिनट लगते हैं?"],
                   ["kitna time lagta hai", "kitne minute lagte hain"], ("Time needed", "लगने वाला समय")),
    "since": Fact(_same(lambda rng: str(rng.randint(1950, 2022))), ["The {p} was started in {v}.", "We have worked here since {v}."],
                  ["{p} की शुरुआत {v} में हुई थी।", "हम यहाँ {v} से काम कर रहे हैं।"],
                  ["When was the {p} started?", "In which year did it begin?"],
                  ["{p} की शुरुआत कब हुई?", "यह किस साल में बना?"],
                  ["{p} kab start hua", "kis saal me shuru hua"], ("Started", "शुरुआत")),
    "staff": Fact(_count(2, 60, "workers", "कर्मचारी"), ["The {p} has {v}.", "A team of {v} looks after everything."],
                  ["{p} में {v} हैं।", "यहाँ {v} काम करते हैं।"],
                  ["How many people work there?", "How many workers does the {p} have?"],
                  ["कितने कर्मचारी हैं?", "{p} में कितने लोग काम करते हैं?"],
                  ["{p} me kitne workers hain", "kitne log kaam karte hain"], ("Workers", "कर्मचारी")),
    "ready": Fact(_count(2, 25, "days", "दिन"), ["Your order is ready in {v}.", "Delivery takes {v}."],
                  ["आपका सामान {v} में तैयार हो जाता है।", "सामान {v} में घर पहुँचता है।"],
                  ["How many days until my order is ready?", "How long does delivery take?"],
                  ["सामान कितने दिन में मिलता है?", "तैयार होने में कितने दिन लगते हैं?"],
                  ["order kitne din me milta hai", "delivery me kitne din lagte hain"], ("Delivery", "डिलीवरी")),
}
# Sentences that answer none of the questions above.
OTHERS = [("Please keep the place clean.", "कृपया जगह साफ रखें।"),
          ("Do not bring loud speakers.", "तेज आवाज वाले स्पीकर न लाएँ।"),
          ("Speak politely to everyone.", "सबसे विनम्रता से बात करें।"),
          ("Drinking water is free.", "पीने का पानी मुफ्त है।"),
          ("Shoes are left outside the door.", "जूते दरवाजे के बाहर उतारें।"),
          ("A notice is put up when the rules change.", "नियम बदलने पर सूचना लगाई जाती है।")]
PRICE = (["{i} costs {v}.", "We sell {i} for {v}."], ["{i} का दाम {v} है।", "{i} {v} में मिलता है।"])
ASK_PRICE = (["What does {i} cost?", "What is the price of {i}?"], ["{i} का दाम क्या है?", "{i} कितने का है?"],
             ["{i} ka price kya hai", "{i} kitne ka hai"])


def everyday_examples(count: int, rng: random.Random, places=PLACES):
    """Yield (question, sentences, target or -1, heading)."""
    for _ in range(count):
        script = rng.randrange(2)                       # of the text: 0 English, 1 Hindi
        hinglish = rng.random() < 0.5
        place = rng.choice(places)
        make = _prices if rng.random() < 0.2 else _facts
        question, sentences, target = make(rng, script, hinglish, place)
        for _ in range(rng.choice((0, 0, 1, 2))):
            number = rng.randint(0, len(sentences))
            sentences.insert(number, rng.choice(OTHERS)[script])
            target += 0 <= number <= target
        heading = place[script].capitalize() if rng.random() < 0.5 else None
        yield question, sentences, target, heading


def _facts(rng, script, hinglish, place):
    kinds = rng.sample(list(FACTS), rng.randint(3, 8))
    asked = kinds.pop() if rng.random() < 0.5 else None
    as_list = rng.random() < 0.25
    sentences = []
    for kind in kinds:
        fact = FACTS[kind]
        value = fact.value(rng)[script]
        sentences.append(f"{fact.label[script]}: {value}" if as_list else _first_large(
            rng.choice((fact.english, fact.hindi)[script]).format(v=value, p=place[script])))
    target = -1 if asked else rng.randrange(len(kinds))
    return _question(rng, FACTS[asked or kinds[target]], script, hinglish, place), sentences, target


def _question(rng, fact, script, hinglish, place):
    if not hinglish:
        return rng.choice((fact.ask_english, fact.ask_hindi)[script]).format(p=place[script])
    if script == 0:
        return rng.choice(fact.ask_hinglish).format(p=place[0])
    return to_hinglish(rng.choice(fact.ask_hindi).format(p=place[1]), rng)


def _prices(rng, script, hinglish, place):
    items = rng.sample(ITEMS, rng.randint(3, 6))
    missing = items.pop() if rng.random() < 0.5 else None
    style = rng.randrange(2)
    sentences = [_first_large(PRICE[script][style].format(i=item[script], v=_rupees(5, 900, 5)(rng)[script]))
                 for item in items]
    target = -1 if missing else rng.randrange(len(items))
    item = missing or items[target]
    if hinglish and script == 1:
        question = to_hinglish(rng.choice(ASK_PRICE[1]).format(i=item[1]), rng)
    else:
        question = rng.choice(ASK_PRICE[2 if hinglish else script]).format(i=item[script])
    return question, sentences, target


def _first_large(sentence: str) -> str:
    return sentence[0].upper() + sentence[1:]
