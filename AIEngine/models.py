"""Command line for model versions. Run: python -m AIEngine.models --help"""
import argparse
import sys

from .config import data_root
from .inference.generate import continue_text
from .neural_network.checkpoint import ModelError, ModelStore


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.models")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show model versions")
    commands.add_parser("activate", help="use a version").add_argument("version")
    commands.add_parser("rollback", help="go back to the previous version")
    write = commands.add_parser("write", help="let a language version continue a text")
    write.add_argument("version")
    write.add_argument("text")
    args = parser.parse_args()
    store = ModelStore(data_root())
    try:
        if args.command == "list":
            active = store.active()["version"] if store.active_path.exists() else None
            for version in store.versions():
                print(f"{version}{'  (active)' if version == active else ''}")
        elif args.command == "activate":
            if store.load(args.version).info.get("purpose") != "answers":
                raise ModelError("This version only learned language and cannot answer.")
            store.activate(args.version)
            print(f"Active: {args.version}")
        elif args.command == "rollback":
            print(f"Active: {store.rollback()}")
        else:
            print(continue_text(store.load(args.version), args.text))
        return 0
    except ModelError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
