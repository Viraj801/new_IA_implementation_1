"""Command line to teach and search. Run: python -m AIEngine.knowledge --help"""
import argparse
import sys
from pathlib import Path

from .bundles import BundleError, KnowledgeStore
from .config import data_root
from .errors import ModelError
from .ingestion import DraftStore, ReadError
from .ingestion.drafts import describe
from .ledger import open_store
from .retrieval import SearchEngine


def choose_draft(drafts: DraftStore, name: str | None) -> str:
    """Use the named draft, or the only one waiting."""
    waiting = [draft["draftId"] for draft in drafts.list_drafts()]
    if name in waiting:
        return name
    if not waiting:
        raise ReadError("No drafts are waiting. Read a file first.")
    if name is None and len(waiting) == 1:
        return waiting[0]
    problem = f"There is no draft called {name!r}." if name else "More than one draft is waiting."
    raise ReadError(f"{problem} Drafts waiting: {', '.join(waiting)}")


def nothing_taught(store: KnowledgeStore, drafts: DraftStore, space: str) -> str | None:
    """Explain an empty knowledge space instead of only saying nothing was found."""
    if store.active_paths(space):
        return None
    message = f"Nothing is approved in the space '{space}' yet."
    waiting = [draft["draftId"] for draft in drafts.list_drafts() if draft["spaceId"] == space]
    if waiting:
        message += (f"\nA draft is waiting. To approve it, run:\n"
                    f".\\.venv\\Scripts\\python.exe -m AIEngine.knowledge approve {waiting[-1]}")
    return message


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("read", help="read files and make a draft to check")
    read.add_argument("files", nargs="+", type=Path)
    read.add_argument("--space", required=True, help="knowledge space, for example personal")
    read.add_argument("--title", required=True)
    read.add_argument("--bundle", help="existing bundle ID, to replace it with a new version")
    commands.add_parser("drafts", help="show drafts waiting to be checked")
    for name, text in (("approve", "use the checked text"), ("discard", "delete a draft")):
        commands.add_parser(name, help=text).add_argument(
            "draft", nargs="?", help="draft name; not needed when only one is waiting")
    search = commands.add_parser("search", help="find passages")
    search.add_argument("question")
    search.add_argument("--space", required=True)
    ask = commands.add_parser("ask", help="get an answer from our model")
    ask.add_argument("question")
    ask.add_argument("--space", required=True)
    synonym = commands.add_parser("synonym", help="add words that mean the same")
    synonym.add_argument("phrases", nargs="+")
    synonym.add_argument("--space", required=True)
    commands.add_parser("rebuild", help="rebuild the search index").add_argument(
        "--space", required=True)
    args = parser.parse_args()

    try:
        store = open_store(data_root())
        drafts, engine = DraftStore(store), SearchEngine(store)
        if args.command in ("search", "ask"):
            problem = nothing_taught(store, drafts, args.space)
            if problem:
                print(problem)
                return 0
        if args.command == "read":
            draft_id = drafts.create(args.space, args.title, args.files, args.bundle)
            print(f"Draft: {draft_id}")
            for document, path in zip(drafts.get(draft_id)["documents"],
                                      drafts.review_files(draft_id)):
                print(f"\n{document['fileName']}: {len(document['passages'])} passage(s)")
                for warning in document["warnings"]:
                    print(f"  Warning: {warning}")
                print(f"  Check and correct: {path}")
            print("\nNothing can be searched until you approve it. Next, run:"
                  f"\n.\\.venv\\Scripts\\python.exe -m AIEngine.knowledge approve {draft_id}")
        elif args.command == "drafts":
            for draft in drafts.list_drafts():
                names = ", ".join(document["fileName"] for document in draft["documents"])
                print(f"{draft['draftId']}  {draft['spaceId']}  {draft['title']}  ({names})")
        elif args.command == "approve":
            info = drafts.approve(choose_draft(drafts, args.draft))
            print(f"Approved: {info.bundle_id} version {info.version} is active")
        elif args.command == "discard":
            drafts.discard(choose_draft(drafts, args.draft))
            print("Done")
        elif args.command == "synonym":
            engine.set_synonyms(args.space, engine.synonyms(args.space) + [args.phrases])
            print("Done")
        elif args.command == "ask":
            # Loaded here because PyTorch is slow to start and other commands do not need it.
            from .inference.answer import Answerer
            from .neural_network.checkpoint import ModelStore
            answer = Answerer(engine, ModelStore(store.root).load()).ask(args.space,
                                                                         args.question)
            print(answer.text)
            for item in answer.sources:
                place = describe(item)
                print(f"Source: {item['fileName']}{', ' + place if place else ''}")
            if answer.reason:
                print(f"(Reason: {answer.reason})")
        elif args.command == "rebuild":
            print(f"Indexed {engine.rebuild(args.space)} passage(s)")
        else:
            results = engine.search(args.space, args.question)
            if not results:
                print(f"No matching passages in the space '{args.space}'.")
                others = sorted({bundle["spaceId"] for bundle in store.list_bundles()
                                 if bundle["active"]} - {args.space})
                if others:
                    print(f"Each space is searched alone. Other spaces: {', '.join(others)}")
            for number, result in enumerate(results, 1):
                place = describe(result.passage)
                print(f"{number}. {result.passage['fileName']}{', ' + place if place else ''}"
                      f"  (score {result.score:.2f}, covers {result.coverage:.0%})")
                print("   " + result.passage["text"].replace("\n", "\n   "))
        return 0
    except (BundleError, ReadError, ModelError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
