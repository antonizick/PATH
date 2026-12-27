"""Lesson media: build, list, launch, and delete narrated presentations.

Phase 3 of docs/history/LESSON_MEDIA_PLAN.md. Thin HTTP layer over `deck_build` — ownership
checks, job kickoff, status polling. All the work lives in `app/deck_build.py`.

# lucent: in-process BackgroundTasks ceiling, same as learn.py — a build is lost
#   on restart. Upgrade to a persistent queue alongside compile, not before.
"""

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from .. import video_export as vexport
from ..database import get_session
from ..deck_build import (
    build_active,
    cancel_media_build,
    delete_asset,
    media_status,
    quota_status,
    refresh_staleness,
    run_media_build,
    start_job,
)
from ..deck_themes import DEFAULT_THEME, TUNABLE, theme_catalog
from ..media_auth import mint_open_token
from ..models import AssetKind, AssetStatus, Curriculum, Lesson, LessonAsset, LessonStatus, User
from ..schemas import (
    DeckThemeCatalog,
    LessonAssetRead,
    MediaBuildRequest,
    MediaBuildStatus,
    MediaLessonResultRead,
    MediaManifest,
    MediaPrefs,
    MediaPrefsUpdate,
    VideoExportRequest,
    VideoExportStatus,
)
from ..security import get_current_user, require_budget
from ..tts import deck_voice_choices, tts_health
from .exports import _safe_name

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/learn", tags=["lesson-media"])


def _owned_curriculum(db: Session, curriculum_id: int, user: User) -> Curriculum:
    curr = db.get(Curriculum, curriculum_id)
    if not curr or curr.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    return curr


def _lesson(db: Session, curriculum_id: int, module_idx: int, lesson_idx: int) -> Lesson:
    lesson = db.exec(
        select(Lesson).where(
            Lesson.curriculum_id == curriculum_id,
            Lesson.module_idx == module_idx,
            Lesson.lesson_idx == lesson_idx,
        )
    ).first()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    return lesson


def _read(asset: LessonAsset, lesson: Lesson) -> LessonAssetRead:
    ready = asset.status == AssetStatus.ready
    # Staleness only means something once a deck exists. A pending/building/failed
    # row still has source_version 0, which would otherwise read as "outdated"
    # against any real lesson version and label a deck that has never been built.
    built = asset.status in (AssetStatus.ready, AssetStatus.stale)
    stale = built and (asset.status == AssetStatus.stale or asset.source_version != lesson.version)
    cov = asset.coverage or {}
    return LessonAssetRead(
        id=asset.id,
        lesson_id=asset.lesson_id,
        curriculum_id=asset.curriculum_id,
        module_idx=lesson.module_idx,
        lesson_idx=lesson.lesson_idx,
        title=lesson.title,
        kind=asset.kind.value,
        status=asset.status.value,
        # Decks are viewable while stale — the content is merely older than the
        # lesson, not broken.
        url=f"/media/{asset.path}/index.html" if (ready or stale) and asset.path else None,
        slide_count=asset.slide_count,
        duration_s=asset.duration_s,
        bytes=asset.bytes,
        voice=asset.voice,
        model=asset.model,
        provider=asset.provider,
        stale=stale,
        theme=(asset.spec or {}).get("theme_id", ""),
        coverage_ratio=cov.get("ratio"),
        warnings=cov.get("warnings", []),
        error=asset.error,
        detail_level=(asset.spec or {}).get("detail_level", ""),
        updated_at=asset.updated_at.isoformat() if asset.updated_at else None,
    )


def check_deck_voice(voice: Optional[str]) -> Optional[str]:
    """The trust boundary for a build's voice (ADR-0042): only an offered choice.

    Null or empty means the Settings default. Anything else must be one of
    ``deck_voice_choices()``: an installed Piper voice, a cloned XTTS voice, a
    ready premium engine, or the active Polly voice. A ``piper:`` name is never
    turned into a path unless it is installed, and a client never names a billed
    model or voice id.
    """
    if not voice:
        return None
    if voice not in {c["value"] for c in deck_voice_choices()}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="That voice is not offered here. Choose one from the Voice list.",
        )
    return voice


