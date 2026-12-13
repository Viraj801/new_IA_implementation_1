"""Repair text taken from PDFs.

PDFs often store letters without real spaces, so the PDF library guesses them and
sometimes splits words. Two repairs are made:
- Spaced-out headings ("TEC H N ICAL"): a guessed space is removed when it is no wider
  than the normal gap between the letters of that line.
- Hindi ("कर्मचा री"): the letters come from the PDF and the word spacing from OCR, because
  OCR sees the spacing correctly but sometimes misreads letters.
"""
import ctypes
import re
from difflib import SequenceMatcher
from statistics import median

import pypdfium2.raw as raw

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
VOWEL_SIGNS = set("ािीोौॉः")
# Old fonts draw Hindi shapes for Latin letters, so their stored text is meaningless.
OLD_FONTS = re.compile(r"kruti|krdev|devlys|chanakya|shusha|shivaji|walkman|agra|"
                       r"aps-|dv-?tt|dvb-?tt|bhaskar|4cgandhi", re.IGNORECASE)
MAX_SIGN_GAP = 0.25  # part of the letter height
SPACED_OUT = 0.05    # letters of normal text almost touch
EXTRA_GAP = 0.1      # a real space is at least this much wider than the letter gap
LARGER = 1.2         # a heading is at least this much larger than normal text
LINE_HYPHENS = "\x02\ufffe"  # how the PDF library reports a hyphen at the end of a line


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
    found, before, guessed = [], "", False  # [letter, before, space was guessed, index]
    for index in range(text_page.count_chars()):
        character = chr(raw.FPDFText_GetUnicode(text_page, index))
        if character in "\r\n":
            before = "\n"
        elif character.isspace():
            before = before or " "
            guessed = bool(raw.FPDFText_IsGenerated(text_page, index))
        elif character.isprintable() or character in "\u200c\u200d" + LINE_HYPHENS:
            found.append([character, before, guessed and before == " ", index])
            before, guessed = "", False

    start = 0
    for end in range(1, len(found) + 1):
        if end == len(found) or found[end][1] == "\n":
            _remove_false_spaces(text_page, found[start:end])
            start = end
    return [(character, before) for character, before, _, _ in found]


def large_lines(text_page) -> set[str]:
    """Lines in clearly larger letters than the rest of the page, without their spaces."""
    lines, sizes = [("", [])], []
    for index in range(text_page.count_chars()):
        character = chr(raw.FPDFText_GetUnicode(text_page, index))
        if character in "\r\n":
            lines.append(("", []))
        elif not character.isspace():
            size = raw.FPDFText_GetFontSize(text_page, index)
            sizes.append(size)
            lines[-1] = (lines[-1][0] + character, lines[-1][1] + [size])
    usual = median(sizes) if sizes else 0
    return {text for text, found in lines if found and median(found) >= LARGER * usual}


def is_heading(line: str, large: set[str]) -> bool:
    """A short line in capital or larger letters, for example "TECHNICAL SKILLS"."""
    if len(line.split()) > 10 or line.endswith((".", ",", ";", "।")) \
            or sum(character.isalpha() for character in line) < 4:
        return False
    if "".join(line.split()) in large:
        return True
    return line.isupper() and not re.search(r"[\d@/|=]", line) \
        and any(len(word) >= 5 for word in re.findall(r"\w+", line))


def split_headings(lines: list[str], large: set[str]) -> list[tuple[str | None, list[str]]]:
    """Each heading with the lines below it. The first part has no heading of its own."""
    marks = [is_heading(line, large) for line in lines]
    parts: list[tuple[str | None, list[str]]] = [(None, [])]
    for place, line in enumerate(lines):
        start = end = place  # many such lines together are ordinary text in capitals
        while start and marks[start - 1]:
            start -= 1
        while end + 1 < len(lines) and marks[end + 1]:
            end += 1
        if marks[place] and end - start < 2:
            parts.append((line, []))
        else:
            parts[-1][1].append(line)
    return parts


def _remove_false_spaces(text_page, line: list[list]) -> None:
    if not any(guessed for _, _, guessed, _ in line):
        return
    gaps = [None]
    for previous, current in zip(line, line[1:]):
        size = raw.FPDFText_GetFontSize(text_page, previous[3]) or 1
        gaps.append((text_page.get_charbox(current[3], loose=True)[0]
                     - text_page.get_charbox(previous[3], loose=True)[2]) / size)
    inside = [gap for gap, item in zip(gaps, line) if gap is not None and not item[1]]
    usual = median(inside) if inside else 0.0
    for position in range(1, len(line)):
        if not line[position][2]:
            continue
        gap, previous = gaps[position], line[position - 1][0]
        if previous in VOWEL_SIGNS and abs(gap) < MAX_SIGN_GAP \
                or usual > SPACED_OUT and 0 <= gap < usual + EXTRA_GAP:
            line[position][1] = ""


def plain_text(letters: list[tuple[str, str]]) -> str:
    return fix_hyphens("".join(before + character for character, before in letters))


def fix_hyphens(text: str) -> str:
    """Decide whether a hyphen at a line end belongs to the word, as in "role-based".

    It is removed only when the joined word also appears elsewhere on the page.
    """
    known = {word.lower() for word in re.findall(r"\w+", text)}

    def join(match):
        first, second = match[1], match[2]
        return first + ("" if (first + second).lower() in known else "-") + second
    text = re.sub(rf"(\w+)[{LINE_HYPHENS}]\s*(\w+)", join, text)
    return re.sub(rf"[{LINE_HYPHENS}]", "-", text)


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
    return fix_hyphens(re.sub(r" +(?=[।॥])", "", text)).strip(), agreement
