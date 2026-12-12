"""Turn written text into the exact words to say.

Nothing is skipped silently: a symbol that cannot be said is reported, and the bot then
gives the script instead of a voice message with a hole in it.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from ..retrieval.words import normalize

COMMA, CLAUSE, SENTENCE = 180, 250, 400  # pauses in milliseconds

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen").split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
HINDI = """शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस
छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस
उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ
छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे
पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे""".split()
NAMES = {  # English, Hindi
    "hundred": "सौ", "thousand": "हज़ार", "lakh": "लाख", "crore": "करोड़", "million": "मिलियन",
    "billion": "बिलियन", "point": "दशमलव", "minus": "माइनस", "to": "से", "percent": "प्रतिशत",
    "and": "और", "plus": "प्लस", "equals": "बराबर", "at": "ऐट", "dot": "डॉट", "slash": "स्लैश",
    "underscore": "अंडरस्कोर", "degrees": "डिग्री", "rupees": "रुपये", "dollars": "डॉलर",
    "euros": "यूरो", "pounds": "पाउंड",
}
SYMBOLS = {"%": "percent", "&": "and", "+": "plus", "=": "equals", "@": "at", "_": "underscore",
           "°": "degrees", "/": "slash"}
MONEY = {"₹": "rupees", "$": "dollars", "€": "euros", "£": "pounds"}
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth",
            "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}

_NUMBER = r"\d{1,3}(?:,\d{2,3})*,\d{3}(?![\d])|\d+"
# Python counts signs such as ² and ½ as letters, but they carry a value of their own.
_LETTER = r"(?:(?![²³¹¼-¾\u2070-\u2089\u2150-\u218b\u2460-\u24ff])[^\W\d_ऀ-ॿ])"
_LETTERS = rf"[ऀ-ॣॱ-ॿ]+|{_LETTER}+(?:['’]{_LETTER}+)*"
_SCALE = r"thousand|lakhs?|crores?|million|billion|हज़ार|हजार|लाख|करोड़|करोड"
TOKEN = re.compile(rf"""
    (?P<money>[₹$€£])\s*(?P<amount>{_NUMBER})(?P<part>\.\d+)?(?:\s*(?P<scale>{_SCALE})(?!\w))?
  | (?P<clock>(?<![\d:])\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?![\d:]))
  | (?P<date>(?<![\d/.-])\d{{1,4}}([/.-])\d{{1,2}}\7\d{{1,4}}(?![\d/-]|\.\d))
  | (?P<range>(?<![\d.,/-])(?:{_NUMBER})\s*[-–]\s*(?:{_NUMBER})(?![\d/-]|[.,]\d))
  | (?P<ordinal>\d+(?:st|nd|rd|th)(?!\w))
  | (?P<number>{_NUMBER})(?P<decimal>(?:\.\d+)*)
  | (?P<word>{_LETTERS})
  | (?P<newline>\s*\n\s*) | (?P<space>\s+) | (?P<other>.)
