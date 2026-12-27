"""The demo course (Phase 11): seed, check and remove it from ``install/demo/``.

The demo is hand-written content, not a model's output: a curriculum, its
public-domain sources, compiled lessons, one narrated deck (Piper, offline), a
short test and a few review cards. Installing it costs no AI budget and needs no
AI provider; only the embedding of its sources (for the Professor's citations)
needs the embed lane, and is deferred, not failed, when that lane is not ready.

Every step is idempotent, so ``install`` can be run again to finish what an
earlier run could not (typically: embedding, once AI is set up). The demo is
recognised by ``structure["demo_id"]`` on a curriculum the owner holds.

Entry point: ``backend/scripts/demo.py`` (``./manage.sh demo install|remove|status``).
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import Session, col, select

from . import deck_build
from .models import (
    Assessment,
    AssessmentKind,
    AssetKind,
    AssetStatus,
    Curriculum,
    CurriculumStatus,
    Lesson,
    LessonAsset,
    LessonStatus,
    ReviewCard,
    Role,
    Source,
    SourceKind,
    SourceOrigin,
    SourceStatus,
    User,
    utcnow,
)

log = logging.getLogger("path.demo")

DEMO_DIR = Path(__file__).resolve().parents[2] / "install" / "demo"
LESSON_MODEL = "PATH demo course (hand-written)"
# The voice the demo credits (install/demo/NOTICE.md): CC BY 4.0, offline, no key.
DEMO_VOICE = "en_GB-cori-medium"
CREDIBILITY = {
    "score": 0.9,
    "rationale": "Primary source: the original published work, in the public domain.",
    "signals": ["primary source", "public domain"],
}


class DemoError(RuntimeError):
    """The demo cannot be installed or removed; the message says why and what to do."""


def load_course(demo_dir: Path = DEMO_DIR) -> dict[str, Any]:
    """course.json with each lesson's body and each source's text read in."""
    course = json.loads((demo_dir / "course.json").read_text(encoding="utf-8"))
    for src in course["sources"]:
        src["text"] = (demo_dir / src["file"]).read_text(encoding="utf-8")
    for module in course["modules"]:
        for lesson in module["lessons"]:
            lesson["body"] = (demo_dir / lesson["file"]).read_text(encoding="utf-8")
    return course


def _owner(db: Session, email: Optional[str]) -> User:
    if email:
        user = db.exec(select(User).where(User.email == email.strip().lower())).first()
        if not user:
            raise DemoError(f"no account with the email {email}")
        return user
    user = db.exec(
        select(User)
        .where(User.role == Role.admin, User.is_active == True)  # noqa: E712
        .order_by(col(User.id))
    ).first()
    if not user:
        raise DemoError(
            "there is no admin account yet; create one first "
            "(./manage.sh user create-admin <email>)"
        )
    return user


def find(db: Session, owner_id: int, demo_id: str) -> Optional[Curriculum]:
    for cur in db.exec(select(Curriculum).where(Curriculum.owner_id == owner_id)).all():
        if isinstance(cur.structure, dict) and cur.structure.get("demo_id") == demo_id:
            return cur
    return None


def _structure(course: dict[str, Any], sources: dict[str, Source]) -> dict[str, Any]:
    modules = []
    for module in course["modules"]:
        lessons = []
        for lesson in module["lessons"]:
            used = []
            for c in lesson["citations"]:
                src = sources[c["source"]]
                if all(u["source_id"] != src.id for u in used):
                    used.append(
                        {
                            "source_id": src.id,
                            "title": src.title,
                            "url": src.url,
                            "credibility": CREDIBILITY["score"],
                        }
                    )
            lessons.append(
                {
                    "uid": lesson["uid"],
                    "title": lesson["title"],
                    "objectives": lesson["objectives"],
                    "resources": lesson["resources"],
                    "sources": used,
                }
            )
        modules.append({"title": module["title"], "summary": module["summary"], "lessons": lessons})
    return {
        "title": course["title"],
        "subject": course["subject"],
        "modules": modules,
        "demo_id": course["demo_id"],
    }


def _sources(db: Session, owner: User, cur: Curriculum, course: dict) -> dict[str, Source]:
    by_key: dict[str, Source] = {}
    existing = {
        s.title: s for s in db.exec(select(Source).where(Source.curriculum_id == cur.id)).all()
    }
    for spec in course["sources"]:
        src = existing.get(spec["title"])
        if not src:
            src = Source(
                owner_id=owner.id,
                curriculum_id=cur.id,
                origin=SourceOrigin.upload,
                kind=SourceKind.txt,
                title=spec["title"],
                url=spec["url"],
                bytes=len(spec["text"].encode()),
                status=SourceStatus.chunked,
                credibility=CREDIBILITY,
                extracted_text=spec["text"],
            )
            db.add(src)
            db.commit()
            db.refresh(src)
        by_key[spec["key"]] = src
    return by_key


def _embed(db: Session, sources: list[Source]) -> tuple[int, str]:
    """Embed every demo source not embedded yet. Returns (embedded now, why deferred)."""
    from .chunking import chunk_text
    from .embeddings import EmbeddingError, batch_embed
    from .vectorstore import add_chunks, delete_by_source

    done = 0
    for src in sources:
        if src.status == SourceStatus.embedded:
            continue
        chunks = chunk_text(src.extracted_text or "")
        try:
            vectors = batch_embed(chunks)
        except EmbeddingError as exc:
            return done, str(exc).splitlines()[0][:200]
        except Exception as exc:  # noqa: BLE001 - an unset or unreachable lane, whatever it raises
            return (
                done,
                f"{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}",
            )
        delete_by_source(src.id)  # a half-finished earlier run leaves nothing behind
        add_chunks(
            source_id=src.id,
            curriculum_id=src.curriculum_id,
            chunks=chunks,
            vectors=vectors,
            url=src.url,
            credibility=CREDIBILITY["score"],
        )
        src.status = SourceStatus.embedded
        src.error = None
        src.updated_at = utcnow()
        db.add(src)
        db.commit()
        done += 1
    return done, ""


def _lessons(db: Session, cur: Curriculum, course: dict, sources: dict[str, Source]) -> list:
    rows = []
    for m_idx, module in enumerate(course["modules"]):
        for l_idx, spec in enumerate(module["lessons"]):
            lesson = db.exec(
                select(Lesson).where(
                    Lesson.curriculum_id == cur.id, Lesson.lesson_uid == spec["uid"]
                )
            ).first()
            if not lesson:
                lesson = Lesson(
                    curriculum_id=cur.id,
                    module_idx=m_idx,
                    lesson_idx=l_idx,
                    lesson_uid=spec["uid"],
                    title=spec["title"],
                    body=spec["body"],
                    citations=[
                        {
                            "source_id": sources[c["source"]].id,
                            "quote": c["quote"][:200],
                            "url": sources[c["source"]].url,
                        }
                        for c in spec["citations"]
                    ],
                    model=LESSON_MODEL,
                    status=LessonStatus.ready,
                )
                db.add(lesson)
                db.commit()
                db.refresh(lesson)
            rows.append((lesson, spec))
    return rows


def deck_ready(asset: Optional[LessonAsset]) -> bool:
    return bool(
        asset
        and asset.status == AssetStatus.ready
        and (deck_build.asset_dir(asset) / "index.html").is_file()
    )


def _deck(db: Session, cur: Curriculum, lesson: Lesson, spec: dict[str, Any]) -> LessonAsset:
    """Build the lesson's narrated deck from the fixed spec: Piper narration, no model call.

    The same pipeline as ``deck_build.build_slides`` after its model step, so the
    result is an ordinary deck: listed, played, exported and deleted like any other.
    """
    from .deck_template import render_deck
    from .deck_themes import resolve_theme
    from .tts import synthesize

    asset = db.exec(
        select(LessonAsset).where(
            LessonAsset.lesson_id == lesson.id, LessonAsset.kind == AssetKind.slides
        )
    ).first()
    if deck_ready(asset):
        return asset  # type: ignore[return-value]

    spec = json.loads(json.dumps(spec))
    spec["date"] = date.today().strftime("%-d %B %Y")
    spec["model"] = LESSON_MODEL
    spec["intro_audio"] = "audio/slide.01.mp3"
    for i, slide in enumerate(spec["slides"], start=2):
        slide["audio"] = f"audio/slide.{i:02d}.mp3"
    spec["theme_id"], spec["theme"] = resolve_theme(None, None)

    asset = deck_build._get_or_create_asset(db, lesson, AssetKind.slides)
    old_dir = deck_build.asset_dir(asset) if asset.path else None
    slug = secrets.token_hex(8)
    rel, new_dir = deck_build._new_dir(cur.id, lesson.id, slug)
    staging = new_dir.with_name(new_dir.name + ".building")
    try:
        shutil.rmtree(staging, ignore_errors=True)
        segments = [{"id": "slide.01", "text": deck_build._intro_narration(spec)}]
        for i, slide in enumerate(spec["slides"], start=2):
            segments.append({"id": f"slide.{i:02d}", "text": slide["narration"]})
        manifest = synthesize(
            segments, staging / "audio", engine="piper", voice=f"piper:{DEMO_VOICE}"
        )
        (staging / "index.html").write_text(render_deck(spec), encoding="utf-8")
        (staging / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
        new_dir.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(new_dir)
        if old_dir and old_dir.exists() and old_dir != new_dir:
            shutil.rmtree(old_dir, ignore_errors=True)
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        asset.status = AssetStatus.failed
        asset.error = str(exc)[:2000]
        asset.updated_at = utcnow()
        db.add(asset)
        db.commit()
        raise DemoError(f"the demo deck could not be built: {exc}") from exc

    asset.slug = slug
    asset.path = rel
    asset.spec = spec
    asset.coverage = {}
    asset.slide_count = len(spec["slides"]) + 1  # + the renderer's intro slide
    asset.duration_s = manifest["total_duration_s"]
    asset.bytes = deck_build._dir_bytes(new_dir)
    asset.voice = manifest["voice"]
    asset.model = LESSON_MODEL
    asset.provider = "piper"
    asset.source_version = lesson.version
    asset.status = AssetStatus.ready
    asset.error = None
    asset.updated_at = utcnow()
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


def _test(db: Session, owner: User, cur: Curriculum, course: dict) -> Assessment:
    spec = course["test"]
    test = db.exec(
        select(Assessment).where(
            Assessment.curriculum_id == cur.id, Assessment.title == spec["title"]
        )
    ).first()
    if not test:
        test = Assessment(
            owner_id=owner.id,
            curriculum_id=cur.id,
            title=spec["title"],
            kind=AssessmentKind.mcq,
            topic=spec["topic"],
            bloom_level=spec["bloom_level"],
            items=spec["items"],
            generation_params={"source": "demo"},
        )
        db.add(test)
        db.commit()
        db.refresh(test)
    return test


def _cards(db: Session, owner: User, cur: Curriculum, course: dict) -> int:
    """New cards (never reviewed, due now) so the Review screen has something to show."""
    items = {i["objective"]: i for i in course["test"]["items"]}
    made = 0
    for objective in course["review_objectives"]:
        exists = db.exec(
            select(ReviewCard).where(
                ReviewCard.user_id == owner.id,
                ReviewCard.curriculum_id == cur.id,
                ReviewCard.objective == objective,
            )
        ).first()
        if exists:
            continue
        item = items[objective]
        db.add(
            ReviewCard(
                user_id=owner.id,
                curriculum_id=cur.id,
                objective=objective,
                last_item={
                    k: item[k] for k in ("question", "choices", "answer_index", "explanation")
                },
            )
        )
        made += 1
    db.commit()
    return made


def install(
    db: Session, email: Optional[str] = None, *, embed: bool = True, demo_dir: Path = DEMO_DIR
) -> dict[str, Any]:
    """Seed the demo course for ``email`` (default: the first admin). Idempotent."""
    course = load_course(demo_dir)
    owner = _owner(db, email)
    cur = find(db, owner.id, course["demo_id"])
    created = cur is None
    if cur is None:
        cur = Curriculum(
            owner_id=owner.id,
            title=course["title"],
            subject=course["subject"],
            description=course["description"],
            structure={"demo_id": course["demo_id"], "modules": []},
            granularity="lesson",
            status=CurriculumStatus.active,
        )
        db.add(cur)
        db.commit()
        db.refresh(cur)

    sources = _sources(db, owner, cur, course)
    cur.structure = _structure(course, sources)
    flag_modified(cur, "structure")
    cur.updated_at = utcnow()
    db.add(cur)
    db.commit()

    lessons = _lessons(db, cur, course, sources)
    decks = [_deck(db, cur, lesson, spec["deck"]) for lesson, spec in lessons if spec.get("deck")]
    test = _test(db, owner, cur, course)
    cards = _cards(db, owner, cur, course)

    embedded, deferred = (0, "not attempted (--no-embed)")
    if embed:
        embedded, deferred = _embed(db, list(sources.values()))
    pending = sum(1 for s in sources.values() if s.status != SourceStatus.embedded)
    return {
        "curriculum_id": cur.id,
        "created": created,
        "owner": owner.email,
        "title": cur.title,
        "lessons": len(lessons),
        "decks": [
            {"lesson_id": d.lesson_id, "slides": d.slide_count, "seconds": round(d.duration_s)}
            for d in decks
        ],
        "test_id": test.id,
        "cards_added": cards,
        "sources": len(sources),
        "sources_embedded_now": embedded,
        "sources_not_embedded": pending,
        "embedding_deferred": deferred if pending else "",
    }


def status(db: Session, email: Optional[str] = None, *, demo_dir: Path = DEMO_DIR) -> dict:
    course = load_course(demo_dir)
    owner = _owner(db, email)
    cur = find(db, owner.id, course["demo_id"])
    if cur is None:
        return {"installed": False, "owner": owner.email}
    srcs = db.exec(select(Source).where(Source.curriculum_id == cur.id)).all()
    assets = db.exec(select(LessonAsset).where(LessonAsset.curriculum_id == cur.id)).all()
    return {
        "installed": True,
        "owner": owner.email,
        "curriculum_id": cur.id,
        "decks_ready": sum(1 for a in assets if deck_ready(a)),
        "sources_embedded": sum(1 for s in srcs if s.status == SourceStatus.embedded),
        "sources": len(srcs),
    }


def remove(db: Session, email: Optional[str] = None, *, demo_dir: Path = DEMO_DIR) -> dict:
    """Delete the demo and everything it made (rows, deck files, vectors). Idempotent."""
    from .routers.curriculum import purge_curriculum_records
    from .vectorstore import delete_by_curriculum

    course = json.loads((demo_dir / "course.json").read_text(encoding="utf-8"))
    owner = _owner(db, email)
    cur = find(db, owner.id, course["demo_id"])
    if cur is None:
        return {"removed": False, "owner": owner.email}
    cid = cur.id
    dirs = [
        deck_build.asset_dir(a)
        for a in db.exec(select(LessonAsset).where(LessonAsset.curriculum_id == cid)).all()
        if a.path
    ]
    db.exec(  # cascades in the database; deleted first so no row outlives its lesson
        LessonAsset.__table__.delete().where(LessonAsset.curriculum_id == cid)  # type: ignore[attr-defined]
    )
    # The demo's sources have no uploaded files, so they go in one statement; leaving
    # them to the shared purge makes SQLAlchemy warn after the curriculum cascade.
    db.exec(Source.__table__.delete().where(Source.curriculum_id == cid))  # type: ignore[attr-defined]
    purge_curriculum_records(db, cid)
    db.commit()
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)
    parent = deck_build.MEDIA_ROOT / deck_build.DECKS_DIRNAME / str(cid)
    if parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
    delete_by_curriculum(cid)
    return {"removed": True, "owner": owner.email, "curriculum_id": cid}
