"""Deck build orchestration: lesson row -> spec -> narration -> files on disk.

Phase 3 of docs/history/LESSON_MEDIA_PLAN.md. Ties Phase 1 (`deck_spec`), Phase 2 (`tts`) and
Phase 0 (`deck_template`) together, owns the on-disk layout, and keeps the
`lesson_assets` row in step with what actually exists.

Kept out of the router so the whole pipeline is callable and testable without
FastAPI.

Concurrency: one global build at a time (`_BUILD_SEM`). LLM generation and TTS
both want the GPU, and a second concurrent build would contend for VRAM with the
first. Builds queue rather than fail.
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sqlmodel import Session, select

from .budgets import effective_storage_quota_mb
from .config import settings
from .deck_spec import CoverageError, apply_images, build_spec, image_cap, plan_images
from .deck_template import render_deck
from .deck_themes import resolve_theme
from .lesson_imagery import CACHE_DIRNAME, resolve_deck_images
from .models import (
    AssetKind,
    AssetStatus,
    Curriculum,
    Lesson,
    LessonAsset,
    LessonStatus,
    User,
    utcnow,
)
from .providers.base import ModelRole
from .providers.router import resolve_provider_model
from .tts import TTSError, synthesize

log = logging.getLogger(__name__)

__all__ = [
    "build_slides",
    "delete_asset",
    "asset_dir",
    "media_status",
    "build_active",
    "run_media_build",
    "cancel_media_build",
    "MediaJob",
    "refresh_staleness",
    "gc_staging_dirs",
    "gc_deck_dirs",
    "quota_status",
    "storage_used_mb",
    "QuotaExceeded",
    "EST_MB_PER_DECK",
]

# Set by main.py at import time to learn.MEDIA_ROOT — avoids a circular import
# (routers.learn imports models, models must not import routers).
MEDIA_ROOT = Path(__file__).resolve().parent.parent / "media"
DECKS_DIRNAME = "decks"

_BUILD_SEM = threading.Semaphore(1)


def asset_dir(asset: LessonAsset) -> Path:
    return MEDIA_ROOT / asset.path if asset.path else MEDIA_ROOT / DECKS_DIRNAME / str(asset.id)


def _new_dir(curriculum_id: int, lesson_id: int, slug: str) -> tuple[str, Path]:
    rel = f"{DECKS_DIRNAME}/{curriculum_id}/{lesson_id}-{slug}"
    return rel, MEDIA_ROOT / rel


def _dir_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _get_or_create_asset(db: Session, lesson: Lesson, kind: AssetKind) -> LessonAsset:
    asset = db.exec(
        select(LessonAsset).where(LessonAsset.lesson_id == lesson.id, LessonAsset.kind == kind)
    ).first()
    if asset:
        return asset
    asset = LessonAsset(
        lesson_id=lesson.id,
        curriculum_id=lesson.curriculum_id,
        kind=kind,
        slug=secrets.token_hex(8),
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


def refresh_staleness(db: Session, curriculum_id: int) -> int:
    """Mark ready assets stale when their lesson has moved on. Returns count."""
    rows = db.exec(
        select(LessonAsset, Lesson)
        .join(Lesson, Lesson.id == LessonAsset.lesson_id)  # type: ignore[arg-type]
        .where(LessonAsset.curriculum_id == curriculum_id)
    ).all()
    n = 0
    for asset, lesson in rows:
        if asset.status == AssetStatus.ready and asset.source_version != lesson.version:
            asset.status = AssetStatus.stale
            asset.updated_at = utcnow()
            db.add(asset)
            n += 1
    if n:
        db.commit()
    return n


class QuotaExceeded(RuntimeError):
    """The owner's storage budget cannot accommodate another deck."""


# Measured 2026-07-28 across real builds: 8 slides / ~9 min narration / ~6 MB.
# Raised to 8.0 on 2026-07-30: deck imagery adds ~4 photos at ~250-500 KB each
# after downscaling to `lesson_image_max_width`. Used only for the pre-build
# estimate and the quota check, never for timing.
EST_MB_PER_DECK = 8.0


