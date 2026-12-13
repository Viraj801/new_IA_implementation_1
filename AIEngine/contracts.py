"""The agreed requests and answers of each area, kept in contracts/ as OpenAPI files.

Run after changing a request or an answer on purpose, then have the other side review it:
    python -m AIEngine.contracts
"""
import json
from pathlib import Path

from fastapi import FastAPI

from .api import answer, backup, knowledge, network, voice

FOLDER = Path(__file__).parent.parent / "contracts"


def documents() -> dict[str, str]:
    """What the program offers now: {file name: text}."""
    routers = {"knowledge": knowledge.routes(None, None, None), "voice": voice.routes(None, None),
               "answer": answer.routes(None, None, None, None, None, None), "backup": backup.routes(None),
               "network": network.routes(None)}
    found = {}
    for name, router in routers.items():
        app = FastAPI(title=f"VThink.SI {name.title()}", version="1")
        app.include_router(router)
        found[f"{name}.json"] = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    return found


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    for file, text in documents().items():
        (FOLDER / file).write_text(text, "utf-8", newline="\n")
        print(f"Saved contracts/{file}")
