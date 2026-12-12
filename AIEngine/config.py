"""Where data lives and how large it may be."""
import os
from dataclasses import dataclass
from pathlib import Path

MB = 1024 * 1024
NO_ANSWER = "I don't have this information in my approved knowledge base."
DATA_FOLDERS = ("Knowledge", "Working", "SearchIndex", "Models", "Conversations",
                "Audio", "Backups", "Audit", "Ledger")


def data_root() -> Path:
    """Data folder. Set QKEYAI_DATA_ROOT to use a different one."""
    configured = os.environ.get("QKEYAI_DATA_ROOT")
    if configured:
        return Path(configured)
    return Path(r"C:\QKeyAIData") if os.name == "nt" else Path.home() / "QKeyAIData"


@dataclass(frozen=True)
class Limits:
    bundle_bytes: int = 500 * MB
    unpacked_bytes: int = 1000 * MB
    json_bytes: int = 50 * MB
    files: int = 5000
    min_free_bytes: int = 1024 * MB
