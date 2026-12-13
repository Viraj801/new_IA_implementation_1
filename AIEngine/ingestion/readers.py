"""Turn each supported file type into passages. Macros and links are never run."""
import codecs
import csv
import io
import re
import zipfile
from datetime import date, datetime, time
from pathlib import Path

import pypdfium2 as pdfium
from docx import Document
from docx.table import Table
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from ..errors import ReadError
from . import ocr, pdf_text
from .passages import Block, build_passages, clean

READER_VERSION = 3
MB = 1024 * 1024
MAX_FILE_BYTES = 100 * MB
MAX_OFFICE_UNPACKED = 500 * MB
MAX_PAGES = 2000
MAX_OCR_PAGES = 300
MAX_CELLS = 1_000_000
LOW_CONFIDENCE = 75
MIN_AGREEMENT = 0.6
OLD_OFFICE = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
OFFICE_PART = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml",
               ".pptx": "ppt/presentation.xml"}


def read_document(path: Path) -> dict:
    """Return {"passages", "warnings", "readerVersion"} and "pageCount" for PDFs."""
    path = Path(path)
    extension = path.suffix.lower()
    if extension in OLD_OFFICE:
        raise ReadError(f"{path.name}: old Office format. Open it and save it as "
                        f"{OLD_OFFICE[extension]}, then upload it again.")
    reader = READERS.get(extension)
    if reader is None:
        raise ReadError(f"{path.name}: this file type is not supported.")
    try:
        size = path.stat().st_size
        if size == 0:
            raise ReadError("the file is empty.")
        if size > MAX_FILE_BYTES:
            raise ReadError(f"the file is larger than {MAX_FILE_BYTES // MB} MB.")
        _check_content(path, extension)
        warnings: list[str] = []
        details: dict = {}
        blocks = reader(path, warnings, details)
        passages = build_passages(blocks)
    except (ReadError, ocr.OcrError) as error:
        raise ReadError(f"{path.name}: {error}") from error
    except Exception as error:  # parsers raise many kinds of error on damaged files
        raise ReadError(f"{path.name}: the file is damaged or cannot be read "
                        f"({type(error).__name__}).") from error
    if not passages:
        warnings.append("No text was found. Type the text or a description before approving.")
    return {"passages": passages, "warnings": warnings,
            "readerVersion": READER_VERSION, **details}


def _check_content(path: Path, extension: str) -> None:
    """Trust the bytes in the file, not its name."""
    with open(path, "rb") as source:
        start = source.read(1024)
    matches = {
        ".pdf": b"%PDF-" in start, ".png": start.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": start.startswith(b"\xff\xd8\xff"), ".jpeg": start.startswith(b"\xff\xd8\xff"),
        ".webp": start.startswith(b"RIFF") and start[8:12] == b"WEBP",
    }
    if not matches.get(extension, True):
        raise ReadError(f"the content is not a real {extension} file.")
    if extension in OFFICE_PART:
        if start.startswith(b"\xd0\xcf\x11\xe0"):
            raise ReadError("the file is password protected or in an old Office format.")
        if not zipfile.is_zipfile(path):
            raise ReadError(f"the content is not a real {extension} file.")
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if OFFICE_PART[extension] not in {member.filename for member in members}:
                raise ReadError(f"the content is not a real {extension} file.")
            if len(members) > 20_000 \
                    or sum(member.file_size for member in members) > MAX_OFFICE_UNPACKED:
                raise ReadError("the file is too large when unpacked.")


# ---- PDF and pictures ----

def _read_pdf(path: Path, warnings: list, details: dict) -> list[Block]:
    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise ReadError("the PDF is password protected.") from error
        raise
    blocks, ocr_pages = [], 0
    heading, heading_page = None, 0
    with pdf:
        details["pageCount"] = len(pdf)
        if len(pdf) > MAX_PAGES:
            raise ReadError(f"the PDF has more than {MAX_PAGES} pages.")
        for number in range(1, len(pdf) + 1):
            page = pdf[number - 1]
            text_page = page.get_textpage()
            text = text_page.get_text_bounded()
            readable = _is_readable(text) and not pdf_text.uses_old_font(text_page)
            letters = pdf_text.characters(text_page) if readable else []
            hindi = readable and pdf_text.DEVANAGARI.search(text)
            large = pdf_text.large_lines(text_page) if readable else set()
            text_page.close()
            if readable and (not hindi or not ocr.available()):
                lines = [line.strip() for line in pdf_text.plain_text(letters).splitlines()
                         if line.strip()]
                longest = max(map(len, lines), default=0)
                # A section can continue on the next page. After that its heading is too far away.
                if heading_page < number - 1:
                    heading = None
                for found, below in pdf_text.split_headings(lines, large):
                    if found:
                        heading, heading_page = found, number
                        if not below:  # keep a heading that has no text of its own
                            blocks.append(Block(found, {"page": number}, found))
                    blocks += [Block(line, {"page": number}, heading)
                               for line in ocr.join_lines(below, longest)]
                lines = []
                if hindi:
                    warnings.append(f"Page {number}: Hindi words may be split, because "
                                    "picture reading is not set up.")
            elif not readable and _is_blank(page):
                lines = []
            else:
                ocr_pages += 1
                if ocr_pages > MAX_OCR_PAGES:
                    raise ReadError(f"more than {MAX_OCR_PAGES} scanned or Hindi pages. "
                                    "Split the PDF.")
                # 300 dots per inch, reduced for very large pages.
                scale = min(300 / 72, 5000 / max(page.get_size()))
                image = page.render(scale=scale).to_pil()
                lines = _ocr(image, warnings, f"Page {number}") if not hindi \
                    else _hindi_page(image, letters, warnings, number)
            page.close()
            blocks += [Block(line, {"page": number}) for line in lines]
    return blocks


