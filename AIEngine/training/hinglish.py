"""Write Hindi script the way people type Hinglish, with their varied spelling."""
import random
import re

from ..retrieval.words import CONSONANTS, VIRAMA, VOWELS, WORD, normalize

COMMON_WORDS = {
    "है": ["hai", "h", "he"], "हैं": ["hain", "hai"], "में": ["me", "mein", "main"],
    "क्या": ["kya"], "क्यों": ["kyu", "kyun", "kyon"], "कैसे": ["kaise", "kese"],
    "कब": ["kab"], "कहाँ": ["kahan", "kaha"], "कहां": ["kahan", "kaha"], "कौन": ["kaun", "kon"],
    "कितना": ["kitna"], "कितनी": ["kitni"], "कितने": ["kitne"], "किस": ["kis"],
    "किसने": ["kisne"], "किसे": ["kise"], "का": ["ka"], "की": ["ki"], "के": ["ke"],
    "को": ["ko"], "से": ["se"], "पर": ["par", "pe"], "ने": ["ne"], "और": ["aur", "or"],
    "था": ["tha"], "थी": ["thi"], "थे": ["the"], "नहीं": ["nahi", "nahin"], "लिए": ["liye"],
    "यह": ["yeh", "ye"], "वह": ["woh", "vo"], "एक": ["ek"], "हुआ": ["hua"], "गया": ["gaya"],
}


def to_hinglish(text: str, rng: random.Random) -> str:
    def replace(match):
        word = match[0]
        if not re.search("[ऀ-ॿ]", word):
            return word
        choices = COMMON_WORDS.get(word)
        return rng.choice(choices) if choices else _spell(normalize(word), rng)
    text = WORD.sub(replace, text).replace("।", "." if rng.random() < 0.3 else "")
    return text.strip() if rng.random() < 0.5 else text.strip(" ?.")


def _spell(word: str, rng: random.Random) -> str:
    sounds: list[str] = []  # an empty vowel "*" may be silent
    for position, character in enumerate(word):
        if character in CONSONANTS:
            sounds.append(CONSONANTS[character])
            following = word[position + 1:position + 2]
            if following != VIRAMA and following not in VOWELS:
                sounds.append("*")
            elif following in ("ं", "ँ"):
                sounds.append("*")
        elif character == "ा" and rng.random() < 0.15:
            sounds.append("aa")
        elif character in "ीई" and rng.random() < 0.2:
            sounds.append("ee")
        elif character in VOWELS:
            sounds.append(VOWELS[character])
        elif character.isdigit():
            sounds.append(character)
    # Hindi drops the unwritten "a" at the end, and between vowel-consonant pairs.
    for position, sound in enumerate(sounds):
        if sound != "*":
            continue
        last = position == len(sounds) - 1
        between = 2 <= position < len(sounds) - 2 and _vowel(sounds[position - 2]) \
            and not _vowel(sounds[position + 1]) and _vowel(sounds[position + 2])
        sounds[position] = "" if (last and len(sounds) > 2) or between else "a"
    result = "".join(sounds)
    if rng.random() < 0.2:
        result = result.replace("v", "w")
    return result


def _vowel(sound: str) -> bool:
    return sound in ("*", "a") or sound[:1] in "aeiou" and sound != ""


