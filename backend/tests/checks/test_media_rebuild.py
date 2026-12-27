"""Rebuild scoping: does a selected-lessons request actually restrict the build,
and does an explicit selection override 'only missing'?

Patches build_slides so nothing is really generated — the question is *which
lessons the worker chooses*, not what it produces.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from unittest.mock import patch  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import deck_build  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    LessonStatus,
    Role,
    User,
)
from app.security import create_access_token, hash_password  # noqa: E402

built: list[str] = []


def fake_build(db, lesson, curriculum, **kw):
    built.append(lesson.title)
    asset = deck_build._get_or_create_asset(db, lesson, AssetKind.slides)
    asset.status = AssetStatus.ready
    asset.source_version = lesson.version
    db.add(asset)
    db.commit()
    return asset


with Session(engine) as db:
    u = db.exec(select(User).where(User.email == "__rb@test.local")).first()
    if not u:
        u = User(
            email="__rb@test.local",
            hashed_password=hash_password("x"),
            display_name="RB",
            role=Role.user,
        )
        u.ai_slideshow_builds_limit = 1000  # the fresh-DB system default is 2/week
        db.add(u)
        db.commit()
        db.refresh(u)
    curr = Curriculum(
        owner_id=u.id,
        title="__rb__",
        structure={"modules": [{"title": "M", "lessons": [{"title": "L"}] * 3}]},
    )
    db.add(curr)
    db.commit()
    db.refresh(curr)
    lessons = []
    for i in range(3):
        x = Lesson(
            curriculum_id=curr.id,
            module_idx=0,
            lesson_idx=i,
            title=f"L{i+1}",
            body="## S\n" + ("word " * 80),
            status=LessonStatus.ready,
            version=1,
        )
        db.add(x)
        db.commit()
        db.refresh(x)
        lessons.append(x)
    tok = create_access_token(u.email, u.role.value)
    hdr = {"Authorization": f"Bearer {tok}"}
    client = TestClient(app)
    other = intruder = None

    try:
        with patch.object(deck_build, "build_slides", fake_build):
            # 1. Rebuild ALL — every lesson, even ones already ready.
            built.clear()
            r = client.post(
                f"/api/learn/{curr.id}/media/build",
                headers=hdr,
                json={"kinds": ["slides"], "only_missing": False, "rebuild_stale": True},
            )
            assert r.status_code == 200, r.text
            assert sorted(built) == ["L1", "L2", "L3"], built
            first_pass = list(built)

            # 2. Rebuild SELECTED — only the named lessons, and they are already
            #    ready, so this also proves the selection beats "only missing".
            built.clear()
            r = client.post(
                f"/api/learn/{curr.id}/media/build",
                headers=hdr,
                json={
                    "kinds": ["slides"],
                    "only_missing": True,
                    "lesson_ids": [lessons[0].id, lessons[2].id],
                },
            )
            assert r.status_code == 200, r.text
            assert sorted(built) == ["L1", "L3"], built

            # 3. A lesson id from another curriculum is ignored, not obeyed.
            built.clear()
            other = Curriculum(owner_id=u.id, title="__rb_other__", structure={"modules": []})
            db.add(other)
            db.commit()
            db.refresh(other)
            stray = Lesson(
                curriculum_id=other.id,
                module_idx=0,
                lesson_idx=0,
                title="STRAY",
                body="## S\n" + ("word " * 80),
                status=LessonStatus.ready,
                version=1,
            )
            db.add(stray)
            db.commit()
            db.refresh(stray)
            r = client.post(
                f"/api/learn/{curr.id}/media/build",
                headers=hdr,
                json={"kinds": ["slides"], "lesson_ids": [stray.id, lessons[1].id]},
            )
            assert r.status_code == 200, r.text
            assert built == ["L2"], f"a foreign lesson id must not be built: {built}"

            # 4. Another user cannot aim a rebuild at this curriculum.
            intruder = db.exec(select(User).where(User.email == "__rb2@test.local")).first()
            if not intruder:
                intruder = User(
                    email="__rb2@test.local",
                    hashed_password=hash_password("x"),
                    display_name="RB2",
                    role=Role.user,
                )
                db.add(intruder)
                db.commit()
                db.refresh(intruder)
            itok = create_access_token(intruder.email, intruder.role.value)
            r = client.post(
                f"/api/learn/{curr.id}/media/build",
                headers={"Authorization": f"Bearer {itok}"},
                json={"kinds": ["slides"], "lesson_ids": [lessons[0].id]},
            )
            assert r.status_code == 404, r.status_code

        print(
            "rebuild scoping OK — all:",
            first_pass,
            "| selected honoured | foreign ids ignored | other user refused",
        )
    finally:
        for x in db.exec(select(LessonAsset).where(LessonAsset.curriculum_id == curr.id)).all():
            db.delete(x)
        db.commit()
        for x in db.exec(
            select(Lesson).where(Lesson.curriculum_id.in_([c.id for c in (curr, other) if c]))
        ).all():
            db.delete(x)
        db.commit()
        for c in (curr, other):
            if c:
                db.delete(c)
        db.commit()
        for usr in (u, intruder):
            if usr:
                db.delete(usr)
        db.commit()