def _hindi_page(image: Image.Image, letters: list, warnings: list, number: int) -> list[str]:
    paragraphs, confidence = ocr.read_image(image)
    text, agreement = pdf_text.combine(letters, "\n".join(paragraphs))
    if agreement < MIN_AGREEMENT and confidence >= LOW_CONFIDENCE:
        warnings.append(f"Page {number}: the text stored in the PDF does not match the page, "
                        "so the page was read as a picture. Check it carefully.")
        return [line for paragraph in paragraphs for line in paragraph.splitlines()]
    return ocr.join_lines(text.splitlines())


def _is_readable(text: str) -> bool:
    letters = [character for character in text if not character.isspace()]
    broken = sum(character in "�\x00" or "" <= character <= ""
                 for character in letters)
    return len(letters) >= 20 and broken < 0.1 * len(letters)


def _is_blank(page) -> bool:
    darkest, lightest = page.render(scale=0.5).to_pil().convert("L").getextrema()
    return lightest - darkest < 10


def _read_picture(path: Path, warnings: list, details: dict) -> list[Block]:
    with Image.open(path) as image:
        if image.width * image.height > ocr.MAX_PIXELS:
            raise ReadError("the picture has too many pixels.")
        image.load()
        return [Block(line) for line in _ocr(image, warnings, "Picture")]


def _ocr(image: Image.Image, warnings: list, label: str) -> list[str]:
    paragraphs, confidence = ocr.read_image(image)
    if paragraphs:
        check = "Check it carefully." if confidence < LOW_CONFIDENCE else "Please check it."
        warnings.append(f"{label}: text was read from a picture "
                        f"({confidence:.0f}% confidence). {check}")
    return [line for paragraph in paragraphs for line in paragraph.splitlines()]


# ---- Office files ----

def _read_docx(path: Path, warnings: list, details: dict) -> list[Block]:
    document = Document(str(path))
    blocks, heading = [], None
    for item in document.iter_inner_content():
        if isinstance(item, Table):
            rows = [[cell.text for cell in row.cells] for row in item.rows]
            blocks += _table_blocks(rows, {}, heading)
            continue
        text = clean(item.text)
        style = (item.style.name or "") if item.style is not None else ""
        if text and (style.startswith("Heading") or style == "Title"):
            heading = text
        else:
            blocks.append(Block(text, heading=heading))
    if document.inline_shapes:
        warnings.append(f"{len(document.inline_shapes)} picture(s) inside the document were "
                        "not read. Upload them separately if they contain text.")
    if document.element.body.xpath(".//w:txbxContent"):
        warnings.append("Text boxes were not read. Add their text if it is needed.")
    return blocks


def _read_pptx(path: Path, warnings: list, details: dict) -> list[Block]:
    blocks, pictures = [], 0
    for number, slide in enumerate(Presentation(str(path)).slides, 1):
        location = {"slide": number}
        title = slide.shapes.title
        heading = clean(title.text_frame.text).replace("\n", " ") if title is not None else None
        waiting = list(slide.shapes)
        while waiting:
            shape = waiting.pop(0)
            if title is not None and shape.shape_id == title.shape_id:
                continue
            if hasattr(shape, "shapes"):
                waiting = list(shape.shapes) + waiting
            elif getattr(shape, "has_table", False) and shape.has_table:
                rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
                blocks += [Block(b.text, location, b.heading)
                           for b in _table_blocks(rows, location, heading)]
            elif shape.has_text_frame:
                blocks += [Block(paragraph.text, location, heading)
                           for paragraph in shape.text_frame.paragraphs]
            elif hasattr(shape, "image"):
                pictures += 1
        if heading and not any(b.location == location and b.text.strip() for b in blocks):
            blocks.append(Block(heading, location))
    if pictures:
        warnings.append(f"{pictures} picture(s) inside the slides were not read. "
                        "Upload them separately if they contain text.")
    return blocks


