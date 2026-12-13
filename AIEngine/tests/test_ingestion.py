import zipfile
from datetime import date

import pytest
from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation

from AIEngine.bundles import BundleError, KnowledgeStore
from AIEngine.config import Limits
from AIEngine.ingestion import DraftStore, ReadError, ocr, pdf_text, read_document
from AIEngine.ingestion.passages import MAX_WORDS, Block, build_passages, sentences
from AIEngine.retrieval import SearchEngine

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not set up")


def texts(path):
    return [passage["text"] for passage in read_document(path)["passages"]]


def text_pdf(path, *pages):
    """Write a tiny PDF with real text, one string of lines per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        content = "BT /F1 12 Tf 72 720 Td 16 TL " + " ".join(
            f"({line}) Tj T*" for line in lines) + " ET"
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents "
                       f"{len(objects)} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    data, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n"
    start = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    data += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    data += f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF"
    path.write_bytes(data.encode("latin-1"))
    return path


def picture(text, font="arial.ttf", size=44):
    image = Image.new("RGB", (1500, 300), "white")
    ImageDraw.Draw(image).text((60, 90), text, fill="black",
                               font=ImageFont.truetype(font, size))
    return image


def test_pdf_keeps_pages(tmp_path):
    path = text_pdf(tmp_path / "a.pdf",
                    ["Leave policy", "Every employee of the company gets twelve days of paid",
                     "leave each year."],
                    ["The office opens at nine in the morning."])
    document = read_document(path)
    assert document["pageCount"] == 2
    assert document["passages"] == [
        {"text": "Leave policy\nEvery employee of the company gets twelve days of paid "
                 "leave each year.", "page": 1},
        {"text": "The office opens at nine in the morning.", "page": 2}]


def test_docx_headings_and_tables(tmp_path):
    document = Document()
    document.add_heading("Leave", 1)
    document.add_paragraph("Employees get 12 days.")
    table = document.add_table(2, 2)
    for cell, text in zip((c for row in table.rows for c in row.cells),
                          ("Type", "Days", "Sick", "7")):
        cell.text = text
    document.add_heading("समय", 1)
    document.add_paragraph("कार्यालय 9 बजे खुलता है।")
    document.save(tmp_path / "a.docx")
    passages = read_document(tmp_path / "a.docx")["passages"]
    assert passages == [
        {"text": "Employees get 12 days.\nType: Sick; Days: 7", "heading": "Leave"},
        {"text": "कार्यालय 9 बजे खुलता है।", "heading": "समय"}]


def test_xlsx_rows_stand_alone(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = "Staff"
    for row in (["Staff list"], [], ["Name", "Joined", "Salary"],
                ["Asha", date(2024, 4, 1), 45000.5], ["Ravi", None, "=1+1"]):
        sheet.append(row)
    book.save(tmp_path / "a.xlsx")
    document = read_document(tmp_path / "a.xlsx")
    assert document["passages"][1] == {
        "text": "Name: Asha; Joined: 2024-04-01; Salary: 45000.5",
        "sheet": "Staff", "row": 4, "heading": "Staff list"}
    assert "1 formula(s)" in document["warnings"][0]


def test_pptx_slides(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Safety"
    slide.placeholders[1].text = "Wear a helmet."
    deck.save(tmp_path / "a.pptx")
    assert read_document(tmp_path / "a.pptx")["passages"] == [
        {"text": "Wear a helmet.", "slide": 1, "heading": "Safety"}]


def test_text_files(tmp_path):
    (tmp_path / "a.md").write_text("# Leave\n\n**Twelve** days, see [rules](x).\n", "utf-8")
    assert read_document(tmp_path / "a.md")["passages"] == [
        {"text": "Twelve days, see rules.", "heading": "Leave"}]
    (tmp_path / "a.csv").write_text("नाम,शहर\nआशा,दिल्ली\n", "utf-8-sig")
    assert texts(tmp_path / "a.csv") == ["नाम: आशा; शहर: दिल्ली"]
    (tmp_path / "a.txt").write_text("नमस्ते", "utf-16")
    assert texts(tmp_path / "a.txt") == ["नमस्ते"]


@needs_ocr
def test_pictures_and_scanned_pdf(tmp_path):
    picture("The office opens at 9 in the morning").save(tmp_path / "a.png")
    document = read_document(tmp_path / "a.png")
    assert "office opens at 9" in document["passages"][0]["text"]
    assert "confidence" in document["warnings"][0]
    picture("कार्यालय सुबह नौ बजे खुलता है", "Nirmala.ttc").save(tmp_path / "b.pdf",
                                                              resolution=150)
    [passage] = read_document(tmp_path / "b.pdf")["passages"]
    assert passage["page"] == 1 and "कार्यालय" in passage["text"]


@needs_ocr
def test_empty_picture_asks_for_a_description(tmp_path):
    Image.new("RGB", (400, 300), "white").save(tmp_path / "a.png")
    document = read_document(tmp_path / "a.png")
    assert document["passages"] == [] and "description" in document["warnings"][-1]


@pytest.mark.parametrize("name, data, message", [
    ("a.pdf", b"not a pdf", "not a real"), ("a.pdf", b"%PDF-1.4 broken", "damaged"),
    ("a.docx", b"PK\x03\x04 broken", "not a real"), ("a.png", b"MZ program", "not a real"),
    ("a.docx", b"\xd0\xcf\x11\xe0 secret", "password protected"),
    ("a.txt", b"", "empty"), ("a.txt", b"a\x00b", "not plain text"),
    ("a.doc", b"x", r"save it as \.docx"), ("a.exe", b"MZ", "not supported")])
def test_bad_files_give_clear_errors(tmp_path, name, data, message):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ReadError, match=message):
        read_document(tmp_path / name)


def test_renamed_office_file_is_rejected(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.docx", "w") as archive:
        archive.writestr("other.xml", "x")
    with pytest.raises(ReadError, match="not a real"):
        read_document(tmp_path / "a.docx")


def test_long_text_is_split_without_losing_words():
    text = " ".join(f"Sentence number {n} has some words." for n in range(200))
    passages = build_passages([Block(text), Block("word " * 300, {"page": 2})])
    assert all(len(p["text"].split()) <= MAX_WORDS for p in passages)
    assert " ".join(p["text"].replace("\n", " ") for p in passages).split() \
        == (text + " " + "word " * 300).split()
    assert sentences("छुट्टी 12 दिन है। दर 3.5 है।") == ["छुट्टी 12 दिन है।", "दर 3.5 है।"]


def test_hindi_pdf_takes_letters_from_pdf_and_spaces_from_ocr():
    wrong = "प्रत्येक कर्मचा री को साल\nमें 12 छुट्टि याँ ।"
    letters, before = [], ""
    for character in wrong:
        if character.isspace():
            before = character
        else:
            letters.append((character, before))
            before = ""
    text, agreement = pdf_text.combine(letters, "प्रसेक कर्मचारी को साल में 12 छुट्टियाँ ।")
    assert text == "प्रत्येक कर्मचारी को साल\nमें 12 छुट्टियाँ।"
    assert agreement > 0.9
    assert pdf_text.combine(letters, "something else entirely")[1] < 0.5


def test_spaced_out_headings_stay_whole(tmp_path):
    # "2 Tc" puts a gap between letters, as designers often do in headings.
    path = text_pdf(tmp_path / "a.pdf", ["SWITCH) Tj T* 1.2 Tc (TECHNICAL SKILLS EDUCATION) Tj "
                                         "T* 0 Tc (Normal text stays as it was written here."])
    [_, passage] = read_document(path)["passages"]
    assert passage["heading"] == "TECHNICAL SKILLS EDUCATION"
    assert passage["text"] == "Normal text stays as it was written here."


def test_line_end_hyphens():
    assert pdf_text.fix_hyphens("role\x02based access") == "role-based access"
    assert pdf_text.fix_hyphens("employ\x02ees like other employees") \
        == "employees like other employees"
    assert ocr.join_lines(["We support role-", "based access for all users here"]) \
        == ["We support role-", "based access for all users here"]
    assert ocr.join_lines(["We now support very strict role-", "based access for all users"]) \
        == ["We now support very strict role-based access for all users"]


def test_old_hindi_fonts_are_recognised():
    for name in ("KrutiDev010", "ABCDEF+Kruti Dev 010", "DevLys010", "DVB-TTYogesh"):
        assert pdf_text.OLD_FONTS.search(name)
    for name in ("Arial", "NirmalaUI", "Mangal", "Times New Roman"):
        assert not pdf_text.OLD_FONTS.search(name)


# ---- Drafts ----

@pytest.fixture
def drafts(tmp_path):
    return DraftStore(KnowledgeStore(tmp_path / "data", Limits(min_free_bytes=0)))


@pytest.fixture
def notes(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("# Leave\n\nTwelve dayz of leave.\n\n# Secret\n\nRemove this.\n", "utf-8")
    return path


def test_admin_corrects_text_before_it_is_used(drafts, notes):
    engine = SearchEngine(drafts.store)
    draft = drafts.create("company", "Notes", [notes])
    assert engine.search("company", "leave") == []
    [review] = drafts.review_files(draft)
    review.write_text(review.read_text("utf-8").replace("dayz", "days")
                      .replace("Remove this.", ""), "utf-8")
    drafts.approve(draft)
    [result] = engine.search("company", "leave")
    assert result.passage["text"] == "Twelve days of leave."
    assert engine.search("company", "remove") == []
    assert drafts.list_drafts() == []


def test_empty_or_broken_review_is_not_approved(drafts, notes):
    draft = drafts.create("company", "Notes", [notes])
    [review] = drafts.review_files(draft)
    original = review.read_text("utf-8")
    for text in ("", "Loose text", original.replace("[[passage 2", "[[passage 9")):
        review.write_text(text, "utf-8")
        with pytest.raises(ReadError):
            drafts.approve(draft)
    assert drafts.store.list_bundles() == []
    assert len(drafts.list_drafts()) == 1


def test_failed_read_leaves_nothing_behind(drafts, notes, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"bad")
    with pytest.raises(ReadError):
        drafts.create("company", "Notes", [notes, bad])
    assert list(drafts.folder.iterdir()) == []
    with pytest.raises(BundleError):
        drafts.discard("../../Knowledge")
