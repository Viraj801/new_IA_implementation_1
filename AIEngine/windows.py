"""What only Windows can do: protect small secrets, and replace files that are being read."""
import ctypes
import os
import sys
import time
from pathlib import Path


class ProtectionError(Exception):
    """Windows could not lock or unlock a secret."""


def key_folder() -> Path:
    """Secrets live here, in the user's Windows profile and never in the data folder."""
    configured = os.environ.get("QKEYAI_KEY_FOLDER")
    if configured:
        return Path(configured)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local") / "QKeyAI"


def replace(source: Path, target: Path) -> None:
    """Replace a file. Windows refuses while somebody reads it, so wait a moment for them."""
    for _ in range(100):
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(0.02)
    os.replace(source, target)


def read(path: Path) -> bytes:
    """Read a file that another program may be replacing at this moment."""
    for _ in range(100):
        try:
            return path.read_bytes()
        except PermissionError:
            time.sleep(0.02)
    return path.read_bytes()


def protect(data: bytes) -> bytes:
    return _call(data, "CryptProtectData")


def unprotect(data: bytes) -> bytes:
    return _call(data, "CryptUnprotectData")


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _call(data: bytes, function: str) -> bytes:
    if sys.platform != "win32":
        raise ProtectionError("Keys can be kept only on Windows.")
    kernel = ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source, result = _Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p)), _Blob()
    if not getattr(ctypes.WinDLL("crypt32"), function)(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ProtectionError("Windows could not open the key.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(result.data)