def _status(curriculum_id: int) -> MediaBuildStatus:
    job = media_status(curriculum_id)
    if not job:
        return MediaBuildStatus(
            curriculum_id=curriculum_id,
            running=False,
            total=0,
            built=0,
            skipped=0,
            failed=0,
            lessons=[],
        )
    return MediaBuildStatus(
        curriculum_id=curriculum_id,
        running=job.running,
        total=job.total,
        built=job.built,
        skipped=job.skipped,
        failed=job.failed,
        current_lesson=job.current_lesson,
        current_stage=job.current_stage,
        elapsed_s=job.elapsed_s,
        lessons=[MediaLessonResultRead(**vars(r)) for r in job.lessons],
    )


@router.get("/media/themes", response_model=DeckThemeCatalog)
def deck_themes(user: User = Depends(get_current_user)) -> DeckThemeCatalog:
    """Palettes for the build-time theme picker.

    Path shape matters: `/api/learn/deck-themes` would be matched by learn.py's
    `GET /api/learn/{curriculum_id}` — included first — and 422 on the int parse.
    A literal second segment cannot collide with `{curriculum_id}/media`.
    """
    return DeckThemeCatalog(
        themes=theme_catalog(),
        default=DEFAULT_THEME,
        tunable=[[k, label, group] for k, label, group in TUNABLE],
    )


def _prefs(user: User) -> MediaPrefs:
    return MediaPrefs(
        voice=user.media_pref_voice,
        speed=user.media_pref_speed,
        theme=user.media_pref_theme,
        theme_overrides=user.media_pref_theme_overrides,
        detail_level=user.media_pref_detail_level,
    )


