"""A narrated deck, built with Piper and played in a real browser, offline (Phase 08 task 6).

This replaces ``tests/checks/test_deck_export.py``, which skipped itself when no deck
had been built or no browser was found, and so proved nothing on a fresh machine. Here
the test builds its own deck, and a missing Chromium is a **failure**, not a skip:

* the deck is made from a fixed spec (no model call) with the real Piper voice;
* the narration must be real, non-silent audio of the right length;
* the page is opened with name resolution switched off, so a single request that
  leaves the machine fails the test ("zero failed requests");
* the ZIP export is unpacked somewhere else and played again from there.

Needs ffmpeg, the venv's Chromium (``PLAYWRIGHT_BROWSERS_PATH=0 playwright install
chromium``, which ``deps.sh`` does) and the default Piper voice (fetched and
checksum-verified on first use).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from sqlmodel import Session

from app import database, tts
from app.config import settings
from app.migrate import migrate
from app.models import (
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    LessonStatus,
    User,
)
from app.routers import exports
from app.verify import deck

pytestmark = pytest.mark.browser

SPEC = deck.SPEC
play = deck.play
mean_volume_db = deck.mean_volume_db
build_deck = deck.build_deck


@pytest.fixture(scope="module")
def piper_voice() -> str:
    """The default voice, present and checksum-verified (downloaded the first time)."""
    tts.download_piper_voice(settings.piper_voice)
    return settings.piper_voice


@pytest.fixture(scope="module")
def deck(tmp_path_factory: pytest.TempPathFactory, piper_voice: str) -> tuple[Path, dict]:
    dest = tmp_path_factory.mktemp("media") / "deck"
    return dest, build_deck(dest)


def test_a_piper_deck_has_real_narration(deck: tuple[Path, dict]) -> None:
    dest, manifest = deck
    assert manifest["engine"] == "piper" and len(manifest["segments"]) == len(SPEC["slides"]) + 1
    for seg in manifest["segments"]:
        mp3 = dest / "audio" / seg["path"]
        assert seg["duration_s"] > 2.0, seg  # a real sentence, not a click
        assert mean_volume_db(mp3) > -45.0, f"{mp3.name} is (nearly) silent"


def test_the_deck_plays_with_no_network_at_all(deck: tuple[Path, dict]) -> None:
    dest, manifest = deck
    result = play(dest / "index.html")
    assert result["slides"] == len(SPEC["slides"]) + 1  # + the renderer's instruction slide
    assert result["audio"] and result["audio"]["paused"] is False, result
    assert result["audio"]["time"] > 0.5, f"narration did not advance: {result['audio']}"
    assert result["failed"] == [], f"failed requests: {result['failed'][:3]}"
    assert all(u.startswith("file://") for u in result["requested"]), result["requested"][:3]


def test_a_missing_chromium_is_a_failure_not_a_skip(tmp_path: Path) -> None:
    """With no browser to launch, the test helper raises; pytest reports a failure."""
    code = (
        "import sys; from pathlib import Path\n"
        "sys.path.insert(0, 'tests'); sys.path.insert(0, '.')\n"
        "import test_deck_browser as t\n"
        "t.play(Path(sys.argv[1]))\n"
    )
    page = tmp_path / "index.html"
    page.write_text("<html></html>")
    run = subprocess.run(
        [sys.executable, "-c", code, str(page)],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(tmp_path / "empty")},
        capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert run.returncode != 0
    assert "Chromium is not installed" in run.stderr, run.stderr[-400:]


# ── ZIP export: the bundle still plays once moved somewhere else ──────────────
@pytest.fixture
def exported(
    empty_database_url: str, deck: tuple[Path, dict], monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict]:
    dest, manifest = deck
    media = dest.parent
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(exports, "MEDIA_ROOT", media)
    with Session(eng) as s:
        owner = User(email="owner@example.com", hashed_password="x")
        other = User(email="other@example.com", hashed_password="x")
        s.add(owner)
        s.add(other)
        s.commit()
        cur = Curriculum(owner_id=owner.id, title="Networking: A/B & more")
        s.add(cur)
        s.commit()
        lesson = Lesson(
            curriculum_id=cur.id, module_idx=0, lesson_idx=0, title="Rule order",
            status=LessonStatus.ready,
        )  # fmt: skip
        s.add(lesson)
        s.commit()
        s.add(
            LessonAsset(
                lesson_id=lesson.id, curriculum_id=cur.id, kind=AssetKind.slides,
                status=AssetStatus.ready, slug="abc", path=dest.name,
                slide_count=len(SPEC["slides"]) + 1, duration_s=manifest["total_duration_s"],
            )
        )  # fmt: skip
        s.commit()
        yield {"s": s, "owner": owner, "other": other, "cur": cur, "lesson": lesson}
    eng.dispose()


def test_the_zip_export_plays_offline_from_elsewhere(exported: dict, tmp_path: Path) -> None:
    s, owner, cur, lesson = exported["s"], exported["owner"], exported["cur"], exported["lesson"]
    resp = exports.export_lesson_slides(cur.id, 0, 0, user=owner, session=s)
    zip_path = Path(resp.path)
    root = exports._deck_arcname(lesson)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        assert zf.testzip() is None
        zf.extractall(tmp_path / "unzipped_elsewhere")
    zip_path.unlink(missing_ok=True)
    assert {n.split("/")[0] for n in names} == {root}, "one top-level folder"
    audio = [n for n in names if n.endswith(".mp3")]
    assert len(audio) == len(SPEC["slides"]) + 1
    assert all(n.startswith(f"{root}/audio/") for n in audio)

    index = tmp_path / "unzipped_elsewhere" / root / "index.html"
    html = index.read_text(encoding="utf-8")
    assert "/media/" not in html and "localhost:" not in html
    for rel in set(re.findall(r'data-audio="([^"]+)"', html)):
        assert (index.parent / rel).is_file(), f"{rel} missing after extraction"
    result = play(index)
    assert result["slides"] == len(SPEC["slides"]) + 1
    assert result["audio"] and result["audio"]["paused"] is False and result["audio"]["time"] > 0.5
    assert result["failed"] == [], result["failed"][:3]


def test_the_curriculum_bundle_has_a_launcher_and_ownership_is_enforced(exported: dict) -> None:
    s, owner, other, cur = exported["s"], exported["owner"], exported["other"], exported["cur"]
    resp = exports.export_curriculum_slides(cur.id, None, user=owner, session=s)
    zip_path = Path(resp.path)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        croot = exports._safe_name(cur.title)
        assert f"{croot}/index.html" in names
        launcher = zf.read(f"{croot}/index.html").decode()
        decks = {n.split("/")[1] for n in names if n.count("/") >= 2}
    zip_path.unlink(missing_ok=True)
    assert decks and all(f'href="{d}/index.html"' in launcher for d in decks)
    for fn, args in (
        (exports.export_curriculum_slides, (cur.id, None)),
        (exports.export_lesson_slides, (cur.id, 0, 0)),
    ):
        with pytest.raises(HTTPException) as e:
            fn(*args, user=other, session=s)
        assert e.value.status_code == 404, f"{fn.__name__} leaked another user's decks"


def test_zip_names_are_filesystem_safe() -> None:
    assert exports._safe_name("A/B: “Quotes” & slashes") == "AB_Quotes__slashes"
    assert exports._safe_name("") == "lesson"
    assert len(exports._safe_name("x" * 200)) <= 48
