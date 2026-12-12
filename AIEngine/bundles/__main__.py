"""Command line for bundles. Run: python -m AIEngine.bundles --help"""
import argparse
import json
import sys
from pathlib import Path

from ..config import data_root
from ..ledger import open_store
from . import BundleError, DocumentInput, read_bundle


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.bundles")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="make a bundle from files")
    create.add_argument("files", nargs="+", type=Path)
    create.add_argument("--space", required=True, help="knowledge space, for example personal")
    create.add_argument("--title", required=True)
    create.add_argument("--bundle", help="existing bundle ID, to make a new version")
    commands.add_parser("list", help="show all bundles")
    for name, text in (("validate", "check a .qkb file"), ("import", "add a .qkb file")):
        commands.add_parser(name, help=text).add_argument("file", type=Path)
    for name, text in (
            ("inspect", "show bundle details"), ("activate", "allow answers from a bundle"),
            ("deactivate", "stop answers from a bundle"),
            ("rollback", "go back to the previous version"),
            ("confirm", "keep the current version and remove the previous one"),
            ("delete", "remove a bundle and all its versions"), ("export", "save a copy")):
        command = commands.add_parser(name, help=text)
        command.add_argument("bundle")
        if name == "export":
            command.add_argument("destination", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "validate":
            info = read_bundle(args.file)
            print(f"Valid: {info.bundle_id} version {info.version}, "
                  f"{len(info.documents)} file(s)")
            return 0
        store = open_store(data_root())
        if args.command == "create":
            info = store.create(args.space, args.title,
                                [DocumentInput(path) for path in args.files], args.bundle)
            print(f"Created {info.bundle_id} version {info.version}")
        elif args.command == "import":
            info = store.import_bundle(args.file)
            print(f"Imported {info.bundle_id} version {info.version}")
        elif args.command == "list":
            for entry in store.list_bundles():
                state = "active" if entry["active"] else "inactive"
                print(f"{entry['bundleId']}  v{entry['version']}  {state}  "
                      f"{entry['spaceId']}  {entry['title']}")
        elif args.command == "inspect":
            print(json.dumps(store.inspect(args.bundle).manifest, ensure_ascii=False, indent=2))
        elif args.command == "export":
            print(f"Saved {store.export(args.bundle, args.destination)}")
        elif args.command in ("activate", "deactivate"):
            store.set_active(args.bundle, args.command == "activate")
            print("Done")
        else:
            getattr(store, args.command)(args.bundle)
            print("Done")
        return 0
    except BundleError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
