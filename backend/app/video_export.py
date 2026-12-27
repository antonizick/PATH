"""Curriculum-wide "Export Video" — Phase 5 of docs/history/LESSON_MEDIA_PLAN.md.

Renders every lesson's already-built narrated deck to a temporary MP4
(Playwright screenshots each slide, ffmpeg holds each frame for its slide's
narration and muxes the audio in), then concatenates every lesson in course
order into one downloadable file — "convert the series of slideshow
presentations into a video," per the original request.

Deliberately NOT a persisted `LessonAsset`: a 40-lesson course is ~600 MB of
video (docs/history/LESSON_MEDIA_PLAN §4), and Nick asked for the exported file to never
sit around waiting to be downloaded twice — rebuilding costs a few minutes,
disk is the scarcer resource. Every intermediate (per-lesson mp4, frame PNGs)
is deleted as soon as it's folded into the next stage, the combined file lives
in the OS temp dir (never under MEDIA_ROOT, so it is never reachable through
the `/media` static mount), and the download route deletes it via a
BackgroundTask the instant the response finishes sending. `sweep_stale()` is
the safety net for the two cases that route can't cover: a process restart
mid-render (the in-memory job registry does not survive it) and a finished
export nobody ever came back to collect.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from sqlmodel import Session, select

from .deck_build import _BUILD_SEM, asset_dir
from .models import AssetKind, AssetStatus, Lesson, LessonAsset

log = logging.getLogger(__name__)

__all__ = [
    "start",
    "run_export",
    "read_status",
    "is_running",
    "cancel",
    "get_job",
    "mark_downloaded",
    "cleanup_dir",
    "sweep_stale",
]

# OS temp, not MEDIA_ROOT: this file must never be reachable via the `/media`
# static mount, and "not persistent on the server" is the whole point.
EXPORTS_DIR = Path(tempfile.gettempdir()) / "path_video_exports"

# Safety ceiling for _wait_for_slide_settle, not the normal-case wait: a fixed
# delay was tried first and was wrong on any slide whose entrance animation
# runs longer than it — a 6-card slide at "slow" speed needs card duration
# (1.92s) + 5 stagger delays (1.2s) ≈ 3.1s, and even "default" speed's 1.2s +
# 0.75s stagger exceeds a 700ms guess. The real wait is computed from the
# deck's own animations (see _wait_for_slide_settle); this only bounds how
# long a single slide can stall the render if something never reports as
# finished.
_MAX_SETTLE_MS = 4000

# Waits for every WAAPI Animation the just-revealed slide started (cards,
# list items, images — anything the deck's own `.animating` class triggers)
# to actually reach 'finished', instead of guessing a fixed delay. Two rAFs
# first: an animation started this same tick isn't in getAnimations() yet.
_SETTLE_JS = """
async (maxWaitMs) => {
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const settle = Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {})));
  const timeout = new Promise((r) => setTimeout(r, maxWaitMs));
  await Promise.race([settle, timeout]);
}
"""

# A ready export nobody downloaded, or a directory orphaned by a restart, is
# reclaimed after this long.
_STALE_AFTER_S = 3600

# How long a slide with no narration stays on screen in an exported video.
_SILENT_HOLD_S = 4


@dataclass
class VideoExportJob:
    curriculum_id: int
    running: bool = True
    ready: bool = False
    total: int = 0
    done: int = 0
    current_lesson: Optional[str] = None
    current_stage: Optional[str] = None
    elapsed_s: float = 0.0
    avg_s_per_lesson: Optional[float] = None
    ready_at: Optional[float] = None
    error: Optional[str] = None
    workdir: Optional[Path] = None  # protects the dir from sweep_stale while live
    path: Optional[Path] = None  # final combined mp4, set once ready
    bytes: int = 0


_jobs: dict[int, VideoExportJob] = {}
_lock = threading.Lock()
_cancel: set[int] = set()


def get_job(curriculum_id: int) -> Optional[VideoExportJob]:
    with _lock:
        return _jobs.get(curriculum_id)


def is_running(curriculum_id: int) -> bool:
    with _lock:
        job = _jobs.get(curriculum_id)
        return bool(job and job.running)


def cancel(curriculum_id: int) -> None:
    with _lock:
        _cancel.add(curriculum_id)


def read_status(curriculum_id: int) -> dict[str, Any]:
    job = get_job(curriculum_id)
    if not job:
        return {
            "curriculum_id": curriculum_id,
            "running": False,
            "ready": False,
            "total": 0,
            "done": 0,
            "current_lesson": None,
            "current_stage": None,
            "elapsed_s": 0.0,
            "eta_s": None,
            "bytes": 0,
            "error": None,
        }
    eta = None
    if job.avg_s_per_lesson and job.total > job.done:
        eta = round(job.avg_s_per_lesson * (job.total - job.done), 1)
    return {
        "curriculum_id": curriculum_id,
        "running": job.running,
        "ready": job.ready,
        "total": job.total,
        "done": job.done,
        "current_lesson": job.current_lesson,
        "current_stage": job.current_stage,
        "elapsed_s": round(job.elapsed_s, 1),
        "eta_s": eta,
        "bytes": job.bytes,
        "error": job.error,
    }


def mark_downloaded(curriculum_id: int) -> None:
    """Drop the job's bookkeeping. The file itself is removed by the download
    route's BackgroundTask, once the response has actually finished sending."""
    with _lock:
        _jobs.pop(curriculum_id, None)