""", re.VERBOSE | re.IGNORECASE)


@dataclass
class Spoken:
    show: str       # the word as people write it
    key: str        # how it is matched with recordings
    pause: int = 0  # silence after the word, in milliseconds


@dataclass
class Speech:
    words: list[Spoken] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)  # symbols that cannot be said

    def text(self) -> str:
        return " ".join(w.show + ("," if 0 < w.pause < SENTENCE and w is not self.words[-1]
                                  else "") for w in self.words)


def spoken(text: str) -> Speech:
    text = unicodedata.normalize("NFC", text).strip()
    text = re.sub("[​-‏⁠﻿]", "", text)
    text = "".join(str(unicodedata.decimal(c)) if unicodedata.decimal(c, None) is not None
                   else c for c in text)
    text = re.sub(r"(?i)(?<!\w)rs\.?\s*(?=\d)", "₹", text)
    return _Reader(text).read()


class _Reader:
    def __init__(self, text: str):
        self.text, self.speech = text, Speech()
        self.hindi = bool(re.search("[ऀ-ॿ]", text))
        letters = re.findall(r"[A-Za-z]{2,}", text)
        # "IT" and "it" sound different, unless the whole text is in capitals.
        self.capitals_matter = len(letters) < 2 or not all(w.isupper() for w in letters)

    def read(self) -> Speech:
        for match in TOKEN.finditer(self.text):
            kind = next(name for name in ("money", "clock", "date", "range", "ordinal", "number",
                                          "word", "newline", "space", "other") if match[name])
            if kind == "money":
                self.number(match["amount"], match["part"] or "", money=True)
                if match["scale"]:
                    self.word(match["scale"])
                self.name(MONEY[match["money"]])
            elif kind == "clock":
                hours, *rest = match["clock"].split(":")
                self.cardinal(int(hours))
                for part in rest if any(int(p) for p in rest) else []:
                    self.digits(part) if part[0] == "0" else self.cardinal(int(part))
            elif kind == "date":
                for part in re.split(r"[/.-]", match["date"]):
                    self.cardinal(int(part))
                    self.pause(COMMA)
            elif kind == "range":
                self.range(*re.split(r"\s*[-–]\s*", match["range"]))
            elif kind == "ordinal":
                self.ordinal(match["ordinal"])
            elif kind == "number":
                self.number(match["number"], match["decimal"])
            elif kind == "word":
                self.word(match["word"])
            elif kind == "newline":
                self.pause(SENTENCE)
            elif kind == "other":
                self.symbol(match["other"], match.start())
        return self.speech

    # ---- Words ----

    def word(self, text: str) -> None:
        text = text.replace("’", "'")
        key = text if self.capitals_matter and len(text) > 1 and text.isascii() \
            and text.isupper() else normalize(text).replace("ँ", "ं")
        self.speech.words.append(Spoken(text, key))

    def name(self, english: str) -> None:
        self.word(NAMES[english] if self.hindi else english)

    def pause(self, length: int) -> None:
        if self.speech.words:
            last = self.speech.words[-1]
            last.pause = max(last.pause, length)

    # ---- Numbers ----

    def cardinal(self, value: int, western: bool = False) -> None:
        for word in number_words(value, self.hindi, western):
            self.word(word)

    def digits(self, text: str) -> None:
        for digit in text:
            self.cardinal(int(digit))

    def number(self, text: str, decimal: str, money: bool = False) -> None:
        plain = text.replace(",", "")
        # Codes, PIN codes and phone numbers are read one digit at a time.
        if "," not in text and not money and not decimal and len(plain) >= 6 \
                or len(plain) > 1 and plain[0] == "0" or len(plain) > 15:
            self.digits(plain)
        else:
            groups = text.split(",")[1:]
            self.cardinal(int(plain), western=len(groups) > 1 and all(len(g) == 3 for g in groups)
                          or len(groups) == 1 and len(plain) == 6)
        for part in decimal.split(".")[1:]:
            self.name("point")
            self.digits(part)

    def range(self, first: str, last: str) -> None:
        a, b = first.replace(",", ""), last.replace(",", "")
        code = any(len(x) > 1 and x[0] == "0" or "," not in y and len(x) >= 5
                   for x, y in ((a, first), (b, last)))
        month = len(a) <= 2 and int(a) <= 12 and len(b) == 4
        say = self.digits if code else lambda text: self.number(text, "")
        say(a if code else first)
        self.pause(COMMA) if code or month else self.name("to")
        say(b if code else last)

    def ordinal(self, text: str) -> None:
        *rest, last = number_words(int(text[:-2]), False)
        for word in rest:
            self.word(word)
        self.word(ORDINALS.get(last) or
                  (last[:-1] + "ieth" if last.endswith("y") else last + "th"))

    # ---- Symbols ----

    def symbol(self, symbol: str, place: int) -> None:
        before, after = self.text[place - 1:place], self.text[place + 1:place + 2]
        inside = bool(before and after and not before.isspace() and not after.isspace())
        if symbol in ".!?।॥…":
            if symbol == "." and inside and before.isalnum() and after.isalnum():
                self.name("dot")
            else:
                self.pause(SENTENCE)
        elif symbol in ",;:()[]{}|—–":
            self.pause(COMMA if symbol in ",()[]" else CLAUSE)
        elif symbol in "-−":
            if after.isdigit() and (not before or before.isspace() or before == "("):
                self.name("minus")
            elif not inside:
                self.pause(CLAUSE)
        elif symbol in SYMBOLS:
            self.name(SYMBOLS[symbol])
        elif symbol not in "\"'“”‘’•`":
            if symbol not in self.speech.unknown:
                self.speech.unknown.append(symbol)


def number_words(value: int, hindi: bool, western: bool = False) -> list[str]:
    if value < 100:
        if hindi:
            return [HINDI[value]]
        if value < 20:
            return [ONES[value]]
        return [TENS[value // 10]] + ([ONES[value % 10]] if value % 10 else [])
    scales = ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")) \
        if western else ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand"),
                         (100, "hundred"))
    size, name = next((size, name) for size, name in scales if value >= size)
    return number_words(value // size, hindi, western) + [NAMES[name] if hindi else name] \
        + (number_words(value % size, hindi, western) if value % size else [])
