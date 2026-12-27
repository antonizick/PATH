"""Runnable check: lesson_assets lifecycle + a real end-to-end deck build.

Exercises the live DB and the real filesystem, then cleans up after itself. The
model is stubbed (Phase 1 already proves generation); narration is real, so this
is the first point where a complete deck — HTML, audio, spec, coverage — exists
on disk exactly as a student would receive it.

Run: cd backend && .venv/bin/python tests/checks/test_lesson_media.py
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlmodel import Session, select  # noqa: E402

from app import deck_build  # noqa: E402
from app.database import engine  # noqa: E402
from app.deck_build import (  # noqa: E402
    asset_dir,
    build_slides,
    delete_asset,
    refresh_staleness,
)
from app.models import (  # noqa: E402
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    LessonStatus,
    User,
)
from app.tts import tts_health  # noqa: E402

BODY = """Rules are evaluated in order, and understanding that order is what
separates a firewall policy that works from one that merely looks correct.

## Top-down, first-match-wins
Rules are evaluated in order, starting at the top of the table. The first rule
whose match criteria fit the packet decides the packet's fate, and evaluation
stops there. No later rule is consulted and no rule is stronger than another.
A packet on port 443 tested against rule four, if matched, never reaches rule five.

## Shadowing
A rule is shadowed when some rule above it matches everything the lower rule
would have matched. The lower rule is unreachable and can never fire. This is not
a syntax error, so no firewall rejects the configuration and it survives review.
The tell is a hit counter that stays at zero after real production traffic.
"""

health = tts_health()
if not (health["ffmpeg"] and (health["xtts"]["available"] or health["piper"]["available"])):
    print("SKIP: needs ffmpeg + a TTS engine")
    sys.exit(0)


def fake_build_spec(
    *,
    title,
    body,
    objectives=None,
    citations=None,
    subtitle="",
    author="PATH",
    date="",
    generate=None,
    detail_level=None,
):
    """Stand-in for Phase 1 — deterministic, no model call, real section ids."""
    from app.deck_spec import coverage_report, split_sections

    sections = [s for s in split_sections(body, lesson_title=title) if s.teach]
    slides = [
        {
            "type": "content-list",
            "heading": s.heading,
            "covers": [s.id],
            "items": ["Ordered evaluation", "First match decides"],
            "narration": f"Here is what {s.heading} actually means in practice. " * 6,
        }
        for s in sections
    ]
    spec = {
        "version": 1,
        "title": title,
        "subtitle": subtitle,
        "author": author,
        "date": "28 July 2026",
        "animation_speed": "default",
        "model": "stub-model",
        "slides": [
            {"type": "title", "heading": title, "narration": "Opening."},
            *slides,
            {"type": "closing", "heading": "Recap", "narration": "Closing."},
        ],
    }
    spec["intro_audio"] = "audio/slide.01.mp3"
    for i, sl in enumerate(spec["slides"], start=2):
        sl["audio"] = f"audio/slide.{i:02d}.mp3"
    return spec, coverage_report(split_sections(body, lesson_title=title), slides)


deck_build.build_spec = fake_build_spec  # type: ignore[assignment]

created_dirs: list[Path] = []
with Session(engine) as db:
    owner = User(
        email="__lesson_media@test.local",
        hashed_password="x",
        display_name="t",
        storage_quota_mb=500,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)

    curr = Curriculum(
        owner_id=owner.id,
        title="__media_test__",
        structure={
            "modules": [
                {
                    "title": "M1",
                    "lessons": [
                        {"title": "Rule order", "objectives": ["Explain evaluation order"]}
                    ],
                }
            ]
        },
    )
    db.add(curr)
    db.commit()
    db.refresh(curr)

    lesson = Lesson(
        curriculum_id=curr.id,
        module_idx=0,
        lesson_idx=0,
        title="Rule order",
        body=BODY,
        status=LessonStatus.ready,
        version=1,
        citations=[],
    )
    db.add(lesson)
    db.commit()
    db.refresh(lesson)

    try:
        # ── Build ────────────────────────────────────────────────────────────
        stages: list[str] = []
        asset = build_slides(
            db,
            lesson,
            curr,
            objectives=["Explain evaluation order"],
            theme="forest",
            # A valid tweak, a rejected one, and a key that is
            # not tunable at all — all three in one build.
            theme_overrides={
                "accent-primary": "#123456",
                "font-body": "'Evil', serif",
                "bg": "javascript:alert(1)",
            },
            on_stage=stages.append,
        )
        created_dirs.append(asset_dir(asset))

        assert asset.status == AssetStatus.ready, (asset.status, asset.error)
        assert asset.kind == AssetKind.slides
        assert asset.source_version == lesson.version == 1
        assert asset.slug and len(asset.slug) == 16, asset.slug
        assert asset.path.startswith(f"decks/{curr.id}/{lesson.id}-"), asset.path
        assert asset.slide_count == len(asset.spec["slides"]) + 1, "intro slide counted"
        assert asset.duration_s > 1, asset.duration_s
        assert asset.bytes > 5000, asset.bytes
        assert asset.model == "stub-model" and asset.provider in ("ollama", "bedrock")
        assert any("Narrating" in s for s in stages), stages

        # ── What's actually on disk ──────────────────────────────────────────
        d = asset_dir(asset)
        html = (d / "index.html").read_text()
        assert html.startswith("<!DOCTYPE html>")
        spec = json.loads((d / "spec.json").read_text())
        cov = json.loads((d / "coverage.json").read_text())
        assert cov["ok"] and not cov["missed"], cov

        # ── The chosen palette reaches the deck the student opens ────────────
        from app.deck_themes import THEMES  # noqa: PLC0415 — local to this check

        assert spec["theme_id"] == "forest" == asset.spec["theme_id"]
        assert "--accent-primary: #123456;" in html, "a valid tweak must reach the CSS"
        assert (
            f"--bg: {THEMES['forest']['colors']['bg']};" in html
        ), "an override must not disturb the rest of the palette"
        assert (
            "Evil" not in html and "javascript:" not in html
        ), "a non-tunable key and a non-colour value must both be dropped"
        assert "--font-body: 'Inter', system-ui" in html, "font stack still intact"

        # Every slide's declared audio must exist and be non-empty — a deck that
        # renders but 404s its own narration is the failure this catches.
        declared = ["audio/slide.01.mp3"] + [s["audio"] for s in spec["slides"]]
        for rel in declared:
            f = d / rel
            assert f.is_file() and f.stat().st_size > 500, f"missing/empty narration: {rel}"
        assert len(list((d / "audio").glob("*.mp3"))) == len(declared), "no orphan audio"
        meta = json.loads((d / "audio" / "audio_meta.json").read_text())
        assert abs(meta["total_duration_s"] - asset.duration_s) < 0.01

        # ── Staleness is meaningless before a deck exists ────────────────────
        # A pending/building row carries source_version 0, which naively compared
        # against a real lesson version labels a deck that was never built
        # "outdated" — visible in the UI as an amber badge on a running build.
        from app.routers.lesson_media import _read

        fresh = LessonAsset(
            id=-1,
            lesson_id=lesson.id,
            curriculum_id=curr.id,
            kind=AssetKind.video,
            status=AssetStatus.building,
            source_version=0,
        )
        assert _read(fresh, lesson).stale is False, "a building asset must not read as stale"
        fresh.status = AssetStatus.failed
        assert _read(fresh, lesson).stale is False, "a failed asset must not read as stale"

        # ── Staleness ────────────────────────────────────────────────────────
        lesson.version = 2
        db.add(lesson)
        db.commit()
        assert refresh_staleness(db, curr.id) == 1
        db.refresh(asset)
        assert asset.status == AssetStatus.stale
        # Idempotent: a second pass marks nothing new.
        assert refresh_staleness(db, curr.id) == 0

        # ── A failed rebuild must not destroy the working deck ───────────────
        def boom(**kw):
            raise RuntimeError("planned failure")

        deck_build.build_spec = boom  # type: ignore[assignment]
        old_dir, old_html = asset_dir(asset), (asset_dir(asset) / "index.html").read_text()
        try:
            build_slides(db, lesson, curr)
        except RuntimeError as exc:
            assert "planned failure" in str(exc)
        else:
            raise AssertionError("expected the stubbed failure to propagate")
        db.refresh(asset)
        assert asset.status == AssetStatus.failed and "planned failure" in asset.error
        assert old_dir.is_dir(), "a failed rebuild deleted the previous deck"
        assert (old_dir / "index.html").read_text() == old_html, "previous deck was modified"
        assert not list(old_dir.parent.glob("*.building")), "staging dir left behind"
        deck_build.build_spec = fake_build_spec  # type: ignore[assignment]

        # ── One row per (lesson, kind) ───────────────────────────────────────
        rebuilt = build_slides(db, lesson, curr)
        created_dirs.append(asset_dir(rebuilt))
        assert rebuilt.id == asset.id, "rebuild must reuse the row, not add one"
        assert rebuilt.source_version == 2, "rebuild re-syncs to the current lesson"
        assert not old_dir.exists(), "the superseded deck directory was not cleaned up"
        n = len(db.exec(select(LessonAsset).where(LessonAsset.lesson_id == lesson.id)).all())
        assert n == 1, f"{n} rows for one (lesson, kind)"

        # ── Phase 6: quota ───────────────────────────────────────────────────
        from app.deck_build import (
            EST_MB_PER_DECK,
            QuotaExceeded,
            gc_deck_dirs,
            gc_staging_dirs,
            quota_status,
            storage_used_mb,
        )

        used = storage_used_mb(db, owner.id)
        assert used > 0, "the deck we just built must count against storage"
        q = quota_status(db, owner, planned_decks=3)
        assert q["estimate_mb"] == round(3 * EST_MB_PER_DECK, 1)
        assert q["used_mb"] == used and q["limit_mb"] == float(owner.storage_quota_mb)

        # Quota is checked before any model or TTS work, not after.
        original_quota = owner.storage_quota_mb
        owner.storage_quota_mb = 1  # 1 MB — already exceeded
        db.add(owner)
        db.commit()
        try:
            build_slides(db, lesson, curr)
        except QuotaExceeded as exc:
            assert "quota" in str(exc).lower() and "MB" in str(exc)
        else:
            raise AssertionError("build must refuse once the owner is over quota")
        assert quota_status(db, owner, planned_decks=1)["would_exceed"] is True
        owner.storage_quota_mb = original_quota
        db.add(owner)
        db.commit()
        # Unlimited (0/None) never blocks.
        owner.storage_quota_mb = 0
        db.add(owner)
        db.commit()
        assert quota_status(db, owner, planned_decks=99)["would_exceed"] is False
        owner.storage_quota_mb = original_quota
        db.add(owner)
        db.commit()

        # ── Phase 6: garbage collection ──────────────────────────────────────
        decks_root = deck_build.MEDIA_ROOT / deck_build.DECKS_DIRNAME
        live_dir = asset_dir(rebuilt)
        assert live_dir.is_dir()

        # An orphan: on disk, referenced by no row. Backdated past the grace
        # window, which otherwise protects in-flight builds.
        orphan = decks_root / str(curr.id) / "999999-deadbeefdeadbeef"
        orphan.mkdir(parents=True, exist_ok=True)
        (orphan / "index.html").write_text("orphan", encoding="utf-8")
        old_time = time.time() - 7200
        os.utime(orphan, (old_time, old_time))

        # A fresh orphan must survive — it may be a build in flight.
        fresh_orphan = decks_root / str(curr.id) / "999998-cafecafecafecafe"
        fresh_orphan.mkdir(parents=True, exist_ok=True)

        assert gc_deck_dirs() >= 1
        assert not orphan.exists(), "aged orphan deck dir survived GC"
        assert fresh_orphan.exists(), "GC deleted a dir young enough to be an active build"
        assert live_dir.is_dir(), "GC deleted a live deck"
        shutil.rmtree(fresh_orphan, ignore_errors=True)

        # Abandoned staging dirs (a restart mid-build) are a separate sweep.
        staging = decks_root / str(curr.id) / "424242-abcdefabcdefabcd.building"
        staging.mkdir(parents=True, exist_ok=True)
        os.utime(staging, (old_time, old_time))
        young_staging = decks_root / str(curr.id) / "424243-abcdefabcdefabce.building"
        young_staging.mkdir(parents=True, exist_ok=True)
        assert gc_staging_dirs() >= 1
        assert not staging.exists(), "aged staging dir survived GC"
        assert young_staging.exists(), "GC killed a staging dir for a running build"
        shutil.rmtree(young_staging, ignore_errors=True)
        assert live_dir.is_dir(), "staging GC touched a live deck"

        # ── Delete removes row and files ─────────────────────────────────────
        gone = asset_dir(rebuilt)
        delete_asset(db, rebuilt)
        assert not gone.exists(), "deck directory survived delete"
        assert (
            db.exec(select(LessonAsset).where(LessonAsset.lesson_id == lesson.id)).first() is None
        )

        print(
            f"lesson media OK — built {asset.slide_count} slides, "
            f"{asset.duration_s}s narration, {asset.bytes:,} bytes on disk"
        )
    finally:
        for d in created_dirs:
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
        # Children first, each committed before the parent — SQLAlchemy will not
        # order unrelated deletes for us.
        for row in db.exec(select(LessonAsset).where(LessonAsset.curriculum_id == curr.id)).all():
            db.delete(row)
        db.commit()
        for row in db.exec(select(Lesson).where(Lesson.curriculum_id == curr.id)).all():
            db.delete(row)
        db.commit()
        db.delete(curr)
        db.commit()
