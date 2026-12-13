"""Read text from pictures with the offline Tesseract program."""
import csv
import io
import os
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

LANGUAGES = "eng+hin"
MAX_PIXELS = 60_000_000
TIMEOUT_SECONDS = 180


class OcrError(Exception):
    pass


def tesseract_path() -> str | None:
    installed = Path(os.environ.get("ProgramFiles", "")) / "Tesseract-OCR" / "tesseract.exe"
    return str(installed) if installed.exists() else shutil.which("tesseract")


def tessdata_path() -> Path:
    configured = os.environ.get("VTHINK_TESSDATA")
    return Path(configured) if configured else \
        Path(os.environ.get("LOCALAPPDATA", Path.home())) / "VThink" / "tessdata"


def available() -> bool:
    return tesseract_path() is not None and all(
        (tessdata_path() / f"{language}.traineddata").exists()
        for language in LANGUAGES.split("+"))


def read_image(image: Image.Image) -> tuple[list[str], float]:
    """Return paragraphs and the average confidence from 0 to 100."""
    if not available():
        raise OcrError("Picture reading is not set up. Run scripts\\setup.ps1.")
    if image.width * image.height > MAX_PIXELS:
        raise OcrError("The picture has too many pixels.")
    image = ImageOps.exif_transpose(image)  # phone photos store rotation separately
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        page = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(page, image)
    image = image.convert("L")
    if max(image.size) < 1500:  # small letters are read better when enlarged
        image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
    data = io.BytesIO()
    image.save(data, "PNG")
    try:
        result = subprocess.run(
            [tesseract_path(), "stdin", "stdout", "--tessdata-dir", str(tessdata_path()),
             "-l", LANGUAGES, "--dpi", "300", "-c", "tessedit_create_tsv=1"],
            input=data.getvalue(), capture_output=True, timeout=TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as error:
        raise OcrError("Reading the picture took too long.") from error
    if result.returncode:
        raise OcrError("The picture could not be read: "
                       + result.stderr.decode("utf-8", "replace").strip()[-200:])

    lines: dict[tuple, list[str]] = {}
    confidences = []
    rows = csv.DictReader(io.StringIO(result.stdout.decode("utf-8")),
                          delimiter="\t", quoting=csv.QUOTE_NONE)
    if "conf" not in (rows.fieldnames or []):
        raise OcrError("Tesseract gave an unexpected answer.")
    for row in rows:
        # Tesseract puts invisible joiners inside some Hindi words.
        word = re.sub("[\u200b-\u200d]", "", row["text"] or "").strip()
        if row["level"] == "5" and word:
            key = (int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))
            lines.setdefault(key, []).append(word)
            confidences.append(float(row["conf"]))
    paragraphs: dict[tuple, list[str]] = {}
    for (block, paragraph, _), words in lines.items():
        paragraphs.setdefault((block, paragraph), []).append(" ".join(words))
    average = sum(confidences) / len(confidences) if confidences else 0.0
    return ["\n".join(join_lines(found)) for found in paragraphs.values()], average


def join_lines(lines: list[str], longest: int = 0) -> list[str]:
    """Undo line wrapping. A clearly short line is treated as a heading or an ending.

    longest is the longest line of the whole page, when only a part of it is given.
    """
    lines = [line.strip() for line in lines if line.strip()]
    longest = max([longest, *map(len, lines)])
    known = {word.lower() for line in lines for word in re.findall(r"\w+", line)}
    result: list[str] = []
    previous = ""
    for line in lines:
        wrapped = previous and len(previous) > 0.7 * longest \
            and not previous.endswith((".", "!", "?", ":", "।", "॥")) \
            and not line.startswith(("•", "-", "*", "–"))
        if wrapped and result[-1].endswith("-") and line[:1].islower():
            # Keep the hyphen of "role-based" unless the joined word is used elsewhere.
            first, second = re.search(r"\w*(?=-$)", result[-1])[0], re.match(r"\w+", line)[0]
            joined = (first + second).lower() in known
            result[-1] = (result[-1][:-1] if joined else result[-1]) + line
        elif wrapped:
            result[-1] += " " + line
        else:
            result.append(line)
        previous = line
    return result