def cleanup_dir(path: Path) -> None:
    shutil.rmtree(path.parent, ignore_errors=True)


def sweep_stale(max_age_s: float = _STALE_AFTER_S) -> int:
    """Reclaim export directories nothing will ever collect. Returns count.

    Two sources: a ready export the student never downloaded (evicted from
    `_jobs` here too, so a very late download 404s instead of serving a file
    already treated as gone), and a leftover directory from a process that
    died mid-render — the in-memory registry does not survive a restart, so
    those dirs have no job at all by the time this runs again.
    """
    now = time.time()
    removed = 0
    with _lock:
        for cid, job in list(_jobs.items()):
            if job.ready and job.ready_at and now - job.ready_at > max_age_s:
                if job.path:
                    shutil.rmtree(job.path.parent, ignore_errors=True)
                _jobs.pop(cid, None)
                removed += 1
        live_dirs = {job.workdir for job in _jobs.values() if job.workdir}

    if not EXPORTS_DIR.is_dir():
        return removed
    for d in EXPORTS_DIR.iterdir():
        if not d.is_dir() or d in live_dirs:
            continue
        if now - d.stat().st_mtime > max_age_s:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


def _candidate_lessons(
    db: Session, curriculum_id: int, lesson_ids: Optional[list[int]] = None
) -> list[tuple[LessonAsset, Lesson]]:
    rows = db.exec(
        select(LessonAsset, Lesson)
        .join(Lesson, Lesson.id == LessonAsset.lesson_id)  # type: ignore[arg-type]
        .where(LessonAsset.curriculum_id == curriculum_id, LessonAsset.kind == AssetKind.slides)
    ).all()
    # Stale decks still play — merely older than the lesson, not broken — same
    # rule the ZIP export uses (routers/exports.py `_ready_assets`).
    matched = [
        (a, x) for a, x in rows if a.status in (AssetStatus.ready, AssetStatus.stale) and a.path
    ]
    # Selected on the Presentations tile -> only those lessons, same convention
    # as MediaBuildRequest.lesson_ids (deck_build.run_media_build).
    if lesson_ids:
        wanted = set(lesson_ids)
        matched = [(a, x) for a, x in matched if x.id in wanted]
    return sorted(matched, key=lambda r: (r[1].module_idx, r[1].lesson_idx))


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode:
        # The exit status alone ("status 8") hid the real cause; keep ffmpeg's own last lines.
        tail = proc.stderr.decode(errors="replace").strip().splitlines()[-3:]
        raise RuntimeError(f"{cmd[0]} failed (exit {proc.returncode}): {' / '.join(tail)}")


