"""Turn text into search words for English, Hindi and Hinglish.

Each word gets two forms:
  exact  the word with simple endings removed, for example "policies" -> "policy"
  sound  a rough sound key shared by Hindi script and Hinglish,
         for example "छुट्टी", "chutti" and "chhutti" -> "cuti"
The sound key joins some different words, so search gives it a lower weight.
"""
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

WORD = re.compile(r"[ऀ-ॣ०-ॿ]+|[^\W_]+")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
VIRAMA, NUKTA = "्", "़"

CONSONANTS = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह",
    "k kh g gh n ch ch j jh n t th d dh n t th d dh n p ph b bh m y r l l v sh sh s h".split()))
VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri", "ए": "e",
    "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e", "ऎ": "e", "ऒ": "o",
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai",
    "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e", "ॆ": "e", "ॊ": "o",
    "ं": "n", "ँ": "n", "ः": "h",
}

# Words that carry little meaning. Negative words are kept on purpose.
STOPWORDS = set("""
a an the is are was were be been am do does did have has had of in on at to for from by with
and or as it its this that these those there i me my we our you your he she they them his her
their what which who whom whose when where why how many much can could will would shall should
may might please tell about any some if then than so get gets got
hai hain tha thi the ho hota hoti hote ka ki ke ko se me mein main par aur ya ye yeh wo woh vo
kya kyu kyun kaise kab kahan kaun kitna kitni kitne kis kise kisko mujhe mera meri mere hum ham
hamara aap aapka aapki ap apka batao bataiye bataye bhi hi to jo milta milti milte milega milegi
है हैं था थी थे हो होता होती होते का की के को से में मैं पर और या यह ये वह वो क्या क्यों कैसे कब
कहाँ कहां कौन कितना कितनी कितने किस किसे किसको मुझे मेरा मेरी मेरे हम हमारा आप आपका आपकी बताओ
बताइए भी ही तो जो एक मिलता मिलती मिलते मिलेगा मिलेगी
""".split())


@dataclass(frozen=True)
class Word:
    exact: str
    sound: str | None  # None for numbers and very short keys


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    # Remove joiners and the nukta dot, which people often leave out.
    text = unicodedata.normalize("NFD", text).replace(NUKTA, "")
    text = re.sub(r"[​-‍⁠]", "", text)
    text = unicodedata.normalize("NFC", text)
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii()
                   and unicodedata.digit(c, None) is not None else c for c in text)


def words(text: str, drop_stopwords: bool = False) -> list[Word]:
    result = []
    # "12,000" and "12000" should match.
    text = re.sub(r"(?<=\d),(?=\d)", "", normalize(text))
    for token in WORD.findall(text):
        if drop_stopwords and token in _STOPWORDS:
            continue
        if any(character.isdigit() for character in token):
            result.append(Word(token, None))
            continue
        sound = sound_key(token)
        exact = token if DEVANAGARI.search(token) else _english_stem(token)
        result.append(Word(exact, sound if len(sound) >= 2 else None))
    return result


@lru_cache(maxsize=100_000)
def sound_key(token: str) -> str:
    key = _romanize(token) if DEVANAGARI.search(token) else token
    for pattern, replacement in _SOUND_RULES:
        key = pattern.sub(replacement, key)
    return key


def _romanize(token: str) -> str:
    result = []
    for position, character in enumerate(token):
        if character in CONSONANTS:
            result.append(CONSONANTS[character])
            following = token[position + 1:position + 2]
            if following != VIRAMA and following not in VOWELS:
                result.append("a")
        elif character in VOWELS:
            result.append(VOWELS[character])
    return "".join(result)


def _english_stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith(("ches", "shes", "sses", "xes")):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


_SOUND_RULES = [(re.compile(pattern), replacement) for pattern, replacement in (
    (r"chh?|tch", "C"),          # chh, ch
    (r"c(?=[eiy])", "s"), (r"c|q", "k"), (r"x", "ks"),
    (r"ph", "f"), (r"z", "j"), (r"w", "v"), (r"sh", "s"),
    (r"(?<=[kgjtdbC])h", ""),    # kh, gh, th, dh, bh
    (r"ee|ea|[ey]", "i"), (r"oo|o", "u"),
    (r"(?<=.)a", ""),            # people leave out or double this vowel
    (r"(?<=.)[iu]r$", "r"),      # doctor, डॉक्टर
    (r"(?<=[iu])h$", ""),        # yeh, ye
    (r"n(?=[pbm])", "m"),
    (r"(.)\1+", r"\1"),          # double letters
    (r"C", "c"),
    (r"(?<=..i)u?n$", ""),       # plural: chuttiyan, chuttiyon
)]
_STOPWORDS = {normalize(word) for word in STOPWORDS}
