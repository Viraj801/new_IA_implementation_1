"""Check the signed history. Run: python -m AIEngine.ledger status

status   check every signature, link and bundle
accept   only after a warning: start a new history. All knowledge is switched off until an
         administrator has checked it and turned it on again
"""
import argparse
import sys

from ..bundles import BundleError
from ..config import data_root
from . import open_store


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.ledger", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("status", "accept"))
    command = parser.parse_args().command
    try:
        store = open_store(data_root())
        if command == "accept":
            store.accept_history()
            print("A new history was started. Check each bundle, then turn it on again.")
        problem = store.ledger.problem()
        print(f"This PC's key: {store.ledger.me[:16]}")
        print(f"History: {problem or 'correct'}, {len(store.ledger.entries(10 ** 9))} entries")
        bundles = store.list_bundles()
        for bundle in bundles:
            print(f"{bundle['bundleId']}  {bundle['problem'] or 'correct'}")
        return int(bool(problem or any(bundle["problem"] for bundle in bundles)))
    except BundleError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
