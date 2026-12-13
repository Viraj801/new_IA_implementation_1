"""The .vkb file: build one, and check one completely before trusting it.

Bundle contents are never unpacked to disk, so a hostile file name cannot
write outside the data folder.
"""
import hashlib
import json
import os
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..config import Limits

FORMAT_VERSION = 1
MANIFEST, METADATA, CHECKSUMS = "manifest.json", "metadata.json", "checksums.sha256"
STATUSES = ("pending", "processed", "failed")
CHUNK = 1024 * 1024
LONGEST_TITLE = 1000

BUNDLE_ID = re.compile(r"bundle_[a-z0-9_-]{1,56}")
# Each space has a folder, and Windows keeps a few names for itself.
SPACE_ID = re.compile(r"(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])$)[a-z0-9][a-z0-9_-]{0,40}")
DOCUMENT_ID = re.compile(r"document_[0-9]{3,6}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MEMBER = re.compile(r"(original|extracted|assets)/[A-Za-z0-9_-]+(\.[A-Za-z0-9]{1,10})?")

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv", ".txt": "text/plain", ".md": "text/markdown",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}


class BundleError(Exception):
    """A bundle problem, worded so it can be shown to the admin."""


@dataclass
class DocumentInput:
    path: Path
    # Text read from the file: {"passages": [{"text", "page", ...}]}. None = not read yet.
    extracted: dict | None = None


@dataclass(frozen=True)
class BundleInfo:
    manifest: dict
    metadata: dict

    @property
    def bundle_id(self) -> str:
        return self.manifest["bundleId"]

    @property
    def version(self) -> int:
        return self.manifest["bundleVersion"]

    @property
    def space_id(self) -> str:
        return self.manifest["spaceId"]

    @property
    def documents(self) -> list[dict]:
        return self.manifest["documents"]


def require_id(pattern: re.Pattern, value, label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise BundleError(f"Invalid {label}: {value!r}")
    return value


def create_bundle(target: Path, bundle_id: str, space_id: str, title: str,
                  documents: list[DocumentInput], version: int = 1) -> None:
    """Write a new bundle. Call read_bundle on the result before using it."""
    require_id(BUNDLE_ID, bundle_id, "bundle ID")
    require_id(SPACE_ID, space_id, "knowledge space")
    if not documents:
        raise BundleError("A bundle needs at least one file.")

    checksums: dict[str, str] = {}
    entries = []
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as archive:
        def write_json(name: str, value) -> None:
            data = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
            archive.writestr(name, data)
            checksums[name] = hashlib.sha256(data).hexdigest()

        for number, document in enumerate(documents, 1):
            path = Path(document.path)
            extension = path.suffix.lower()
            if extension not in MEDIA_TYPES:
                raise BundleError(f"File type not supported: {path.name}")
            document_id = f"document_{number:03d}"
            stored_as = f"original/{document_id}{extension}"
            digest = hashlib.sha256()
            try:
                # Hash the same bytes that are stored, in a single read.
                with open(path, "rb") as source, \
                        archive.open(stored_as, "w", force_zip64=True) as output:
                    while chunk := source.read(CHUNK):
                        digest.update(chunk)
                        output.write(chunk)
            except OSError as error:
                raise BundleError(f"Cannot read {path.name}: {error.strerror}") from error
            checksums[stored_as] = digest.hexdigest()
            entry = {
                "documentId": document_id, "fileName": path.name,
                "mediaType": MEDIA_TYPES[extension], "storedAs": stored_as,
                "sha256": digest.hexdigest(), "processingStatus": "pending",
            }
            if document.extracted is not None:
                entry["processingStatus"] = "processed"
                if "pageCount" in document.extracted:
                    entry["pageCount"] = document.extracted["pageCount"]
                entry["extractedAs"] = f"extracted/{document_id}.json"
                write_json(entry["extractedAs"],
                           {**document.extracted, "documentId": document_id})
            entries.append(entry)

        write_json(METADATA, {"title": title})
        write_json(MANIFEST, {
            "format": "vkb", "formatVersion": FORMAT_VERSION,
            "bundleId": bundle_id, "bundleVersion": version, "spaceId": space_id,
            "createdUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "documents": entries,
        })
        archive.writestr(CHECKSUMS, "".join(
            f"{digest}  {name}\n" for name, digest in sorted(checksums.items())))


def read_bundle(path: Path, limits: Limits = Limits()) -> BundleInfo:
    """Check every part of a bundle and return its details, or raise BundleError."""
    try:
        if os.path.getsize(path) > limits.bundle_bytes:
            raise BundleError("The bundle is larger than the allowed size.")
        with zipfile.ZipFile(path) as archive:
            return _check_archive(archive, limits)
    except BundleError:
        raise
    except FileNotFoundError as error:
        raise BundleError(f"Bundle file not found: {path}") from error
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError,
            NotImplementedError, ValueError, RecursionError) as error:
        raise BundleError(f"The bundle is damaged or is not a .vkb file: {error}") from error


def read_extracted(path: Path, document_id: str, limits: Limits = Limits()) -> dict:
    """Return the text read from one document in an already checked bundle."""
    require_id(DOCUMENT_ID, document_id, "document ID")
    with zipfile.ZipFile(path) as archive:
        return _read_json(archive, f"extracted/{document_id}.json", limits)


def _check_archive(archive: zipfile.ZipFile, limits: Limits) -> BundleInfo:
    members = archive.infolist()
    if len(members) > limits.files:
        raise BundleError("The bundle contains too many files.")
    if len({member.filename.lower() for member in members}) != len(members):
        raise BundleError("The bundle contains the same file name twice.")
    for member in members:
        # orig_filename also catches names that zipfile silently shortened.
        if member.orig_filename not in (MANIFEST, METADATA, CHECKSUMS) \
                and not MEMBER.fullmatch(member.orig_filename):
            raise BundleError(f"The bundle contains an unsafe file name: {member.orig_filename!r}")
    if sum(member.file_size for member in members) > limits.unpacked_bytes:
        raise BundleError("The bundle is too large when unpacked.")

    names = {member.filename for member in members}
    for required in (MANIFEST, METADATA, CHECKSUMS):
        if required not in names:
            raise BundleError(f"The bundle is missing {required}.")

    expected = _read_checksums(archive, limits)
    if set(expected) != names - {CHECKSUMS}:
        raise BundleError("The checksum list does not match the files in the bundle.")
    for name, digest in expected.items():
        if _hash_member(archive, name) != digest:
            raise BundleError(f"Checksum failed, the file is damaged or changed: {name}")

    manifest = _read_json(archive, MANIFEST, limits)
    metadata = _read_json(archive, METADATA, limits)
    _check_manifest(manifest, expected, names)
    if not _is_text(metadata.get("title")) or len(metadata["title"]) > LONGEST_TITLE:
        raise BundleError(f"The bundle needs a title of at most {LONGEST_TITLE} characters.")
    for document in manifest["documents"]:
        if "extractedAs" in document:
            extracted = _read_json(archive, document["extractedAs"], limits)
            passages = extracted.get("passages")
            if extracted.get("documentId") != document["documentId"] \
                    or not isinstance(passages, list) \
                    or not all(_is_passage(passage) for passage in passages):
                raise BundleError(f"Extracted text is invalid: {document['extractedAs']}")
    return BundleInfo(manifest, metadata)


def _is_passage(value) -> bool:
    """Wrong details would make every search that finds this passage fail."""
    return isinstance(value, dict) and _is_text(value.get("text")) \
        and all(_is_text(value[name]) for name in ("heading", "sheet") if name in value) \
        and all(type(value[name]) is int for name in ("page", "slide", "row") if name in value)


def _is_text(value) -> bool:
    """JSON can hold half characters, which can be neither saved nor signed."""
    try:
        return isinstance(value, str) and value.encode() is not None
    except UnicodeEncodeError:
        return False


def _check_manifest(manifest: dict, checksums: dict, names: set) -> None:
    if manifest.get("format") not in ("vkb", "qkb"):  # the second one before doc-v1.10
        raise BundleError("This is not a VThink.SI bundle.")
    if type(manifest.get("formatVersion")) is not int \
            or manifest["formatVersion"] != FORMAT_VERSION:
        raise BundleError(f"Bundle format version {manifest.get('formatVersion')!r} "
                          f"is not supported. Expected {FORMAT_VERSION}.")
    require_id(BUNDLE_ID, manifest.get("bundleId"), "bundle ID")
    require_id(SPACE_ID, manifest.get("spaceId"), "knowledge space")
    version = manifest.get("bundleVersion")
    if type(version) is not int or not 1 <= version <= 999_999:
        raise BundleError("Invalid bundle version.")
    if not isinstance(manifest.get("createdUtc"), str):
        raise BundleError("The bundle creation time is missing.")
    documents = manifest.get("documents")
    if not isinstance(documents, list) or not documents:
        raise BundleError("The bundle has no documents.")

    used, seen = set(), set()
    for document in documents:
        if not isinstance(document, dict):
            raise BundleError("The document list is invalid.")
        document_id = require_id(DOCUMENT_ID, document.get("documentId"), "document ID")
        if document_id in seen:
            raise BundleError(f"Document ID is used twice: {document_id}")
        seen.add(document_id)
        file_name = document.get("fileName")
        if not _is_text(file_name) or not file_name \
                or re.search(r'[\x00-\x1f/\\:]', file_name):
            raise BundleError(f"Invalid document file name: {file_name!r}")
        extension = os.path.splitext(file_name)[1].lower()
        if document.get("mediaType") != MEDIA_TYPES.get(extension, object()):
            raise BundleError(f"File type does not match its name: {file_name}")
        stored_as = f"original/{document_id}{extension}"
        if document.get("storedAs") != stored_as or stored_as not in names:
            raise BundleError(f"Original file is missing: {file_name}")
        if document.get("sha256") != checksums[stored_as]:
            raise BundleError(f"Document hash does not match: {file_name}")
        used.add(stored_as)
        status = document.get("processingStatus")
        if status not in STATUSES or (status == "processed") != ("extractedAs" in document):
            raise BundleError(f"Invalid processing status: {file_name}")
        if status == "processed":
            extracted_as = f"extracted/{document_id}.json"
            if document["extractedAs"] != extracted_as or extracted_as not in names:
                raise BundleError(f"Extracted text is missing: {file_name}")
            used.add(extracted_as)
    unlisted = {n for n in names if n.startswith(("original/", "extracted/"))} - used
    if unlisted:
        raise BundleError(f"The bundle contains an unlisted file: {sorted(unlisted)[0]}")


def _read_checksums(archive: zipfile.ZipFile, limits: Limits) -> dict[str, str]:
    result = {}
    for line in _read_limited(archive, CHECKSUMS, limits).decode("utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        if not separator or not SHA256.fullmatch(digest) or name in result:
            raise BundleError("The checksum list is invalid.")
        result[name] = digest
    return result


def _hash_member(archive: zipfile.ZipFile, name: str) -> str:
    digest = hashlib.sha256()
    with archive.open(name) as source:
        while chunk := source.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _read_limited(archive: zipfile.ZipFile, name: str, limits: Limits) -> bytes:
    if archive.getinfo(name).file_size > limits.json_bytes:
        raise BundleError(f"File is too large: {name}")
    return archive.read(name)


def _read_json(archive: zipfile.ZipFile, name: str, limits: Limits) -> dict:
    value = json.loads(_read_limited(archive, name, limits).decode("utf-8"))
    if not isinstance(value, dict):
        raise BundleError(f"Invalid content in {name}.")
    return value