def storage_used_mb(db: Session, owner_id: int) -> float:
    """Bytes on disk across every deck this user owns, in MB."""
    total = db.exec(
        select(LessonAsset.bytes)
        .join(Curriculum, Curriculum.id == LessonAsset.curriculum_id)  # type: ignore[arg-type]
        .where(Curriculum.owner_id == owner_id)
    ).all()
    return round(sum(b or 0 for b in total) / 1048576, 2)


def quota_status(db: Session, owner: User, planned_decks: int = 0) -> dict[str, Any]:
    """Where the owner stands, plus what a planned build would cost.

    Surfaced before a build so 'you need more space' arrives up front rather
    than as a half-written deck on a full disk.
    """
    used = storage_used_mb(db, owner.id)
    limit = float(effective_storage_quota_mb(db, owner))
    estimate = round(planned_decks * EST_MB_PER_DECK, 1)
    return {
        "used_mb": used,
        "limit_mb": limit,
        "estimate_mb": estimate,
        "remaining_mb": round(limit - used, 2) if limit else None,
        "would_exceed": bool(limit and used + estimate > limit),
    }


def _check_quota(db: Session, owner_id: int) -> None:
    owner = db.get(User, owner_id)
    if not owner:
        return
    limit = effective_storage_quota_mb(db, owner)
    if not limit:
        return
    used = storage_used_mb(db, owner_id)
    if used + EST_MB_PER_DECK > limit:
        raise QuotaExceeded(
            f"Storage quota reached: {used:.0f} MB of {limit} MB used, and a "
            f"presentation needs about {EST_MB_PER_DECK:.0f} MB. Delete some presentations or "
            "raise the quota."
        )