@lru_cache(maxsize=1)
def _vfr_flag() -> str:
    """ffmpeg 5.1 added -fps_mode and 9.x removed -vsync, while Ubuntu 22.04
    still ships 4.4: use whichever this ffmpeg knows."""
    help_text = subprocess.run(
        ["ffmpeg", "-hide_banner", "-h", "full"], capture_output=True, text=True
    ).stdout
    return "-fps_mode" if "-fps_mode" in help_text else "-vsync"


def _render_one_lesson(browser: Any, deck_dir: Path, out_path: Path) -> None:
    """Screenshot every content slide (skip the renderer's own intro slide at
    index 0 — navigation help, never part of the taught material) and mux
    them against the narration audio that's already on disk."""
    meta_path = deck_dir / "audio" / "audio_meta.json"
    if not meta_path.is_file():
        raise RuntimeError(f"{deck_dir.name}: no narration manifest — rebuild the presentation")
    segments = [s for s in json.loads(meta_path.read_text())["segments"] if s["id"] != "slide.01"]

    with tempfile.TemporaryDirectory() as td:
        frames_dir = Path(td)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        try:
            page.goto((deck_dir / "index.html").resolve().as_uri())
            sections = page.locator("section.slide")
            count = sections.count()
            frame_paths: list[Path] = []
            for i in range(1, count):
                sections.nth(i).scroll_into_view_if_needed()
                page.evaluate(_SETTLE_JS, _MAX_SETTLE_MS)
                frame = frames_dir / f"frame_{i:03d}.png"
                sections.nth(i).screenshot(path=str(frame))
                frame_paths.append(frame)
        finally:
            page.close()

        # Frame i is slide.{i+2}: slide.01 is the intro, skipped above. A slide
        # whose narration was empty has no segment (tts skips it), so it is held
        # in silence instead of failing the export; a segment with no slide still
        # means the deck and its audio are from different builds.
        by_id = {s["id"]: s for s in segments}
        ids = [f"slide.{i + 2:02d}" for i in range(len(frame_paths))]
        if not frame_paths or set(by_id) - set(ids):
            raise RuntimeError(
                f"{deck_dir.name}: {len(frame_paths)} slides but {len(segments)} narration "
                "segments — rebuild the presentation before exporting video."
            )
        silence = None
        if len(by_id) < len(ids):
            log.warning(
                "%s: %d slide(s) without narration held for %ss of silence",
                deck_dir.name,
                len(ids) - len(by_id),
                _SILENT_HOLD_S,
            )
            first = deck_dir / "audio" / (segments[0]["id"] + ".mp3") if segments else None
            silence = _silent_mp3(first, frames_dir / "silence.mp3")
        audio = [
            (deck_dir / "audio" / (i + ".mp3")).resolve() if i in by_id else silence for i in ids
        ]
        durations = [by_id[i]["duration_s"] if i in by_id else _mp3_duration(silence) for i in ids]

        frames_list = frames_dir / "frames.txt"
        lines = []
        for frame, duration in zip(frame_paths, durations):
            lines.append(f"file '{frame.name}'\n")
            lines.append(f"duration {duration}\n")
        # ffmpeg's concat demuxer ignores the final `duration` line unless the
        # file is listed once more after it — a documented workaround, not a bug.
        lines.append(f"file '{frame_paths[-1].name}'\n")
        frames_list.write_text("".join(lines), encoding="utf-8")

        audio_list = frames_dir / "audio.txt"
        audio_list.write_text("".join(f"file '{a}'\n" for a in audio), encoding="utf-8")

        _encode_stills(frames_list, audio_list, out_path)


def _mp3_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return float(out.strip())


def _silent_mp3(like: Optional[Path], out: Path) -> Path:
    """_SILENT_HOLD_S of silence in the narration's own sample rate and channel
    layout, so the concat demuxer can join it to the real segments."""
    rate, layout = 22050, "mono"  # Piper's output, when there is no segment to copy
    if like is not None and like.is_file():
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=sample_rate,channels", "-of", "json", str(like)],
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        stream = json.loads(probe.stdout)["streams"][0]
        rate = int(stream["sample_rate"])
        layout = "stereo" if int(stream["channels"]) == 2 else "mono"
    _run(
        ["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", f"anullsrc=r={rate}:cl={layout}",
         "-t", str(_SILENT_HOLD_S), "-c:a", "libmp3lame", "-b:a", "64k", str(out)]
    )  # fmt: skip
    return out.resolve()


