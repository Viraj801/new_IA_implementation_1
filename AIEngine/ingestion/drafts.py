"""Drafts: text waiting for the admin to check it. Drafts are never searched.

Working/extracted_cache/<draft>/
    draft.json            title, space, file details, warnings
    originals/1/<name>    a copy of the uploaded file
    review/1.txt          the text, which the admin can edit
"""
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from ..bundles import BundleError, BundleInfo, DocumentInput, KnowledgeStore
from ..bundles.format import SPACE_ID, require_id
from .readers import ReadError, read_document

DRAFT_ID = re.compile(r"draft_[0-9a-f]{12}")
MARKER = re.compile(r"\[\[passage (\d+)(?: \|.*)?\]\]")
TAUGHT_FILE = "Taught answer.md"
HELP = ("# Check this text against the original file and correct any mistakes.\n"
        "# Keep the [[passage ...]] lines. To remove a passage, delete its text.\n")


class DraftStore:
    def __init__(self, store: KnowledgeStore):
        self.store = store
        self.folder = store.root / "Working" / "extracted_cache"
        self.folder.mkdir(exist_ok=True)

    def create(self, space_id: str, title: str, files: list[Path],
               bundle_id: str | None = None) -> str:
        require_id(SPACE_ID, space_id, "knowledge space")
        if not files:
            raise ReadError("Choose at least one file.")
        if bundle_id is not None and self.store.inspect(bundle_id).space_id != space_id:
            raise BundleError("This bundle belongs to a different knowledge space.")
        draft_id = f"draft_{uuid.uuid4().hex[:12]}"
        folder = self.folder / draft_id
        documents = []
        try:
            (folder / "review").mkdir(parents=True)
            for number, source in enumerate(map(Path, files), 1):
                copy = folder / "originals" / str(number) / source.name
                copy.parent.mkdir(parents=True)
                try:
                    shutil.copyfile(source, copy)
                except OSError as error:
                    raise ReadError(f"Cannot read {source}: {error.strerror}") from error
                extracted = read_document(copy)
                documents.append({"fileName": source.name, **extracted})
                self._review_path(folder, number).write_text(
                    _to_review(extracted["passages"]), "utf-8")
            (folder / "draft.json").write_text(json.dumps(
                {"draftId": draft_id, "spaceId": space_id, "title": title,
                 "bundleId": bundle_id, "documents": documents},
                ensure_ascii=False, indent=2), "utf-8")
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return draft_id

    def teach(self, space_id: str, question: str, text: str, actor: str) -> BundleInfo:
        """Make approved knowledge from one question and its answer, checked by an admin.

        Teaching the same question again makes a new version of the same bundle.
        """
        question = " ".join(question.split()).lstrip("# ")
        lines = [line.strip().lstrip("#`").strip() for line in text.splitlines()]
        if not question or not any(lines):
            raise ReadError("Write the question and its answer.")
        old = next((bundle["bundleId"] for bundle in self.store.list_bundles(space_id)
                    if bundle["title"] == question
                    and [d["fileName"] for d in bundle["documents"]] == [TAUGHT_FILE]), None)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / TAUGHT_FILE
            path.write_text(f"# {question}\n\n" + "\n".join(filter(None, lines)) + "\n", "utf-8")
            draft_id = self.create(space_id, question, [path], old)
        try:
            return self.approve(draft_id, actor)
        except BaseException:
            self.discard(draft_id)
            raise

    def list_drafts(self) -> list[dict]:
        return [json.loads(path.read_text("utf-8"))
                for path in sorted(self.folder.glob("draft_*/draft.json"))]

    def get(self, draft_id: str) -> dict:
        return json.loads((self._folder(draft_id) / "draft.json").read_text("utf-8"))

    def review_files(self, draft_id: str) -> list[Path]:
        folder = self._folder(draft_id)
        return [self._review_path(folder, number)
                for number in range(1, len(self.get(draft_id)["documents"]) + 1)]

    def texts(self, draft_id: str) -> list[list[dict]]:
        """The current text of every passage, for editing on a page."""
        result = []
        for path, document in zip(self.review_files(draft_id), self.get(draft_id)["documents"]):
            kept = {p["passage"]: p["text"] for p in _from_review(
                path.read_text("utf-8-sig"), document["passages"], document["fileName"])}
            originals = document["passages"] or [{"text": ""}]
            result.append([{"place": describe(passage), "text": kept.get(number, "")}
                           for number, passage in enumerate(originals, 1)])
        return result

    def save_texts(self, draft_id: str, number: int, texts: list[str]) -> None:
        """Replace the text of one file. An empty text removes that passage."""
        documents = self.get(draft_id)["documents"]
        if not 1 <= number <= len(documents):
            raise ReadError("This file is not in the draft.")
        passages = documents[number - 1]["passages"] or [{"text": ""}]
        if len(texts) != len(passages):
            raise ReadError("The number of passages changed. Open the draft again.")
        if any(MARKER.fullmatch(line.strip()) for text in texts for line in text.splitlines()):
            raise ReadError("The text contains a line reserved for the program: [[passage ...]]")
        path = self._review_path(self._folder(draft_id), number)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(_to_review([{**passage, "text": text} for passage, text
                                         in zip(passages, texts)]), "utf-8")
        temporary.replace(path)

    def approve(self, draft_id: str, actor: str = "local") -> BundleInfo:
        """Build a bundle from the checked text and allow it to be used."""
        folder, draft = self._folder(draft_id), self.get(draft_id)
        inputs = []
        for number, document in enumerate(draft["documents"], 1):
            text = self._review_path(folder, number).read_text("utf-8-sig")
            passages = [{key: value for key, value in passage.items() if key != "passage"}
                        for passage in _from_review(text, document["passages"],
                                                    document["fileName"])]
            if not passages:
                raise ReadError(f"{document['fileName']}: there is no text to learn from.")
            extracted = {key: value for key, value in document.items() if key != "fileName"}
            inputs.append(DocumentInput(
                folder / "originals" / str(number) / document["fileName"],
                {**extracted, "passages": passages}))
        info = self.store.create(draft["spaceId"], draft["title"], inputs,
                                 draft["bundleId"], actor)
        self.store.set_active(info.bundle_id, True, actor)
        shutil.rmtree(folder)
        return info

    def discard(self, draft_id: str) -> None:
        shutil.rmtree(self._folder(draft_id))

    def _folder(self, draft_id: str) -> Path:
        require_id(DRAFT_ID, draft_id, "draft ID")
        folder = self.folder / draft_id
        if not (folder / "draft.json").exists():
            raise ReadError(f"Draft not found: {draft_id}")
        return folder

    @staticmethod
    def _review_path(folder: Path, number: int) -> Path:
        return folder / "review" / f"{number}.txt"


