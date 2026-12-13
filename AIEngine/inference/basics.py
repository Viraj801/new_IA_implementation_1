"""Friendly replies to greetings and "what can you do", the same in every space.

These are fixed sentences, not output of the model, and they state no fact from a file.
Only a message that is nothing but such a phrase gets one, so a real question always goes
to the approved files.
"""
import re

from ..retrieval.words import DEVANAGARI, WORD, normalize
from .correct import HINGLISH

NAME = "VThink.SI"
FILES = 5  # names shown in a reply

PHRASES = {
    "hello": """hi | hello | helo | hii | hey | heyy | hi there | hello there | hey there | hi hello
        | good morning | good afternoon | good evening | namaste | namaskar | salaam | नमस्ते | नमस्कार
        | हेलो | हैलो | हाय | प्रणाम""",
    "how": """how are you | how are you doing | how r u | how do you do | whats up | what s up
        | kaise ho | aap kaise ho | aap kaise hain | kya haal hai | kaise hain aap | आप कैसे हैं
        | कैसे हो | आप कैसे हो | क्या हाल है""",
    "who": """who are you | who r u | what are you | what is your name | whats your name | your name
        | introduce yourself | tell me about yourself | about you | aap kaun ho | aap kaun hain
        | tum kaun ho | tumhara naam kya hai | aapka naam kya hai | आप कौन हैं | आप कौन हो
        | तुम कौन हो | आपका नाम क्या है | तुम्हारा नाम क्या है""",
    "help": """help | help me | i need help | what can you do | what can i ask | what can i ask you
        | what do you know | how can you help | how can you help me | how do you work | how does this work
        | how to use this | madad | madad karo | meri madad karo | kya kar sakte ho
        | tum kya kar sakte ho | aap kya kar sakte ho | aap kya kar sakte hain | main kya puch sakta hu
        | main kya puch sakti hu | kya puch sakte hain | मदद | मदद करो | मेरी मदद करो
        | आप क्या कर सकते हैं | तुम क्या कर सकते हो | मैं क्या पूछ सकता हूँ | मैं क्या पूछ सकती हूँ""",
    "thanks": """thanks | thank you | thank u | thx | thank you so much | thank you very much
        | thanks a lot | many thanks | ok thanks | ok thank you | dhanyavad | dhanyawad | shukriya
        | bahut dhanyavad | धन्यवाद | शुक्रिया | बहुत धन्यवाद | बहुत बहुत धन्यवाद""",
    "bye": """bye | goodbye | good bye | bye bye | see you | see you later | good night | alvida
        | phir milenge | अलविदा | फिर मिलेंगे""",
}
TALKING_TO = {"bot", "ai", "vthink", "si", "sir", "madam", "dear", "friend", "ji", "please"}

TEXTS = {
    "en": {
        "hello": f"Hello! I am {NAME}. How can I help you?",
        "how": "I am working well, thank you. How can I help you?",
        "who": f"I am {NAME}, an assistant on this computer. I answer only from files that an "
               "administrator has approved, and I show where each answer comes from.",
        "help": "Type a question or a topic, in English, Hindi or Hinglish. I copy the answer from "
                "the approved files and show the source. If I do not know something, press Teach me "
                "and write the answer.",
        "thanks": "You are welcome! Ask me anything else about these files.",
        "bye": "Goodbye! Come back any time you have a question.",
        "files": "In this space I can answer from: {}", "more": "and {} more",
        "none": "Nothing has been taught in this space yet."},
    "hi": {
        "hello": f"नमस्ते! मैं {NAME} हूँ। मैं आपकी कैसे मदद करूँ?",
        "how": "मैं ठीक हूँ, धन्यवाद। मैं आपकी कैसे मदद करूँ?",
        "who": f"मैं {NAME} हूँ, इस कंप्यूटर पर आपका सहायक। मेरे उत्तर केवल उन फ़ाइलों से आते हैं जिन्हें "
               "प्रशासक ने स्वीकृत किया है, और हर उत्तर का स्रोत दिखाया जाता है।",
        "help": "अंग्रेज़ी, हिंदी या हिंग्लिश में कोई सवाल या विषय लिखें। उत्तर स्वीकृत फ़ाइलों से लिया जाता है और "
                "उसका स्रोत दिखाया जाता है। अगर मुझे कुछ नहीं पता, तो Teach me दबाकर उत्तर लिखें।",
        "thanks": "आपका स्वागत है! इन फ़ाइलों के बारे में और कुछ भी पूछें।",
        "bye": "अलविदा! जब भी कोई सवाल हो, फिर आइए।",
        "files": "इस स्पेस में इन फ़ाइलों से उत्तर मिल सकता है: {}", "more": "और {} अन्य",
        "none": "इस स्पेस में अभी कुछ नहीं सिखाया गया है।"},
    "hl": {
        "hello": f"Namaste! Main {NAME} hoon. Main aapki kaise madad karun?",
        "how": "Main theek hoon, dhanyavaad. Main aapki kaise madad karun?",
        "who": f"Main {NAME} hoon, is computer par aapka assistant. Mere jawab sirf un files se aate "
               "hain jinhe administrator ne approve kiya hai, aur har jawab ka source dikhta hai.",
        "help": "English, Hindi ya Hinglish mein koi sawal ya topic likhiye. Jawab approved files se "
                "aata hai aur source dikhta hai. Agar mujhe kuch nahi pata, to Teach me dabakar "
                "jawab likhiye.",
        "thanks": "Aapka swagat hai! In files ke baare mein aur kuch bhi poochhiye.",
        "bye": "Alvida! Jab bhi koi sawal ho, phir aaiye.",
        "files": "Is space mein in files se jawab mil sakta hai: {}", "more": "aur {} anya",
        "none": "Is space mein abhi kuch nahi sikhaya gaya hai."},
}
HINGLISH_ONLY = HINGLISH | set("""namaste namaskar madad karo dhanyavad dhanyawad shukriya alvida phir
milenge tum tumhara aap aapka naam puch""".split())


def _tokens(text: str) -> list[str]:
    """"Hiiii!!" and "hi" are the same greeting."""
    return [re.sub(r"(.)\1{2,}", r"\1", token) for token in WORD.findall(normalize(text))]


KINDS = {tuple(_tokens(phrase)): kind for kind, phrases in PHRASES.items()
         for phrase in phrases.split("|")}


def basic_reply(question: str, titles: list[str]) -> str | None:
    """None when this is a question for the files. `titles` names what the space knows."""
    tokens = _tokens(question)
    kind = KINDS.get(tuple(tokens)) \
        or KINDS.get(tuple(token for token in tokens if token not in TALKING_TO))
    if not kind:
        return None
    language = "hi" if DEVANAGARI.search(question) else "hl" if set(tokens) & HINGLISH_ONLY else "en"
    texts = TEXTS[language]
    if kind in ("thanks", "bye"):
        return texts[kind]
    names = list(dict.fromkeys(titles))
    if not names:
        return f"{texts[kind]}\n{texts['none']}"
    shown = ", ".join(names[:FILES])
    if len(names) > FILES:
        shown += f" {texts['more'].format(len(names) - FILES)}"
    return f"{texts[kind]}\n{texts['files'].format(shown)}"
