"""The demo course (Phase 11): install, re-install, finish a deferred embed, remove.

The deck is narrated with the real Piper voice (no model call, no network once the
voice is present); embeddings use a fake embedder so no AI provider is needed. Every
row, deck file and vector the demo makes must be gone after ``remove``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlmodel import Session, select

from app import database, deck_build, demo, embeddings, tts, vectorstore
from app.migrate import migrate
from app.models import (
    Assessment,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    ReviewCard,
    Role,
    Source,
    SourceStatus,
    User,
)
from app.providers.router import configured_embed

pytestmark = pytest.mark.browser  # needs ffmpeg and the Piper voice, like the deck tests


class _Down(embeddings.EmbeddingError):
    pass


@pytest.fixture
def env(empty_database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    tts.download_piper_voice(demo.DEMO_VOICE)
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(deck_build, "MEDIA_ROOT", tmp_path / "media")
    monkeypatch.setattr(vectorstore, "_DB_DIR", tmp_path / "lancedb")
    state = {"up": False}

    def fake_embed(texts: list[str], **_: object) -> list[list[float]]:
        if not state["up"]:
            raise _Down("embedding model not reachable")
        return [[float(len(t) % 7), 1.0, 0.5, 0.25] for t in texts]

    monkeypatch.setattr(embeddings, "batch_embed", fake_embed)
    with Session(eng) as s:
        admin = User(email="admin@example.com", hashed_password="x", role=Role.admin)
        s.add(admin)
        s.add(User(email="later@example.com", hashed_password="x", role=Role.admin))
        s.commit()
        yield {"s": s, "admin": admin, "state": state, "media": tmp_path / "media"}
    eng.dispose()


def _counts(s: Session) -> dict[str, int]:
    return {
        t.__name__: len(s.exec(select(t)).all())
        for t in (Curriculum, Lesson, LessonAsset, Source, Assessment, ReviewCard)
    }


def test_the_course_files_are_complete_and_consistent() -> None:
    course = demo.load_course()
    keys = {s["key"] for s in course["sources"]}
    objectives = set()
    for module in course["modules"]:
        for lesson in module["lessons"]:
            objectives |= set(lesson["objectives"])
            assert lesson["body"].strip() and lesson["citations"]
            assert {c["source"] for c in lesson["citations"]} <= keys
            # every [N] in the body points at one of the lesson's citations

            used = {int(n) for n in re.findall(r"\[(\d+)\]", lesson["body"])}
            assert used == set(range(1, len(lesson["citations"]) + 1)), lesson["title"]
            for c in lesson["citations"]:  # quotes are real: they appear in the source text
                src = next(s for s in course["sources"] if s["key"] == c["source"])
                assert " ".join(c["quote"].split()) in " ".join(src["text"].split()), c["quote"]
    for item in course["test"]["items"]:
        assert item["objective"] in objectives
        assert 0 <= item["answer_index"] < len(item["choices"])
    assert set(course["review_objectives"]) <= {i["objective"] for i in course["test"]["items"]}
    assert all("Gutenberg" not in s["text"] for s in course["sources"])


def test_install_seeds_a_playable_course_and_is_idempotent(env: dict) -> None:
    s, admin = env["s"], env["admin"]
    first = demo.install(s)
    assert first["created"] and first["owner"] == "admin@example.com"  # the first admin
    assert first["lessons"] == 3 and first["sources"] == 4 and first["cards_added"] == 3
    assert first["sources_not_embedded"] == 4 and "not reachable" in first["embedding_deferred"]

    cur = s.get(Curriculum, first["curriculum_id"])
    assert cur.owner_id == admin.id and len(cur.structure["modules"][0]["lessons"]) == 3
    lesson = s.exec(select(Lesson).where(Lesson.lesson_uid == "demomem00001")).one()
    assert lesson.status == "ready" and "[1]" in lesson.body
    assert lesson.citations[0]["source_id"] in {src.id for src in s.exec(select(Source))}

    asset = s.exec(select(LessonAsset)).one()
    deck = deck_build.asset_dir(asset)
    assert asset.status == AssetStatus.ready and asset.provider == "piper"
    assert demo.DEMO_VOICE in asset.voice
    assert (deck / "index.html").is_file() and asset.slide_count == 7
    manifest_audio = sorted(p.name for p in (deck / "audio").glob("*.mp3"))
    assert manifest_audio == [f"slide.{i:02d}.mp3" for i in range(1, 8)]
    assert asset.duration_s > 30  # real narration, not clicks
    spec = json.loads((deck / "spec.json").read_text())
    assert spec["slides"][1]["audio"] == "audio/slide.03.mp3"

    card = s.exec(select(ReviewCard)).first()
    assert card.reps == 0 and card.last_item["choices"]  # new card with a question to show

    before = _counts(s)
    second = demo.install(s)
    assert not second["created"] and second["cards_added"] == 0
    assert _counts(s) == before
    assert s.exec(select(LessonAsset)).one().slug == asset.slug  # the deck was not rebuilt

    status = demo.status(s)
    assert status["installed"] and status["decks_ready"] == 1


def test_a_deferred_embed_finishes_on_the_next_run_then_remove_is_clean(env: dict) -> None:
    s, media = env["s"], env["media"]
    result = demo.install(s)
    cid = result["curriculum_id"]
    assert result["sources_not_embedded"] == 4

    env["state"]["up"] = True  # the AI was set up later
    again = demo.install(s)
    assert again["sources_embedded_now"] == 4 and again["sources_not_embedded"] == 0
    provider, model = configured_embed()
    ids = vectorstore.source_ids_for_curriculum(provider, model, cid)
    assert len(ids) == 4
    assert all(src.status == SourceStatus.embedded for src in s.exec(select(Source)))

    deck_dir = deck_build.asset_dir(s.exec(select(LessonAsset)).one())
    removed = demo.remove(s)
    assert removed["removed"] and removed["curriculum_id"] == cid
    s.expire_all()
    assert all(n == 0 for n in _counts(s).values()), _counts(s)
    assert not deck_dir.exists() and not (media / "decks" / str(cid)).exists()
    assert vectorstore.source_ids_for_curriculum(provider, model, cid) == []
    assert s.exec(select(User)).all()  # the accounts stay
    assert demo.remove(s) == {"removed": False, "owner": "admin@example.com"}


def test_the_course_goes_to_a_named_account_and_errors_are_plain(env: dict) -> None:
    s = env["s"]
    assert demo.install(s, "later@example.com", embed=False)["owner"] == "later@example.com"
    assert demo.status(s)["installed"] is False  # the first admin has none
    with pytest.raises(demo.DemoError, match="no account"):
        demo.install(s, "nobody@example.com")
    for u in s.exec(select(User)).all():
        u.role = Role.user
        s.add(u)
    s.commit()
    with pytest.raises(demo.DemoError, match="create-admin"):
        demo.install(s)
