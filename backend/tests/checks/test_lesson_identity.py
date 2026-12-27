"""Runnable check: lesson uid helpers + row reconciliation on structure edits.

Exercises the live DB inside a rolled-back transaction — leaves no residue.
Run: cd backend && .venv/bin/python tests/checks/test_lesson_identity.py
"""

import copy

from sqlmodel import Session, select

from app.database import engine
from app.lesson_identity import ensure_lesson_uids, lesson_uid_positions, reconcile_lessons
from app.models import Curriculum, Lesson, User

# ── Pure helpers ─────────────────────────────────────────────────────────────
s = {
    "modules": [
        {"title": "M1", "lessons": [{"title": "1.1 A"}, {"title": "1.2 B"}]},
        {"title": "M2", "lessons": [{"title": "2.1 C"}]},
    ]
}
assert ensure_lesson_uids(s) is True
assert ensure_lesson_uids(s) is False  # idempotent once stamped
pos = lesson_uid_positions(s)
assert set(pos.values()) == {(0, 0), (0, 1), (1, 0)}, pos

# ── Reconcile against live DB (rolled back) ──────────────────────────────────
with Session(engine) as db:
    owner = User(email="__lesson_identity@test.local", hashed_password="x", display_name="t")
    db.add(owner)  # rolled back with everything else; works on an empty database
    db.flush()
    curr = Curriculum(owner_id=owner.id, title="__reconcile_test__", structure=s)
    db.add(curr)
    db.flush()
    uid_at = {p: u for u, p in lesson_uid_positions(s).items()}
    titles = {(0, 0): "1.1 A", (0, 1): "1.2 B", (1, 0): "2.1 C"}
    for p, title in titles.items():
        db.add(
            Lesson(
                curriculum_id=curr.id,
                module_idx=p[0],
                lesson_idx=p[1],
                lesson_uid=uid_at[p],
                title=title,
                body=f"body-{title[-1]}",
            )
        )
    db.flush()

    # 1) Remove lesson A → B shifts into its slot, A's row deleted, C untouched
    after_delete = copy.deepcopy(s)
    del after_delete["modules"][0]["lessons"][0]
    summary = reconcile_lessons(db, curr.id, s, after_delete)
    assert summary == {"moved": 1, "deleted": 1, "kept": 1}, summary
    rows = {
        (r.module_idx, r.lesson_idx): r
        for r in db.exec(select(Lesson).where(Lesson.curriculum_id == curr.id)).all()
    }
    assert set(rows) == {(0, 0), (1, 0)}, rows
    assert rows[(0, 0)].body == "body-B"  # compiled content followed the lesson

    # 2) Worst-case LLM regen: uids dropped AND titles renumbered ("1.2 B"→"1.1 B")
    regen = {
        "modules": [
            {"title": "M1", "lessons": [{"title": "1.1 B"}]},
            {"title": "M2", "lessons": [{"title": "2.1 C"}]},
        ]
    }
    ensure_lesson_uids(regen)
    summary = reconcile_lessons(db, curr.id, after_delete, regen)
    assert summary["deleted"] == 0, summary
    rows = {
        (r.module_idx, r.lesson_idx): r.body
        for r in db.exec(select(Lesson).where(Lesson.curriculum_id == curr.id)).all()
    }
    assert rows == {(0, 0): "body-B", (1, 0): "body-C"}, rows

    db.rollback()

print("lesson_identity: all checks passed")