def _encode_stills(frames_list: Path, audio_list: Path, out_path: Path) -> None:
    """Hold each listed frame for its duration and mux the listed audio under it."""
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(frames_list),
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(audio_list),
            _vfr_flag(),
            "vfr",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-tune",
            "stillimage",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(out_path),
        ]
    )


def _concat_parts(parts: list[Path], out_path: Path) -> None:
    """Join same-codec lesson videos into one course video — `-c copy`, no re-encode."""
    fd, list_name = tempfile.mkstemp(suffix=".txt")
    list_path = Path(list_name)
    try:
        with open(fd, "w", encoding="utf-8") as f:
            for p in parts:
                f.write(f"file '{p.resolve()}'\n")
        _run(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-c",
                "copy",
                str(out_path),
            ]
        )
    finally:
        list_path.unlink(missing_ok=True)


def start(curriculum_id: int) -> VideoExportJob:
    with _lock:
        job = VideoExportJob(curriculum_id=curriculum_id)
        _jobs[curriculum_id] = job
        _cancel.discard(curriculum_id)
        return job


def run_export(curriculum_id: int, user_id: int, lesson_ids: Optional[list[int]] = None) -> None:
    """Background worker: render + concatenate. Owns its own DB session."""
    from .database import engine  # local import: engine setup must not run at import time

    job = get_job(curriculum_id) or start(curriculum_id)
    t0 = time.monotonic()

    with Session(engine) as db:
        lessons = _candidate_lessons(db, curriculum_id, lesson_ids)

    if not lessons:
        with _lock:
            job.error = (
                "No presentations built for this curriculum yet — build slides first."
                if not lesson_ids
                else "None of the selected presentations are built yet — build them first."
            )
            job.running = False
        return

    with _lock:
        job.total = len(lessons)

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=f"{curriculum_id}_", dir=EXPORTS_DIR))
    with _lock:
        job.workdir = workdir  # protects this dir from sweep_stale from now on

    part_paths: list[Path] = []
    try:
        with _BUILD_SEM:  # shared with slide builds — both want the CPU, not concurrently
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    for i, (asset, lesson) in enumerate(lessons):
                        with _lock:
                            if curriculum_id in _cancel:
                                break
                            job.current_lesson = lesson.title
                            job.current_stage = "Capturing slides"

                        part = workdir / f"part_{i:03d}.mp4"
                        _render_one_lesson(browser, asset_dir(asset), part)
                        part_paths.append(part)

                        elapsed = time.monotonic() - t0
                        with _lock:
                            job.done = i + 1
                            job.elapsed_s = elapsed
                            job.avg_s_per_lesson = elapsed / job.done
                finally:
                    browser.close()

        with _lock:
            cancelled = curriculum_id in _cancel
        if cancelled:
            raise RuntimeError("Cancelled")
        if not part_paths:
            raise RuntimeError("Cancelled before any lesson finished")

        with _lock:
            job.current_stage = "Combining into one video"
        final_path = workdir / "course.mp4"
        _concat_parts(part_paths, final_path)
        for p in part_paths:
            p.unlink(missing_ok=True)

        with _lock:
            job.path = final_path
            job.bytes = final_path.stat().st_size
            job.ready = True
            job.ready_at = time.time()
            job.current_stage = "Ready"
    except Exception as exc:  # noqa: BLE001 — recorded on the job, never silent
        log.error("Video export failed for curriculum %d: %s", curriculum_id, exc)
        shutil.rmtree(workdir, ignore_errors=True)
        with _lock:
            job.error = str(exc)[:2000]
    finally:
        with _lock:
            job.running = False
            job.current_lesson = None
            _cancel.discard(curriculum_id)
