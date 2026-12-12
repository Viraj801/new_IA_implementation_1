"""Signed history. open_store is how the program opens the real knowledge store."""
from pathlib import Path

from ..bundles import KnowledgeStore
from .history import Ledger


def open_store(root: Path) -> KnowledgeStore:
    return KnowledgeStore(root, ledger=Ledger(root))


__all__ = ["Ledger", "open_store"]
