"""Encrypt backup files, and look after the key.

The key is kept twice, and never beside the backups:
  - on this PC, protected by Windows so only this Windows user can read it
  - as a recovery key that the administrator writes down, for a new PC

File: header (magic, key mark, salt), then 1 MB pieces sealed with AES-256-GCM. Each piece is
numbered and the last one is marked, so a cut, reordered or changed file is always noticed.
"""
import base64
import ctypes
import hashlib
import os
import struct
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..errors import BackupError

MAGIC = b"VTHINK-BACKUP-01"
PIECE = 1024 * 1024
TAG = 16
HEADER = len(MAGIC) + 8 + 32


def key_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local"
    return Path(base) / "QKeyAI" / "backup_key.dat"


def load_key() -> bytes | None:
    try:
        return _windows(key_path().read_bytes(), protect=False)
    except FileNotFoundError:
        return None


def save_key(key: bytes) -> None:
    path = key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _windows(key, protect=True)
    try:
        with open(path, "xb") as output:  # an existing key is never replaced
            output.write(data)
    except FileExistsError as error:
        raise BackupError("This PC already has a backup key.") from error


def recovery_text(key: bytes) -> str:
    """The key as letters and digits, with a checksum that catches typing mistakes."""
    text = base64.b32encode(key + hashlib.sha256(key).digest()[:3]).decode()
    return "-".join(text[place:place + 7] for place in range(0, len(text), 7))


def key_from_text(text: str) -> bytes:
    letters = "".join(c for c in text.upper() if c.isalnum())
    letters = letters.translate(str.maketrans("018", "OIB"))
    try:
        data = base64.b32decode(letters)
    except ValueError:
        data = b""
    if len(data) != 35 or hashlib.sha256(data[:32]).digest()[:3] != data[32:]:
        raise BackupError("The recovery key is not right. Check each letter and try again.")
    return data[:32]


class Sealer:
    """A file that encrypts everything written to it. Call finish() at the end."""

    def __init__(self, output: BinaryIO, key: bytes):
        salt = os.urandom(32)
        self._header = MAGIC + _derive(key, b"", b"mark", 8) + salt
        self._cipher = AESGCM(_derive(key, salt, b"file", 32))
        self._output, self._waiting, self._number = output, bytearray(), 0
        output.write(self._header)

    def write(self, data) -> int:
        self._waiting += data
        while len(self._waiting) > PIECE:
            self._seal(bytes(self._waiting[:PIECE]), last=False)
            del self._waiting[:PIECE]
        return len(data)

    def flush(self) -> None:
        pass

    def finish(self) -> None:
        self._seal(bytes(self._waiting), last=True)

    def _seal(self, piece: bytes, last: bool) -> None:
        self._output.write(self._cipher.encrypt(_nonce(self._number, last), piece, self._header))
        self._number += 1


def unseal(source: BinaryIO, key: bytes) -> Iterator[bytes]:
    header = source.read(HEADER)
    if len(header) != HEADER or not header.startswith(MAGIC):
        raise BackupError("This is not a VThink.SI backup.")
    if header[len(MAGIC):len(MAGIC) + 8] != _derive(key, b"", b"mark", 8):
        raise BackupError("This backup was made with a different key.")
    cipher = AESGCM(_derive(key, header[-32:], b"file", 32))
    number, piece = 0, source.read(PIECE + TAG)
    while True:
        following = source.read(PIECE + TAG)
        try:
            yield cipher.decrypt(_nonce(number, not following), piece, header)
        except (InvalidTag, ValueError) as error:
            raise BackupError("The backup is damaged or incomplete.") from error
        if not following:
            return
        number, piece = number + 1, following


def _nonce(number: int, last: bool) -> bytes:
    return struct.pack(">3xQ?", number, last)


def _derive(key: bytes, salt: bytes, use: bytes, length: int) -> bytes:
    return HKDF(SHA256(), length, salt or None, b"vthink backup " + use).derive(key)


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _windows(data: bytes, protect: bool) -> bytes:
    """Let Windows lock or unlock data for the signed-in Windows user."""
    if sys.platform != "win32":
        raise BackupError("The backup key can be kept only on Windows.")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source, result = _Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p)), _Blob()
    call = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise BackupError("Windows could not open the backup key. Sign in with the Windows "
                          "account that made it, or use the recovery key.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)
