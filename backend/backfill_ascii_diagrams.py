"""One-time backfill: normalize + realign ASCII/Unicode diagrams in already-
generated lessons.

Deterministic only — no LLM calls, no cost. Re-runs
app.ascii_diagram.normalize_diagram_unicode + repair_ascii_diagrams over every
lesson body already in Postgres and writes back the ones that change. Bumps
`version` (not `edited` — that flag means "user hand-edited via the UI" and
this isn't that) so any existing rendered deck for the lesson shows its stale
badge and gets re-rendered with the fixed diagram.

Idempotent — re-running after both fixes are already applied finds nothing to
change. Writes a pre-change snapshot of every row it's about to touch to
backfill_ascii_diagrams.snapshot.<timestamp>.json before committing, so each
run's change is reversible without a DB restore.

Run: cd backend && .venv/bin/python backfill_ascii_diagrams.py
"""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.ascii_diagram import normalize_diagram_unicode, repair_ascii_diagrams
from app.database import engine
from app.models import Lesson, utcnow


def _fix(body: str) -> str:
    return repair_ascii_diagrams(normalize_diagram_unicode(body))


def main() -> None:
    with Session(engine) as db:
        lessons = db.exec(select(Lesson)).all()

        changes = []
        for lesson in lessons:
            if not lesson.body:
                continue
            if _fix(lesson.body) != lesson.body:
                changes.append(lesson)

        if not changes:
            print("Nothing to fix.")
            return

        snapshot_path = (
            Path(__file__).parent
            / f"backfill_ascii_diagrams.snapshot.{utcnow().strftime('%Y%m%dT%H%M%SZ')}.json"
        )
        snapshot = [{"id": l.id, "title": l.title, "body": l.body} for l in changes]
        snapshot_path.write_text(json.dumps(snapshot, indent=2))
        print(f"Pre-change snapshot of {len(changes)} row(s) -> {snapshot_path}")

        for lesson in changes:
            lesson.body = _fix(lesson.body)
            lesson.version += 1
            lesson.updated_at = utcnow()
            db.add(lesson)
            print(f"  fixed lesson {lesson.id}: {lesson.title!r} (v{lesson.version})")

        db.commit()
        print(f"Committed {len(changes)} lesson(s).")


if __name__ == "__main__":
    main()