def describe(passage: dict) -> str:
    """For example: page 2, Leave policy"""
    parts = [f"{key} {passage[key]}" for key in ("page", "sheet", "slide", "row")
             if key in passage]
    return ", ".join(parts + ([passage["heading"]] if passage.get("heading") else []))


def _to_review(passages: list[dict]) -> str:
    parts = [HELP]
    for number, passage in enumerate(passages or [{"text": ""}], 1):
        place = describe(passage).replace("]]", "] ]").replace("\n", " ")
        parts.append(f"[[passage {number}{' | ' + place if place else ''}]]\n"
                     f"{passage['text']}\n")
    return "\n".join(parts)


def _from_review(text: str, passages: list[dict], file_name: str) -> list[dict]:
    originals = passages or [{"text": ""}]
    result, seen, current = [], set(), None
    for line in text.splitlines():
        match = MARKER.fullmatch(line.strip())
        if match:
            number = int(match[1])
            if not 1 <= number <= len(originals) or number in seen:
                raise ReadError(f"{file_name}: passage line {line.strip()} was changed.")
            seen.add(number)
            current = {**originals[number - 1], "text": "", "passage": number}
            result.append(current)
        elif current is not None:
            current["text"] += line + "\n"
        elif line.strip() and not line.startswith("#"):
            raise ReadError(f"{file_name}: put text below a [[passage ...]] line.")
    for passage in result:
        passage["text"] = passage["text"].strip()
    return [passage for passage in result if passage["text"]]
