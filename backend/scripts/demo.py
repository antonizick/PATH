"""The demo course from the command line (Phase 11). Runs from backend/:

    .venv/bin/python scripts/demo.py install [--email E] [--no-embed] [--json]
    .venv/bin/python scripts/demo.py remove  [--email E] [--json]
    .venv/bin/python scripts/demo.py status  [--email E] [--json]

`./manage.sh demo …` and the installer's `demo` step call this. The course goes to
the given account, or to the first admin. `install` is safe to run again: it
finishes whatever an earlier run could not (embedding the sources once an AI
embedding model is set up). Exit status 0 = done, 1 = failed (the last line says why).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session  # noqa: E402

from app.database import engine  # noqa: E402
from app.demo import DemoError, install, remove, status  # noqa: E402
from app.migrate import migrate  # noqa: E402


def _say(result: dict, as_json: bool, cmd: str) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if cmd == "install":
        print(
            f"Demo course {'added' if result['created'] else 'already there'} for {result['owner']}: "
            f"\"{result['title']}\", {result['lessons']} lessons, "
            f"{len(result['decks'])} narrated deck(s), a short test, "
            f"{result['cards_added']} new review card(s)."
        )
        if result["sources_not_embedded"]:
            print(
                f"  {result['sources_not_embedded']} of {result['sources']} sources are not embedded yet "
                f"({result['embedding_deferred']}). Lessons, the deck and the test work now; the AI "
                "Professor cites them once an embedding model is set up and you run "
                "./manage.sh demo install again."
            )
        else:
            print(f"  All {result['sources']} sources are embedded for the AI Professor.")
    elif cmd == "remove":
        print(
            f"Demo course removed for {result['owner']}."
            if result["removed"]
            else f"No demo course to remove for {result['owner']}."
        )
    else:
        if not result["installed"]:
            print(f"No demo course for {result['owner']}.")
        else:
            print(
                f"Demo course installed for {result['owner']} (curriculum {result['curriculum_id']}): "
                f"{result['decks_ready']} deck(s) ready, {result['sources_embedded']} of "
                f"{result['sources']} sources embedded."
            )


def main() -> int:
    ap = argparse.ArgumentParser(description="PATH demo course")
    ap.add_argument("command", choices=["install", "remove", "status"])
    ap.add_argument("--email", help="account to give the course to (default: the first admin)")
    ap.add_argument("--no-embed", action="store_true", help="skip embedding the sources")
    ap.add_argument("--json", action="store_true", help="one JSON object on stdout")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    migrate()  # a no-op on a current database; never leaves the demo on an old schema
    try:
        with Session(engine) as db:
            if args.command == "install":
                result = install(db, args.email, embed=not args.no_embed)
            elif args.command == "remove":
                result = remove(db, args.email)
            else:
                result = status(db, args.email)
    except DemoError as exc:
        print(f"Demo course: {exc}", file=sys.stderr)
        return 1
    _say(result, args.json, args.command)
    return 0


if __name__ == "__main__":
    sys.exit(main())
