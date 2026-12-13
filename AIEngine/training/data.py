"""Build training examples from the downloaded question-and-answer files.

Each example is one question with one passage. The target is the sentence that contains
the answer, or "no answer". See Documentation/DATA_LICENSES.md for the sources.
"""
import json
import random
import re
import zipfile
from array import array
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..inference.prompt import build_prompt
from ..ingestion.passages import MAX_WORDS, sentences
from ..tokenizer import Tokenizer
from .everyday import PLACES, everyday_examples
from .hinglish import to_hinglish


@dataclass
class Item:
    question: str
    sentences: list[str]
    target: int  # sentence number, or -1 when there is no answer
    heading: str | None = None


@dataclass
class Paragraph:
    title: str
    sentences: list[str]
    # (question, answer text, sentence number or -1)
    questions: list[tuple[str, str, int]]


def load_squad(data: dict) -> list[Paragraph]:
    result = []
    for article in data["data"]:
        title = article.get("title", "").replace("_", " ")
        for paragraph in article["paragraphs"]:
            text = paragraph["context"]
            parts, spans, position = sentences(text), [], 0
            for part in parts:
                start = text.find(part, position)
                position = start + len(part)
                spans.append((start, position))
            questions = []
            for item in paragraph["qas"]:
                question = " ".join(item["question"].split())
                if item.get("is_impossible"):
                    questions.append((question, "", -1))
                    continue
                answer = item["answers"][0]
                number = next((n for n, (start, end) in enumerate(spans)
                               if start <= answer["answer_start"] < end), None)
                if number is not None and answer["text"][:20] in parts[number]:
                    questions.append((question, answer["text"], number))
            if questions:
                result.append(Paragraph(title, parts, questions))
    return result


def load_all(folder: Path) -> dict[str, list[Paragraph]]:
    def read(name):
        return load_squad(json.loads((folder / name).read_text("utf-8")))

    result = {"en_train": read("squad-train-v2.0.json"), "en_dev": read("squad-dev-v2.0.json"),
              "hi_dev": read("xquad.hi.json")}
    with zipfile.ZipFile(folder / "MLQA_V1.zip") as archive:
        for key, name in (("hi_train", "test/test-context-hi-question-hi"),
                          ("cross_train", "test/test-context-en-question-hi")):
            result[key] = load_squad(json.loads(archive.read(f"MLQA_V1/{name}.json")))
    return result


