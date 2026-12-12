"""Repair Hindi text taken from PDFs.

PDFs often store Hindi letters correctly but without real spaces, so the PDF library
guesses them and splits words: "कर्मचा री". OCR sees the correct word spacing but
sometimes misreads letters. This takes the letters from the PDF and the spacing from OCR.
"""
import ctypes
import re
from difflib import SequenceMatcher

import pypdfium2.raw as raw

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
VOWEL_SIGNS = set("ािीोौॉः")
# Old fonts draw Hindi shapes for Latin letters, so their stored text is meaningless.
OLD_FONTS = re.compile(r"kruti|krdev|devlys|chanakya|shusha|shivaji|walkman|agra|"
                       r"aps-|dv-?tt|dvb-?tt|bhaskar|4cgandhi", re.IGNORECASE)
MAX_SIGN_GAP = 0.25  # part of the letter height


def uses_old_font(text_page) -> bool:
    buffer, flags = ctypes.create_string_buffer(256), ctypes.c_int()
    count = text_page.count_chars()
    for index in range(0, count, max(1, count // 200)):
        if raw.FPDFText_GetFontInfo(text_page, index, buffer, 256, ctypes.byref(flags)) \
                and OLD_FONTS.search(buffer.value.decode("utf-8", "replace")):
            return True
    return False


def characters(text_page) -> list[tuple[str, str]]:
    """Each letter with what comes before it: "", a space or a new line."""
    result, before, previous = [], "", None
    for index in range(text_page.count_chars()):
        character = chr(raw.FPDFText_GetUnicode(text_page, index))
        if character in "\r\n":
            before = "\n"
        elif character.isspace():
            before = before or " "
        elif character.isprintable() or character in "\u200c\u200d":
            if before == " " and previous is not None and result[-1][0] in VOWEL_SIGNS:
                gap = text_page.get_charbox(index, loose=True)[0] \
                    - text_page.get_charbox(previous, loose=True)[2]
                size = raw.FPDFText_GetFontSize(text_page, previous)
                if abs(gap) < MAX_SIGN_GAP * size:
                    before = ""
            result.append((character, before))
            before, previous = "", index
    return result


def combine(letters: list[tuple[str, str]], ocr_text: str) -> tuple[str, float]:
    """Return the repaired text and how well both sources agree, from 0 to 1."""
    seen, spaced = [], []
    space = False
    for character in ocr_text:
        if character.isspace():
            space = True
        else:
            seen.append(character)
            spaced.append(space)
            space = False
    stored = "".join(character for character, _ in letters)
    matcher = SequenceMatcher(None, stored, "".join(seen), autojunk=False)
    gaps = [before for _, before in letters]
    matched = 0
    for start, ocr_start, size in matcher.get_matching_blocks():
        matched += size
        for offset in range(1, size):
            position = start + offset
            if gaps[position] != "\n" \
                    and DEVANAGARI.search(stored[position - 1:position + 1]):
                gaps[position] = " " if spaced[ocr_start + offset] else ""
    text = "".join(gap + character for gap, character in zip(gaps, stored))
    agreement = 2 * matched / (len(stored) + len(seen)) if stored or seen else 1.0
    return re.sub(r" +(?=[।॥])", "", text).strip(), agreement
