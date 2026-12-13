"""Where data lives and how large it may be."""
import os
from dataclasses import dataclass
from pathlib import Path

MB = 1024 * 1024
NO_ANSWER = "I don't have this information in my approved knowledge base."
DATA_FOLDERS = ("Knowledge", "Working", "SearchIndex", "Models", "Conversations",
                "Audio", "Backups", "Audit", "Ledger")


NEW_ROOT = Path(r"C:\VThinkData") if os.name == "nt" else Path.home() / "VThinkData"
OLD_ROOT = Path(r"C:\QKeyAIData")  # the name before doc-v1.10


def data_root() -> Path:
    """Data folder. Set VTHINK_DATA_ROOT to use a different one."""
    configured = os.environ.get("VTHINK_DATA_ROOT")
    if configured:
        return Path(configured)
    if not NEW_ROOT.exists() and OLD_ROOT.exists():
        # Starting with an empty folder would look as if all knowledge were lost.
        raise SystemExit(f"Your data is still in {OLD_ROOT}. Run scripts\\rename-data.ps1 first.")
    return NEW_ROOT


@dataclass(frozen=True)
class Limits:
    bundle_bytes: int = 500 * MB
    unpacked_bytes: int = 1000 * MB
    json_bytes: int = 50 * MB
    files: int = 5000
    min_free_bytes: int = 1024 * MB