def window(parts: list[str], target: int, rng: random.Random,
           near: int | None = None) -> tuple[list[str], int]:
    """Cut a passage to the size used by the app, keeping the target sentence."""
    limit = rng.randint(MAX_WORDS // 4, MAX_WORDS)
    middle = target if target >= 0 else rng.randrange(len(parts)) if near is None else near
    first = last = middle
    total = len(parts[middle].split())
    while True:
        options = [n for n in (first - 1, last + 1)
                   if 0 <= n < len(parts) and total + len(parts[n].split()) <= limit]
        if not options:
            break
        chosen = rng.choice(options)
        total += len(parts[chosen].split())
        first, last = min(first, chosen), max(last, chosen)
    return parts[first:last + 1], target - first if target >= 0 else -1


def make_items(paragraphs: list[Paragraph], rng: random.Random, other_share: float,
               question=lambda text: text) -> list[Item]:
    """Real pairs, plus the same questions with a different passage that has no answer."""
    items = []
    for number, paragraph in enumerate(paragraphs):
        for text, answer, target in paragraph.questions:
            heading = paragraph.title if paragraph.title and rng.random() < 0.3 else None
            parts, new_target = window(paragraph.sentences, target, rng)
            items.append(Item(question(text), parts, new_target, heading))
            if target >= 0 and rng.random() < other_share:
                # A nearby paragraph is usually about the same topic, which makes it harder.
                other = paragraphs[(number + rng.choice((-3, -2, -1, 1, 2, 3)))
                                   % len(paragraphs)]
                parts, _ = window(other.sentences, -1, rng)
                if answer.lower() not in " ".join(parts).lower():
                    items.append(Item(question(text), parts, -1, heading))
    return items


def missing_items(paragraphs: list[Paragraph], rng: random.Random, share: float,
                  question=lambda text: text) -> list[Item]:
    """Real questions whose answer was taken out of the passage, so "no answer" is right.

    The rest of the passage is about the same subject, as in a file that lacks one fact.
    """
    items = []
    for paragraph in paragraphs:
        for text, answer, target in paragraph.questions:
            rest = paragraph.sentences[:max(target, 0)] + paragraph.sentences[target + 1:]
            if target < 0 or not rest or rng.random() >= share \
                    or answer.lower() in " ".join(rest).lower():
                continue
            parts, _ = window(rest, -1, rng, near=min(target, len(rest) - 1))
            heading = paragraph.title if paragraph.title and rng.random() < 0.3 else None
            items.append(Item(question(text), parts, -1, heading))
    return items


def everyday_items(count: int, rng: random.Random, places=PLACES) -> list[Item]:
    return [Item(*example) for example in everyday_examples(count, rng, places)]


# ---- Table rows, as produced from Excel files ----

PEOPLE = {"en": "Amit Neha Rahul Pooja Vikas Sunita Arjun Kavita Deepak Meena Imran Fatima John "
                "Mary Suresh Anita Manoj Rekha Sanjay Geeta".split(),
          "hi": "अमित नेहा राहुल पूजा विकास सुनीता अर्जुन कविता दीपक मीना इमरान फातिमा सुरेश अनीता "
                "मनोज रेखा संजय गीता".split()}
FIELDS = {
    "en": {"Phone": ("phone number", "phone number"), "City": ("city", "city"),
           "Salary": ("salary", "salary"), "Department": ("department", "department"),
           "Age": ("age", "age"), "Email": ("email", "email id"),
           "Joining date": ("joining date", "joining date"), "Price": ("price", "price"),
           "Marks": ("marks", "marks"), "Room": ("room number", "room number")},
    "hi": {"फोन": ("फोन नंबर", ""), "शहर": ("शहर", ""), "वेतन": ("वेतन", ""), "विभाग": ("विभाग", ""),
           "आयु": ("आयु", ""), "अंक": ("अंक", ""), "कीमत": ("कीमत", ""), "कमरा": ("कमरा नंबर", "")},
}
ASK = {"en": ["What is the {f} of {n}?", "What is {n}'s {f}?", "{n} {f}", "Tell me the {f} of {n}."],
       "hi": ["{n} का {f} क्या है?", "{n} का {f} बताइए", "{n} का {f} कितना है?"],
       "hl": ["{n} ka {f} kya hai", "{n} ki {f} batao", "{n} ka {f} kitna hai"]}


def table_items(count: int, rng: random.Random) -> list[Item]:
    items = []
    for _ in range(count):
        script = rng.choice(("en", "en", "hi"))
        language = rng.choice(("en", "hl")) if script == "en" else rng.choice(("hi", "hl"))
        people = rng.sample(PEOPLE[script], rng.randint(2, 6))
        fields = rng.sample(list(FIELDS[script]), rng.randint(2, 4))
        label = "Name" if script == "en" else "नाम"
        rows = ["; ".join([f"{label}: {person}"] + [f"{field}: {_value(rng)}" for field in fields])
                for person in people]
        target, person, field = rng.randrange(len(rows)), None, rng.choice(fields)
        person = people[target]
        chance = rng.random()
        if chance < 0.25:
            person = rng.choice([p for p in PEOPLE[script] if p not in people])
            target = -1
        elif chance < 0.5:
            field = rng.choice([f for f in FIELDS[script] if f not in fields])
            target = -1
        name = FIELDS[script][field][1 if language == "hl" and script == "en" else 0]
        question = rng.choice(ASK[language]).format(f=name, n=person)
        if language == "hl":
            question = to_hinglish(question, rng)
        if rng.random() < 0.4 and target >= 0:  # Excel rows arrive one at a time
            rows, target = [rows[target]], 0
        items.append(Item(question, rows, target, "Staff" if rng.random() < 0.3 else None))
    return items


def _value(rng: random.Random) -> str:
    return rng.choice((str(rng.randint(1, 99)), str(rng.randint(100, 99999)),
                       rng.choice(("Delhi", "Pune", "Sales", "Store", "2024-05-12", "Blue"))))


# ---- Numbers for the model ----

def encode_items(items: list[Item], tokenizer: Tokenizer, context: int) -> dict[str, np.ndarray]:
    """Store all examples in flat arrays, which use little memory."""
    # Python lists of this many numbers would need several gigabytes.
    tokens, marks, starts, targets = array("H"), array("B"), [0], []
    for item in items:
        prompt = build_prompt(tokenizer, item.question, "\n".join(item.sentences),
                              item.heading, context)
        if not prompt.sentences or item.target >= len(prompt.positions):
            continue
        tokens.extend(prompt.tokens)
        marks.extend(prompt.marks)
        starts.append(len(tokens))
        targets.append(prompt.positions[item.target] if item.target >= 0 else -1)
    return {"tokens": np.array(tokens, np.uint16), "marks": np.array(marks, np.uint8),
            "starts": np.array(starts, np.int64), "targets": np.array(targets, np.int16)}


def language_text(data: dict[str, list[Paragraph]]) -> list[str]:
    texts = [" ".join(p.sentences) for key in ("en_train", "hi_train") for p in data[key]]
    return [re.sub(r"\s+", " ", text) for text in texts]