def _read_xlsx(path: Path, warnings: list, details: dict) -> list[Block]:
    blocks = []
    values = load_workbook(path, read_only=True, data_only=True)
    formulas = load_workbook(path, read_only=True, data_only=False)
    cells = missing = 0
    try:
        for sheet in values.worksheets:
            sheet.reset_dimensions()
            formula_sheet = formulas[sheet.title]
            formula_sheet.reset_dimensions()
            rows = []
            for row, formula_row in zip(sheet.iter_rows(values_only=True),
                                        formula_sheet.iter_rows(values_only=True)):
                cells += len(row)
                if cells > MAX_CELLS:
                    raise ReadError("the workbook has too many cells.")
                missing += sum(value is None and formula is not None
                               for value, formula in zip(row, formula_row))
                rows.append([_cell_text(value) for value in row])
            blocks += _table_blocks(rows, {"sheet": sheet.title}, None, number_rows=True)
    finally:
        values.close()
        formulas.close()
    if missing:
        warnings.append(f"{missing} formula(s) have no saved result. Open the file in Excel, "
                        "save it, and upload it again.")
    return blocks


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d" if value.time() == time() else "%Y-%m-%d %H:%M")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return f"{value:.10g}"
    return str(value)


def _table_blocks(rows: list[list[str]], location: dict, heading: str | None,
                  number_rows: bool = False) -> list[Block]:
    """Write each row as "column: value" so it can be understood alone."""
    blocks, header = [], None
    for number, row in enumerate(rows, 1):
        row = [clean(cell).replace("\n", " ") for cell in row]
        filled = [cell for cell in row if cell]
        if not filled:
            continue
        place = {**location, **({"row": number} if number_rows else {})}
        if header is None:
            if len(set(filled)) == 1:  # a title above the table
                heading = filled[0]
                blocks.append(Block(filled[0], place))
            else:
                header = row
            continue
        names = header + [""] * (len(row) - len(header))
        blocks.append(Block("; ".join(f"{name}: {cell}" if name else cell
                                      for name, cell in zip(names, row) if cell),
                            place, heading))
    if header and not any(block.heading == heading and ": " in block.text for block in blocks):
        blocks.append(Block("; ".join(filter(None, header)), location, heading))
    return blocks


# ---- Plain text ----

def _decode(path: Path, warnings: list) -> str:
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if b"\x00" in data:
        raise ReadError("the content is not plain text.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        warnings.append("The file is not saved as UTF-8, so some letters may be wrong.")
        return data.decode("cp1252", "replace")


def _read_text(path: Path, warnings: list, details: dict) -> list[Block]:
    paragraphs = re.split(r"\n\s*\n", _decode(path, warnings).replace("\r\n", "\n"))
    return [Block("\n".join(ocr.join_lines(p.splitlines()))) for p in paragraphs]


def _read_markdown(path: Path, warnings: list, details: dict) -> list[Block]:
    blocks, heading, lines, in_code = [], None, [], False

    def finish():
        if lines:
            blocks.append(Block("\n".join(lines), heading=heading))
            lines.clear()

    for line in _decode(path, warnings).splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        match = None if in_code else re.match(r"#{1,6}\s+(.*?)\s*#*$", line)
        if match:
            finish()
            heading = _plain(match[1])
        elif not line.strip():
            finish()
        else:
            lines.append(line if in_code else _plain(line))
    finish()
    return blocks


def _plain(text: str) -> str:
    """Remove Markdown marks but keep the words."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"(\*\*|__|`)", "", text).strip()


def _read_csv(path: Path, warnings: list, details: dict) -> list[Block]:
    text = _decode(path, warnings)
    try:
        dialect = csv.Sniffer().sniff(text[:10_000], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if sum(map(len, rows)) > MAX_CELLS:
        raise ReadError("the file has too many cells.")
    return [Block(b.text, b.location, b.heading)
            for b in _table_blocks(rows, {}, None, number_rows=True)]


READERS = {
    ".pdf": _read_pdf, ".docx": _read_docx, ".xlsx": _read_xlsx, ".pptx": _read_pptx,
    ".csv": _read_csv, ".txt": _read_text, ".md": _read_markdown,
    ".png": _read_picture, ".jpg": _read_picture, ".jpeg": _read_picture,
    ".webp": _read_picture,
}