def build_slides(
    db: Session,
    lesson: Lesson,
    curriculum: Curriculum,
    *,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
    objectives: Optional[list[str]] = None,
    theme: Optional[str] = None,
    theme_overrides: Optional[dict[str, str]] = None,
    detail_level: Optional[str] = None,
    on_stage: Optional[Callable[[str], None]] = None,
) -> LessonAsset:
    """Build (or rebuild) the narrated web-slide deck for one lesson.

    Serialized against every other build. Writes into a fresh directory and only
    swaps it in once complete, so a failed rebuild never leaves the student with
    a half-written deck where a working one used to be.
    """

    def stage(s: str) -> None:
        if on_stage:
            on_stage(s)

    if lesson.status != LessonStatus.ready or not lesson.body.strip():
        raise CoverageError(f"Lesson {lesson.title!r} is not compiled yet — compile it first.")
    # Checked before any model or TTS work: failing after eight minutes of
    # narration would waste the GPU and the learner's time.
    _check_quota(db, curriculum.owner_id)

    asset = _get_or_create_asset(db, lesson, AssetKind.slides)
    asset.status = AssetStatus.building
    asset.error = None
    asset.updated_at = utcnow()
    db.add(asset)
    db.commit()

    old_dir = asset_dir(asset) if asset.path else None
    slug = secrets.token_hex(8)
    rel, new_dir = _new_dir(curriculum.id, lesson.id, slug)
    staging = new_dir.with_name(new_dir.name + ".building")

    with _BUILD_SEM:
        try:
            if staging.exists():
                shutil.rmtree(staging)
            (staging / "audio").mkdir(parents=True, exist_ok=True)

            stage("Planning slides")
            provider, _ = resolve_provider_model(ModelRole.professor)
            spec, coverage = build_spec(
                title=lesson.title,
                body=lesson.body,
                objectives=objectives or [],
                citations=lesson.citations or [],
                subtitle=f"Module {lesson.module_idx + 1} · Lesson {lesson.lesson_idx + 1}",
                detail_level=detail_level,
            )
            # Applied after generation, not during: the palette is presentation,
            # and keeping it out of `build_spec` means a re-theme never needs the
            # model again. Stored in the spec so the exported ZIP and any later
            # re-render carry the same look.
            theme_id, colors = resolve_theme(theme, theme_overrides)
            spec["theme_id"] = theme_id
            spec["theme"] = colors

            # Imagery, before narration so a slow image-search round trip overlaps
            # nothing expensive and a failure is discovered early. Every step
            # here is best-effort by design: no network, blocked egress, or a
            # source outage leaves the deck exactly as it was without photos.
            # This is the one place PATH fetches at build time rather than
            # install time — see docs/history/DEPLOYMENT_PLAN §8, rule 2 carve-out.
            if settings.lesson_images_enabled:
                stage("Finding images")
                try:
                    plan = plan_images(lesson.title, spec["slides"])
                    if plan:
                        resolved = resolve_deck_images(
                            plan,
                            staging / "images",
                            theme=colors,
                            max_images=image_cap(spec["slides"]),
                            cache_dir=MEDIA_ROOT / CACHE_DIRNAME,
                        )
                        n = apply_images(spec["slides"], resolved)
                        spec["image_count"] = n
                        log.info("deck %s: %d/%d images applied", lesson.id, n, len(plan))
                except Exception as exc:  # noqa: BLE001 — never lose a deck over decoration
                    log.warning("deck imagery skipped for lesson %s: %s", lesson.id, exc)

            stage(f"Narrating {len(spec['slides'])} slides")
            segments = [{"id": "slide.01", "text": _intro_narration(spec)}]
            for i, slide in enumerate(spec["slides"], start=2):
                segments.append({"id": f"slide.{i:02d}", "text": slide.get("narration", "")})
            manifest = synthesize(segments, staging / "audio", voice=voice, speed=speed)

            stage("Rendering deck")
            (staging / "index.html").write_text(render_deck(spec), encoding="utf-8")
            (staging / "spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
            (staging / "coverage.json").write_text(json.dumps(coverage, indent=2), encoding="utf-8")

            # Swap in atomically-enough: the new dir is complete before the old
            # one is touched.
            new_dir.parent.mkdir(parents=True, exist_ok=True)
            if new_dir.exists():
                shutil.rmtree(new_dir)
            staging.rename(new_dir)
            if old_dir and old_dir.exists() and old_dir != new_dir:
                shutil.rmtree(old_dir, ignore_errors=True)

            asset.slug = slug
            asset.path = rel
            asset.spec = spec
            asset.coverage = coverage
            asset.slide_count = len(spec["slides"]) + 1  # + renderer's intro slide
            asset.duration_s = manifest["total_duration_s"]
            asset.bytes = _dir_bytes(new_dir)
            asset.voice = manifest["voice"]
            asset.model = spec.get("model", "")
            asset.provider = provider
            asset.source_version = lesson.version
            asset.status = AssetStatus.ready
            asset.error = None
        except Exception as exc:  # noqa: BLE001 — recorded on the row, re-raised
            shutil.rmtree(staging, ignore_errors=True)
            asset.status = AssetStatus.failed
            asset.error = str(exc)[:2000]
            log.error("Deck build failed for lesson %s: %s", lesson.title, exc)
            raise
        finally:
            asset.updated_at = utcnow()
            db.add(asset)
            db.commit()

    return asset


def _intro_narration(spec: dict[str, Any]) -> str:
    """Narration for the renderer's auto-generated instruction slide.

    Deterministic, not model-written: it is navigation help, identical on every
    deck, and paying a model call for it would be waste.
    """
    return (
        f"{spec.get('title', 'This lesson')}. Use the arrow keys, the buttons at the "
        "bottom right, or just click anywhere to move through the presentation. "
        "Each slide narrates itself, and it advances automatically when the "
        "narration finishes. Let's begin."
    )


def gc_staging_dirs(max_age_s: float = 3600) -> int:
    """Remove abandoned `*.building` staging dirs. Returns count.

    The in-process build cleans up its own staging dir on failure, but a process
    restart mid-build (uvicorn --reload in dev, a deploy in production) kills the
    task outright and leaves one behind. Age-gated so a running build is never
    touched.
    """
    root = MEDIA_ROOT / DECKS_DIRNAME
    if not root.is_dir():
        return 0
    now = time.time()
    removed = 0
    for d in root.glob("*/*.building"):
        if d.is_dir() and now - d.stat().st_mtime > max_age_s:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    if removed:
        log.info("Deck GC: removed %d abandoned staging dir(s)", removed)
    return removed


def gc_deck_dirs() -> int:
    """Delete deck directories no `lesson_assets` row points at. Returns count.

    The DB cascades on curriculum/lesson delete, so the rows vanish and the files
    do not. At ~6 MB per lesson that accumulates quietly and invisibly, which is
    the worst kind of leak. One scan catches every source: curriculum deletes,
    lesson deletes, and superseded directories from a rebuild that crashed
    between the swap and the row update.
    """
    from .database import engine

    root = MEDIA_ROOT / DECKS_DIRNAME
    if not root.is_dir():
        return 0

    with Session(engine) as db:
        live = {p for p in db.exec(select(LessonAsset.path)).all() if p}
    live_dirs = {(MEDIA_ROOT / p).resolve() for p in live}

    now = time.time()
    removed = 0
    for cur_dir in root.iterdir():
        if not cur_dir.is_dir():
            continue
        for deck in cur_dir.iterdir():
            if not deck.is_dir() or deck.name.endswith(".building"):
                continue  # staging dirs are gc_staging_dirs()' business
            if deck.resolve() in live_dirs:
                continue
            # Grace window: a build in flight has created its target dir but the
            # row may not carry the path yet.
            if now - deck.stat().st_mtime < 3600:
                continue
            shutil.rmtree(deck, ignore_errors=True)
            removed += 1
        # Tidy an emptied curriculum folder.
        if cur_dir.is_dir() and not any(cur_dir.iterdir()):
            cur_dir.rmdir()
    if removed:
        log.info("Deck GC: removed %d orphaned deck director(ies)", removed)
    return removed


def delete_asset(db: Session, asset: LessonAsset) -> None:
    """Remove the row and everything on disk under it."""
    path = asset_dir(asset)
    if path.exists() and path.is_relative_to(MEDIA_ROOT / DECKS_DIRNAME):
        shutil.rmtree(path, ignore_errors=True)
    db.delete(asset)
    db.commit()


# ── Batch build job (mirrors learn.py's compile job) ─────────────────────────
@dataclass
class MediaLessonResult:
    module_idx: int
    lesson_idx: int
    title: str
    status: str
    skipped: bool = False
    error: Optional[str] = None


@dataclass
class MediaJob:
    curriculum_id: int
    running: bool = True
    total: int = 0
    built: int = 0
    skipped: int = 0
    failed: int = 0
    current_lesson: Optional[str] = None
    current_stage: Optional[str] = None
    elapsed_s: Optional[int] = None
    lessons: list[MediaLessonResult] = field(default_factory=list)


_jobs: dict[int, MediaJob] = {}
_job_lock = threading.Lock()
_cancel: set[int] = set()


def media_status(curriculum_id: int) -> Optional[MediaJob]:
    with _job_lock:
        return _jobs.get(curriculum_id)


def build_active(curriculum_id: int) -> bool:
    with _job_lock:
        job = _jobs.get(curriculum_id)
        return bool(job and job.running)


def cancel_media_build(curriculum_id: int) -> None:
    with _job_lock:
        _cancel.add(curriculum_id)


def start_job(curriculum_id: int) -> MediaJob:
    with _job_lock:
        job = MediaJob(curriculum_id=curriculum_id)
        _jobs[curriculum_id] = job
        _cancel.discard(curriculum_id)
        return job


def run_media_build(
    curriculum_id: int,
    user_id: int,
    *,
    only_missing: bool = True,
    rebuild_stale: bool = False,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
    theme: Optional[str] = None,
    theme_overrides: Optional[dict[str, str]] = None,
    detail_level: Optional[str] = None,
    lesson_ids: Optional[list[int]] = None,
) -> None:
    """Background worker: build decks across a curriculum. Own DB session."""
    from .database import engine  # local import: engine setup must not run at import time

    t0 = time.monotonic()
    with Session(engine) as db:
        curriculum = db.get(Curriculum, curriculum_id)
        if not curriculum:
            log.error("Media build: curriculum %d not found", curriculum_id)
            return
        refresh_staleness(db, curriculum_id)

        stmt = select(Lesson).where(
            Lesson.curriculum_id == curriculum_id, Lesson.status == LessonStatus.ready
        )
        lessons = sorted(db.exec(stmt).all(), key=lambda x: (x.module_idx, x.lesson_idx))
        if lesson_ids:
            lessons = [x for x in lessons if x.id in set(lesson_ids)]

        objectives_by_pos = _objectives_map(curriculum)
        job = media_status(curriculum_id) or start_job(curriculum_id)
        with _job_lock:
            job.total = len(lessons)

        for lesson in lessons:
            with _job_lock:
                if curriculum_id in _cancel:
                    log.info(
                        "Media build for curriculum %d cancelled at %d/%d",
                        curriculum_id,
                        job.built,
                        job.total,
                    )
                    break
                job.current_lesson = lesson.title
                job.current_stage = "Starting"
                job.elapsed_s = int(time.monotonic() - t0)

            existing = db.exec(
                select(LessonAsset).where(
                    LessonAsset.lesson_id == lesson.id, LessonAsset.kind == AssetKind.slides
                )
            ).first()
            up_to_date = existing and existing.status == AssetStatus.ready
            is_stale = existing and existing.status == AssetStatus.stale
            if only_missing and (up_to_date or (is_stale and not rebuild_stale)):
                with _job_lock:
                    job.skipped += 1
                    job.built += 1
                    job.lessons.append(
                        MediaLessonResult(
                            lesson.module_idx,
                            lesson.lesson_idx,
                            lesson.title,
                            "ready",
                            skipped=True,
                        )
                    )
                continue

            def _stage(s: str, _job: MediaJob = job) -> None:
                with _job_lock:
                    _job.current_stage = s
                    _job.elapsed_s = int(time.monotonic() - t0)

            try:
                build_slides(
                    db,
                    lesson,
                    curriculum,
                    voice=voice,
                    speed=speed,
                    theme=theme,
                    theme_overrides=theme_overrides,
                    detail_level=detail_level,
                    objectives=objectives_by_pos.get((lesson.module_idx, lesson.lesson_idx), []),
                    on_stage=_stage,
                )
                result = MediaLessonResult(
                    lesson.module_idx, lesson.lesson_idx, lesson.title, "ready"
                )
                with _job_lock:
                    job.built += 1
            except (CoverageError, TTSError, Exception) as exc:  # noqa: BLE001
                log.error("Deck build failed [%s]: %s", lesson.title, exc)
                result = MediaLessonResult(
                    lesson.module_idx,
                    lesson.lesson_idx,
                    lesson.title,
                    "failed",
                    error=str(exc)[:500],
                )
                with _job_lock:
                    job.failed += 1
                    job.built += 1
            with _job_lock:
                job.lessons.append(result)

        with _job_lock:
            job.running = False
            job.current_lesson = None
            job.current_stage = None
            job.elapsed_s = int(time.monotonic() - t0)
            _cancel.discard(curriculum_id)


def _objectives_map(curriculum: Curriculum) -> dict[tuple[int, int], list[str]]:
    out: dict[tuple[int, int], list[str]] = {}
    for m_idx, module in enumerate((curriculum.structure or {}).get("modules", [])):
        for l_idx, spec in enumerate(module.get("lessons", [])):
            out[(m_idx, l_idx)] = spec.get("objectives", [])
    return out