@router.put("/media/prefs", response_model=MediaPrefs)
def save_media_prefs(
    payload: MediaPrefsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> MediaPrefs:
    """Persist the picker's current voice/speed/theme/detail-level as this
    account's default.

    Called the moment the user changes a picker control — not tied to a build —
    so the choice survives to the next device/session even if they never click
    Build. Only fields actually sent are updated.
    """
    if payload.voice is not None:
        user.media_pref_voice = payload.voice
    if payload.speed is not None:
        user.media_pref_speed = payload.speed
    if payload.theme is not None:
        user.media_pref_theme = payload.theme
    if payload.theme_overrides is not None:
        user.media_pref_theme_overrides = payload.theme_overrides
    if payload.detail_level is not None:
        user.media_pref_detail_level = payload.detail_level
    db.add(user)
    db.commit()
    db.refresh(user)
    return _prefs(user)


@router.get("/{curriculum_id}/media", response_model=MediaManifest)
def list_media(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> MediaManifest:
    """Every generated asset for a curriculum — drives the Learn nav chips."""
    _owned_curriculum(db, curriculum_id, user)
    refresh_staleness(db, curriculum_id)
    rows = db.exec(
        select(LessonAsset, Lesson)
        .join(Lesson, Lesson.id == LessonAsset.lesson_id)  # type: ignore[arg-type]
        .where(LessonAsset.curriculum_id == curriculum_id)
    ).all()
    assets = sorted(
        (_read(a, x) for a, x in rows), key=lambda r: (r.module_idx, r.lesson_idx, r.kind)
    )
    missing = db.exec(
        select(Lesson).where(
            Lesson.curriculum_id == curriculum_id, Lesson.status == LessonStatus.ready
        )
    ).all()
    planned = max(0, len(missing) - sum(1 for a in assets if a.kind == "slides" and a.url))
    return MediaManifest(
        curriculum_id=curriculum_id,
        assets=assets,
        tts=tts_health(),
        quota=quota_status(db, user, planned_decks=planned),
        prefs=_prefs(user),
        voices=deck_voice_choices(),
    )


@router.get("/{curriculum_id}/media/status", response_model=MediaBuildStatus)
def media_build_status(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> MediaBuildStatus:
    _owned_curriculum(db, curriculum_id, user)
    st = _status(curriculum_id)
    # One extra SUM per poll, so the quota line tracks disk as decks land. The
    # estimate counts only the lessons still to come, not the whole job.
    remaining = max(0, st.total - st.built - st.skipped - st.failed)
    st.quota = quota_status(db, user, planned_decks=remaining)
    return st


@router.post("/{curriculum_id}/media/build", response_model=MediaBuildStatus)
def build_media(
    curriculum_id: int,
    background_tasks: BackgroundTasks,
    payload: Optional[MediaBuildRequest] = None,
    user: User = Depends(require_budget("slideshow")),
    db: Session = Depends(get_session),
) -> MediaBuildStatus:
    """Build presentations across a curriculum. Returns immediately; poll status."""
    _owned_curriculum(db, curriculum_id, user)
    req = payload or MediaBuildRequest()
    voice = check_deck_voice(req.voice)

    unsupported = set(req.kinds) - {AssetKind.slides.value}
    if unsupported:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Not implemented yet: {', '.join(sorted(unsupported))}. Slides only for now.",
        )
    if build_active(curriculum_id):
        return _status(curriculum_id)

    # A batch compile rewrites the very lesson rows a build reads from.
    from .learn import compile_active

    if compile_active(curriculum_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A lesson compile is running for this curriculum — wait for it to finish.",
        )

    # A named set of lessons is always an explicit "rebuild these" — honouring
    # only_missing there would silently skip every lesson the student picked,
    # which is the opposite of what selecting them meant.
    only_missing = False if req.lesson_ids else req.only_missing

    start_job(curriculum_id)
    background_tasks.add_task(
        run_media_build,
        curriculum_id,
        user.id,
        only_missing=only_missing,
        rebuild_stale=req.rebuild_stale,
        voice=voice,
        speed=req.speed,
        theme=req.theme,
        theme_overrides=req.theme_overrides,
        detail_level=req.detail_level,
        lesson_ids=req.lesson_ids,
    )
    return _status(curriculum_id)


@router.post("/{curriculum_id}/media/cancel", response_model=MediaBuildStatus)
def cancel_build(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> MediaBuildStatus:
    _owned_curriculum(db, curriculum_id, user)
    cancel_media_build(curriculum_id)
    return _status(curriculum_id)


@router.post(
    "/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/media", response_model=MediaBuildStatus
)
def build_lesson_media(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    background_tasks: BackgroundTasks,
    payload: Optional[MediaBuildRequest] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> MediaBuildStatus:
    """Build (or rebuild) one lesson's presentation."""
    _owned_curriculum(db, curriculum_id, user)
    lesson = _lesson(db, curriculum_id, module_idx, lesson_idx)
    req = payload or MediaBuildRequest()
    voice = check_deck_voice(req.voice)
    if build_active(curriculum_id):
        return _status(curriculum_id)

    start_job(curriculum_id)
    background_tasks.add_task(
        run_media_build,
        curriculum_id,
        user.id,
        only_missing=False,
        rebuild_stale=True,
        voice=voice,
        speed=req.speed,
        theme=req.theme,
        theme_overrides=req.theme_overrides,
        detail_level=req.detail_level,
        lesson_ids=[lesson.id],
    )
    return _status(curriculum_id)


@router.get(
    "/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/media", response_model=list[LessonAssetRead]
)
def get_lesson_media(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[LessonAssetRead]:
    _owned_curriculum(db, curriculum_id, user)
    lesson = _lesson(db, curriculum_id, module_idx, lesson_idx)
    rows = db.exec(select(LessonAsset).where(LessonAsset.lesson_id == lesson.id)).all()
    return [_read(a, lesson) for a in rows]


@router.delete(
    "/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/media/{kind}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_lesson_media(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    kind: AssetKind,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    """Delete one asset — DB row and everything on disk under it."""
    _owned_curriculum(db, curriculum_id, user)
    lesson = _lesson(db, curriculum_id, module_idx, lesson_idx)
    asset = db.exec(
        select(LessonAsset).where(LessonAsset.lesson_id == lesson.id, LessonAsset.kind == kind)
    ).first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such asset")
    delete_asset(db, asset)


@router.post("/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/media/{kind}/open")
def open_media(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    kind: AssetKind,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Mint a one-time URL that opens this deck in a new tab.

    The SPA cannot put its Bearer token on a `window.open`, and a browser cannot
    put one on the `<audio>` elements inside the deck either — so the deck is
    reached by a top-level navigation carrying a 60-second token, which the
    hand-off route exchanges for a scoped cookie. See `app/media_auth.py`.
    """
    _owned_curriculum(db, curriculum_id, user)
    lesson = _lesson(db, curriculum_id, module_idx, lesson_idx)
    asset = db.exec(
        select(LessonAsset).where(LessonAsset.lesson_id == lesson.id, LessonAsset.kind == kind)
    ).first()
    if not asset or not asset.path or asset.status not in (AssetStatus.ready, AssetStatus.stale):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No presentation built for this lesson yet",
        )
    token = mint_open_token(user.id)
    return {"url": f"/api/media/open?t={token}&p={asset.path}/index.html"}


# ── Video export (Phase 5) ──────────────────────────────────────────────────
# Ephemeral by design — see video_export.py's module docstring. Every lesson's
# narrated deck is rendered to a temp mp4 and the whole course concatenated
# into one download; nothing survives the request past the download route's
# cleanup, so this deliberately has no LessonAsset row and no `/media` path.


@router.post("/{curriculum_id}/media/video-export", response_model=VideoExportStatus)
def start_video_export(
    curriculum_id: int,
    background_tasks: BackgroundTasks,
    payload: Optional[VideoExportRequest] = None,
    user: User = Depends(require_budget("video")),
    db: Session = Depends(get_session),
) -> VideoExportStatus:
    """Render every lesson's presentation into one downloadable course video.

    Presentations selected on the Learn page's Presentations tile narrow this
    (and the Export Slides ZIP) to just those lessons — unselected means all.
    """
    _owned_curriculum(db, curriculum_id, user)
    if build_active(curriculum_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A presentation build is running for this curriculum — wait for it to finish.",
        )
    from .learn import compile_active

    if compile_active(curriculum_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A lesson compile is running for this curriculum — wait for it to finish.",
        )

    vexport.sweep_stale()  # opportunistic — no periodic scheduler in this codebase
    if vexport.is_running(curriculum_id):
        return VideoExportStatus(**vexport.read_status(curriculum_id))

    vexport.start(curriculum_id)
    lesson_ids = payload.lesson_ids if payload else None
    background_tasks.add_task(vexport.run_export, curriculum_id, user.id, lesson_ids)
    return VideoExportStatus(**vexport.read_status(curriculum_id))


@router.get("/{curriculum_id}/media/video-export/status", response_model=VideoExportStatus)
def video_export_status(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> VideoExportStatus:
    _owned_curriculum(db, curriculum_id, user)
    return VideoExportStatus(**vexport.read_status(curriculum_id))


@router.post("/{curriculum_id}/media/video-export/cancel", response_model=VideoExportStatus)
def cancel_video_export(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> VideoExportStatus:
    _owned_curriculum(db, curriculum_id, user)
    vexport.cancel(curriculum_id)
    return VideoExportStatus(**vexport.read_status(curriculum_id))


@router.get("/{curriculum_id}/media/video-export/download")
def download_video_export(
    curriculum_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_session)
) -> FileResponse:
    """Stream the finished course video, then delete it — never served twice."""
    cur = _owned_curriculum(db, curriculum_id, user)
    job = vexport.get_job(curriculum_id)
    if not job or not job.ready or not job.path or not job.path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No finished video export ready to download",
        )
    path = job.path
    slug = _safe_name(cur.title)
    vexport.mark_downloaded(curriculum_id)
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{slug}.mp4",
        headers={"Content-Disposition": f'attachment; filename="{slug}.mp4"'},
        background=BackgroundTask(lambda: vexport.cleanup_dir(path)),
    )
