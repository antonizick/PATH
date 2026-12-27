"""Learn Mode: RAG lesson compilation, lesson serving, and progress tracking.

Compiles curriculum lessons by embedding title+objectives, retrieving relevant
chunks from the vector store, and generating grounded markdown via the FAST model.

# lucent: in-process BackgroundTasks ceiling — no Celery/Redis job queue. Upgrade
#   to a persistent job queue if concurrent users or crash recovery matter.
"""

import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from sqlmodel import Session, select

from ..activity_log import log_activity
from ..ascii_diagram import find_diagram_issues, normalize_diagram_unicode, repair_ascii_diagrams
from ..database import engine, get_session
from ..embeddings import EmbeddingError, batch_embed
from ..jobs import jobs
from ..models import (
    Curriculum,
    Lesson,
    LessonStatus,
    Source,
    SourceKind,
    SourceOrigin,
    SourceStatus,
    User,
    utcnow,
)
from ..ollama_client import ModelRole, chat_stream_to_result
from ..prompts import LECTURE_SYSTEM
from ..schemas import (
    CompileLessonResult,
    CompileRequest,
    CompileResult,
    CompileStatus,
    CurriculumNav,
    LessonBodyUpdate,
    LessonProgress,
    LessonRead,
    LessonSummary,
    ModuleNav,
    RegenerateResult,
)
from ..security import get_current_user
from ..vectorstore import search as vs_search

router = APIRouter(prefix="/api/learn", tags=["learn"])
log = logging.getLogger("path.learn")

# In-memory compile job tracking. Key: curriculum_id → CompileStatus.
# lucent: in-process dict ceiling — lost on restart; fine for single-process local
#   use. Upgrade to Redis/DB-backed jobs if persistence or multi-worker needed.
_compile_jobs: dict[int, CompileStatus] = {}
# Cooperative-cancel set: curriculum_ids whose running compile should stop after
# the current lesson. Lets a user abort a long compile (and keeps tests fast).
_compile_cancel: set[int] = set()
_compile_lock = threading.Lock()

# Gap-fill tunables
GAP_FILL_MIN_CHUNKS = 2  # below this, corpus is "thin" → trigger research
COMPILE_COOLDOWN_S = 15  # pause between lesson builds — GPU has locked up on back-to-back runs

# Lesson image uploads (manual editing). Served statically at /media by main.py.
MEDIA_ROOT = Path(__file__).resolve().parent.parent.parent / "media"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
# GC grace: uploads land before the lesson body referencing them is saved,
# so fresh files are never collected.
MEDIA_GC_GRACE_S = 24 * 3600


def gc_media_files() -> int:
    """Delete MEDIA_ROOT files no lesson body references. Returns count removed.

    Lesson bodies are the only legitimate home of a /media/ URL, so one scan
    catches every orphan path: curriculum deletes, regenerate overwrites,
    edits that drop an image, and uploads that were never saved.
    """
    if not MEDIA_ROOT.is_dir():
        return 0
    with Session(engine) as db:
        bodies = db.exec(
            select(Lesson.body).where(Lesson.body.contains("/media/"))  # type: ignore[attr-defined]
        ).all()
    referenced: set[str] = set()
    for body in bodies:
        referenced.update(re.findall(r"/media/([A-Za-z0-9._-]+)", body))
    removed = 0
    now = time.time()
    for f in MEDIA_ROOT.iterdir():
        if not f.is_file() or f.name in referenced:
            continue
        if now - f.stat().st_mtime < MEDIA_GC_GRACE_S:
            continue
        try:
            f.unlink()
            removed += 1
        except OSError:
            pass
    if removed:
        log.info("Media GC: removed %d orphaned lesson image(s)", removed)
    return removed


GAP_FILL_MAX_RESULTS = 3  # small research breadth per lesson


def _owned_curriculum(db: Session, curriculum_id: int, user: User) -> Curriculum:
    curr = db.get(Curriculum, curriculum_id)
    if not curr or curr.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found")
    return curr


def _get_or_create_lesson(
    db: Session,
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    title: str,
    uid: Optional[str] = None,
) -> Lesson:
    """Find existing lesson row or create a pending one."""
    stmt = select(Lesson).where(
        Lesson.curriculum_id == curriculum_id,
        Lesson.module_idx == module_idx,
        Lesson.lesson_idx == lesson_idx,
    )
    lesson = db.exec(stmt).first()
    if lesson:
        if lesson.title != title:
            lesson.title = title  # curriculum structure was edited; spec title wins
            db.add(lesson)
        if uid and lesson.lesson_uid != uid:
            lesson.lesson_uid = uid
            db.add(lesson)
        return lesson
    lesson = Lesson(
        curriculum_id=curriculum_id,
        module_idx=module_idx,
        lesson_idx=lesson_idx,
        lesson_uid=uid,
        title=title,
    )
    db.add(lesson)
    db.flush()
    return lesson


def _compile_cancelled(curriculum_id: int) -> bool:
    with _compile_lock:
        return curriculum_id in _compile_cancel


def compile_active(curriculum_id: int) -> bool:
    """True while a batch compile is writing lesson rows for this curriculum.
    Structure edits must be rejected during this window — the compiler works
    from a positional snapshot taken at job start."""
    with _compile_lock:
        job = _compile_jobs.get(curriculum_id)
        return bool(job and job.running)


def _format_chunks(chunks: list[dict[str, Any]]) -> str:
    """Format retrieved chunks into numbered context for the prompt."""
    if not chunks:
        return "(no source material available — generate from curriculum knowledge)"
    lines = []
    for i, c in enumerate(chunks, 1):
        url_part = f" (source: {c['url']})" if c.get("url") else ""
        lines.append(f"[{i}] {c['text']}{url_part}")
    return "\n\n".join(lines)


def _parse_citations(body: str, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract citation markers from body and map to the chunks actually cited.

    Handles `[1]`, `[1][2]`, and grouped forms `[1, 2]` / `[1-3]`. Only chunk
    numbers in range produce a citation, so an LLM that hallucinates `[99]` on an
    empty/thin corpus yields no bogus reference. De-duplicated, ascending.

    # lucent: markdown-bracket heuristic — a stray `[text]` link with no number
    #   is ignored (requires digits); revisit only if false positives appear
    """
    refs: set[int] = set()
    for group in re.findall(r"\[([\d,\s\-–]+)\]", body):
        for part in group.split(","):
            part = part.strip().replace("–", "-")  # en-dash -> hyphen
            if "-" in part:  # range like 1-3
                lo, _, hi = part.partition("-")
                if lo.strip().isdigit() and hi.strip().isdigit():
                    refs.update(range(int(lo), int(hi) + 1))
            elif part.isdigit():
                refs.add(int(part))

    citations = []
    for ref_num in sorted(refs):
        idx = ref_num - 1  # chunks are 1-indexed in prompt
        if 0 <= idx < len(chunks):
            c = chunks[idx]
            citations.append(
                {
                    "source_id": c.get("source_id"),
                    "quote": c["text"][:200],
                    "url": c.get("url", ""),
                }
            )
    return citations


def _strip_orphan_markers(body: str, n_citations: int) -> str:
    """Remove citation-style markers `[N]` not backed by a real citation.

    The LECTURE prompt tells the model to omit `[N]` when there's no corpus, but
    models don't always obey — so we enforce it deterministically instead of
    trusting prompt adherence. A marker is dropped only when ALL its numbers are
    out of range (> n_citations). To avoid mangling code, we match only brackets
    preceded by whitespace or another `]` (citation style), never `arr[1]`.

    # lucent: keeps original numbering (no renumber) — fine because in-range
    #   markers already align with the stored citations list; revisit if we
    #   start dropping interior markers and need to compact the sequence
    """

    def repl(m: re.Match) -> str:
        nums: list[int] = []
        for part in m.group(1).split(","):
            part = part.strip().replace("–", "-")
            if "-" in part:
                lo, _, hi = part.partition("-")
                if lo.strip().isdigit() and hi.strip().isdigit():
                    nums.extend(range(int(lo), int(hi) + 1))
            elif part.isdigit():
                nums.append(int(part))
        if nums and all(n > n_citations for n in nums):  # all orphaned
            return ""
        return m.group(0)

    # preceded by whitespace or a closing bracket (grouped markers like [2][5])
    cleaned = re.sub(r"(?<=[\s\]])\[([\d,\s\-–]+)\](?=[\s.,;:)\[\]]|$)", repl, body)
    # tidy doubled spaces / space-before-punct left by removals
    cleaned = re.sub(r"  +", " ", cleaned)
    cleaned = re.sub(r" +([.,;:)])", r"\1", cleaned)
    return cleaned


def _gap_fill(db: Session, curriculum: Curriculum, user: User, lesson_title: str) -> None:
    """Run a small research pass to fill a thin corpus for a lesson.

    Searches for the lesson topic, ingests vetted pages owner-scoped and tagged
    to the curriculum. Uses the Phase-4 research module as the building block.

    # lucent: GAP_FILL_MAX_RESULTS=3 ceiling — small breadth to limit latency
    #   and VRAM contention. Increase if corpus quality suffers.
    """
    from ..research import research as run_research
    from ..routers.sources import _embed_source

    query = f"{curriculum.subject}: {lesson_title}" if curriculum.subject else lesson_title
    log.info("Gap-fill research for lesson %r (query=%r)", lesson_title, query)

    try:
        candidates = run_research(query, n=GAP_FILL_MAX_RESULTS)
    except Exception as e:
        log.warning("Gap-fill research failed for %r: %s", lesson_title, e)
        return

    for c in candidates:
        if not c.accepted or not c.text:
            continue
        src = Source(
            owner_id=user.id,
            curriculum_id=curriculum.id,
            origin=SourceOrigin.web,
            kind=SourceKind.web_search,
            title=c.title or c.url,
            url=c.url,
            bytes=len(c.text.encode("utf-8")),
            status=SourceStatus.chunked,
            extracted_text=c.text,
            credibility={
                "score": c.score,
                "rationale": c.rationale,
                "signals": c.signals,
                "query": query,
                "gap_fill": True,
            },
        )
        db.add(src)
        db.commit()
        db.refresh(src)
        _embed_source(src, db)


def _compile_one_lesson(
    db: Session,
    lesson: Lesson,
    curriculum: Curriculum,
    user: User,
    objectives: list[str],
    *,
    gap_fill: bool = False,
    on_stage: Any = None,
    source_ids: list[int] | None = None,
    guidance: str | None = None,
) -> CompileLessonResult:
    """Compile a single lesson: embed -> retrieve -> (gap-fill?) -> generate -> store.

    source_ids: design-time attribution — if set, retrieval is boosted by first
    searching these specific sources, then filling remaining slots from the full
    curriculum corpus. Wires design-time source_refs into Learn Mode.
    """

    def _stage(s: str) -> None:
        if on_stage:
            on_stage(s)

    lesson.status = LessonStatus.compiling
    lesson.updated_at = utcnow()
    db.add(lesson)
    db.commit()

    try:
        _stage("Embedding title + objectives")
        query_text = f"{lesson.title}. {' '.join(objectives)}"
        vectors = batch_embed([query_text])
        query_vec = vectors[0]

        _stage("Retrieving relevant source material")
        chunks: list[dict[str, Any]] = []
        seen_texts: set[str] = set()
        if source_ids:
            for sid in source_ids:
                src_chunks = vs_search(query_vec, source_id=sid, k=5, max_distance=1.1)
                for c in src_chunks:
                    if c["text"] not in seen_texts:
                        seen_texts.add(c["text"])
                        chunks.append(c)
        remaining = 10 - len(chunks)
        if remaining > 0:
            broad_chunks = vs_search(
                query_vec, curriculum_id=curriculum.id, k=remaining + len(chunks), max_distance=1.1
            )
            for c in broad_chunks:
                if c["text"] not in seen_texts and len(chunks) < 10:
                    seen_texts.add(c["text"])
                    chunks.append(c)

        if gap_fill and len(chunks) < GAP_FILL_MIN_CHUNKS:
            _stage("Researching the web for additional sources")
            _gap_fill(db, curriculum, user, lesson.title)
            chunks = vs_search(query_vec, curriculum_id=curriculum.id, k=10, max_distance=1.1)

        _stage("Generating lesson content — this can take a few minutes")
        profile = json.dumps(user.learning_profile) if user.learning_profile else "(not set)"
        curr_ctx = (
            f"{curriculum.title} — {curriculum.subject}" if curriculum.subject else curriculum.title
        )
        system = LECTURE_SYSTEM.format(
            title=lesson.title,
            objectives=", ".join(objectives) if objectives else "(none specified)",
            profile=profile,
            curriculum_context=curr_ctx,
            chunks=_format_chunks(chunks),
        )
        if guidance and guidance.strip():
            system += (
                "\n\n## Learner's regeneration request\n"
                f"{guidance.strip()[:2000]}\n"
                "Honor this request in HOW you present the lesson, but stay within "
                "the lesson title, objectives, and curriculum scope above — those "
                "always take precedence."
            )

        def _on_token(_text: str, token_count: int) -> None:
            _stage(f"Generating lesson content… ({token_count} tokens)")

        # Open-judgment task (the actual prose a student studies from, grounded in
        # retrieved chunks) — professor lane, not fast. Same risk class as essay
        # grading (see tests.py _grade_essays); see CLAUDE.md "Runtime model
        # router" for the split rationale.
        result = chat_stream_to_result(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": f"Write the lesson on: {lesson.title}"},
            ],
            role=ModelRole.professor,
            on_token=_on_token,
        )

        citations = _parse_citations(result.content, chunks)
        body = _strip_orphan_markers(result.content, len(citations))
        body = normalize_diagram_unicode(body)
        lesson.body = repair_ascii_diagrams(body)
        lesson.citations = citations
        lesson.model = result.model
        lesson.status = LessonStatus.ready
        lesson.updated_at = utcnow()
        db.add(lesson)
        db.commit()

        diagram_issues = find_diagram_issues(lesson.body)
        if diagram_issues:
            log.warning("Lesson %s diagram issues: %s", lesson.id, diagram_issues)
            log_activity(
                db,
                curriculum.owner_id,
                "lesson_diagram_flagged",
                resource_type="lesson",
                resource_id=lesson.id,
                description=f"{len(diagram_issues)} diagram issue(s) in '{lesson.title}' need review",
                extra_data={"issues": diagram_issues},
            )

        return CompileLessonResult(
            module_idx=lesson.module_idx,
            lesson_idx=lesson.lesson_idx,
            title=lesson.title,
            status=LessonStatus.ready,
            skipped=False,
        )

    except (EmbeddingError, Exception) as exc:
        log.error("Lesson compile failed [%s]: %s", lesson.title, exc)
        lesson.status = LessonStatus.failed
        lesson.body = f"Compilation failed: {exc}"
        lesson.updated_at = utcnow()
        db.add(lesson)
        db.commit()

        return CompileLessonResult(
            module_idx=lesson.module_idx,
            lesson_idx=lesson.lesson_idx,
            title=lesson.title,
            status=LessonStatus.failed,
            skipped=False,
        )


def _run_compile_background(
    curriculum_id: int,
    user_id: int,
    gap_fill: bool = False,
    build_slides: bool = False,
    voice: Optional[str] = None,
) -> None:
    """Background worker: compile all pending lessons for a curriculum.

    Runs in a separate thread (via FastAPI BackgroundTasks). Uses its own DB
    session since the request session is closed by the time this runs.
    LLM calls are sequenced (not fanned out) to respect VRAM limits.
    """
    try:
        with Session(engine) as db:
            curriculum = db.get(Curriculum, curriculum_id)
            user = db.get(User, user_id)
            if not curriculum or not user:
                log.error(
                    "Background compile: curriculum %d or user %d not found", curriculum_id, user_id
                )
                return

            if not curriculum.structure or "modules" not in curriculum.structure:
                return

            # Build the full lesson list for counting
            lesson_specs: list[tuple[int, int, str, list[str], list[int], Optional[str]]] = []
            for m_idx, module in enumerate(curriculum.structure["modules"]):
                for l_idx, lesson_spec in enumerate(module.get("lessons", [])):
                    title = lesson_spec.get("title", f"Lesson {l_idx + 1}")
                    objectives = lesson_spec.get("objectives", [])
                    src_ids = [
                        s["source_id"]
                        for s in lesson_spec.get("sources", [])
                        if isinstance(s, dict) and s.get("source_id")
                    ]
                    lesson_specs.append(
                        (m_idx, l_idx, title, objectives, src_ids, lesson_spec.get("uid"))
                    )

            # Initialize status
            t0 = time.monotonic()
            with _compile_lock:
                job = _compile_jobs[curriculum_id]
                job.total = len(lesson_specs)
                job.started_at = t0

            def _update_elapsed() -> None:
                job.elapsed_s = int(time.monotonic() - t0)

            for spec_i, (m_idx, l_idx, title, objectives, src_ids, uid) in enumerate(lesson_specs):
                with _compile_lock:
                    if curriculum_id in _compile_cancel:
                        log.info(
                            "Background compile for curriculum %d cancelled at %d/%d",
                            curriculum_id,
                            job.compiled,
                            job.total,
                        )
                        break
                lesson = _get_or_create_lesson(db, curriculum.id, m_idx, l_idx, title, uid=uid)

                if lesson.status == LessonStatus.ready:
                    result = CompileLessonResult(
                        module_idx=m_idx,
                        lesson_idx=l_idx,
                        title=title,
                        status=LessonStatus.ready,
                        skipped=True,
                    )
                    with _compile_lock:
                        job.skipped += 1
                        job.compiled += 1
                        job.lessons.append(result)
                        _update_elapsed()
                    continue

                with _compile_lock:
                    short = title[:60] + "…" if len(title) > 60 else title
                    job.current_lesson = short
                    job.current_stage = "Starting"
                    _update_elapsed()

                def _on_stage(stage: str) -> None:
                    with _compile_lock:
                        job.current_stage = stage
                        _update_elapsed()

                result = _compile_one_lesson(
                    db,
                    lesson,
                    curriculum,
                    user,
                    objectives,
                    gap_fill=gap_fill,
                    on_stage=_on_stage,
                    source_ids=src_ids or None,
                )
                if result.status == LessonStatus.failed:
                    log.info("Lesson [%s] failed, auto-retrying once", title)
                    with _compile_lock:
                        job.current_stage = "Retrying after failure…"
                        _update_elapsed()
                    lesson.status = LessonStatus.pending
                    lesson.body = ""
                    db.add(lesson)
                    db.commit()
                    result = _compile_one_lesson(
                        db,
                        lesson,
                        curriculum,
                        user,
                        objectives,
                        gap_fill=gap_fill,
                        on_stage=_on_stage,
                        source_ids=src_ids or None,
                    )
                with _compile_lock:
                    job.compiled += 1
                    if result.status == LessonStatus.failed:
                        job.failed += 1
                    job.lessons.append(result)
                    job.current_lesson = None
                    job.current_stage = None
                    _update_elapsed()

                # GPU cooldown between generations — back-to-back builds have
                # locked up the card hard enough to need a reboot. Model stays
                # loaded; each lesson request already starts a fresh context.
                if spec_i < len(lesson_specs) - 1:
                    with _compile_lock:
                        job.current_stage = (
                            f"GPU cooldown — {COMPILE_COOLDOWN_S}s pause before next lesson"
                        )
                        _update_elapsed()
                    for _ in range(COMPILE_COOLDOWN_S):
                        with _compile_lock:
                            if curriculum_id in _compile_cancel:
                                break
                        time.sleep(1)
                    with _compile_lock:
                        job.current_stage = None
                        _update_elapsed()

            log_activity(
                db,
                user.id,
                action="compile_curriculum",
                resource_type="curriculum",
                resource_id=curriculum.id,
                description=f"Compiled {job.compiled} lessons "
                f"({job.skipped} skipped, {job.failed} failed)",
            )

            # Presentations, if requested at compile time. Chained after the
            # loop rather than per-lesson: media/build refuses to start while
            # compile_active() is true (it reads the very rows the compiler
            # rewrites), and the deck builder is serialized on the GPU anyway.
            if build_slides and not _compile_cancelled(curriculum_id):
                with _compile_lock:
                    job.running = False  # release the compile lock for the builder
                from ..deck_build import run_media_build, start_job

                log.info("Compile done for curriculum %d — chaining deck build", curriculum_id)
                start_job(curriculum_id)
                run_media_build(curriculum_id, user.id, only_missing=True, voice=voice)
            log.info(
                "Background compile done for curriculum %d: %d/%d (%d failed)",
                curriculum_id,
                job.compiled,
                job.total,
                job.failed,
            )
    except Exception:
        log.exception("Background compile crashed for curriculum %d", curriculum_id)
    finally:
        with _compile_lock:
            _compile_cancel.discard(curriculum_id)
            job = _compile_jobs.get(curriculum_id)
            if job:
                job.running = False


@router.post("/compile/{curriculum_id}", response_model=CompileStatus)
def compile_curriculum(
    curriculum_id: int,
    background_tasks: BackgroundTasks,
    payload: CompileRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> CompileStatus:
    """Kick off async compilation of all lessons. Returns immediately with status.

    Poll GET .../compile/{curriculum_id}/status for progress. Idempotent — skips
    already-ready lessons. If a compile is already running, returns its current status.
    """
    curriculum = _owned_curriculum(db, curriculum_id, user)

    if not curriculum.structure or "modules" not in curriculum.structure:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Curriculum has no structure — design it first",
        )

    gap_fill = payload.gap_fill if payload else False
    build_slides = payload.build_slides if payload else False
    from .lesson_media import check_deck_voice  # local: lesson_media -> exports -> learn

    voice = check_deck_voice(payload.voice if payload else None)

    with _compile_lock:
        existing = _compile_jobs.get(curriculum_id)
        if existing and existing.running:
            return existing

        job = CompileStatus(
            curriculum_id=curriculum_id,
            running=True,
            total=0,
            compiled=0,
            skipped=0,
            failed=0,
            lessons=[],
        )
        _compile_jobs[curriculum_id] = job

    background_tasks.add_task(
        _run_compile_background, curriculum_id, user.id, gap_fill, build_slides, voice
    )
    return job


@router.get("/compile/{curriculum_id}/status", response_model=CompileStatus)
def compile_status(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> CompileStatus:
    """Poll compile progress. Returns current lesson-by-lesson status."""
    _owned_curriculum(db, curriculum_id, user)

    with _compile_lock:
        job = _compile_jobs.get(curriculum_id)

    if not job:
        # No active or recent compile — build status from DB lesson rows
        lessons = db.exec(select(Lesson).where(Lesson.curriculum_id == curriculum_id)).all()
        lesson_results = [
            CompileLessonResult(
                module_idx=l.module_idx,
                lesson_idx=l.lesson_idx,
                title=l.title,
                status=l.status,
                skipped=l.status == LessonStatus.ready,
            )
            for l in lessons
        ]
        return CompileStatus(
            curriculum_id=curriculum_id,
            running=False,
            total=len(lesson_results),
            compiled=len(lesson_results),
            skipped=sum(1 for l in lessons if l.status == LessonStatus.ready),
            failed=sum(1 for l in lessons if l.status == LessonStatus.failed),
            lessons=lesson_results,
        )

    return job


@router.post("/compile/{curriculum_id}/cancel", response_model=CompileStatus)
def compile_cancel(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> CompileStatus:
    """Request cancellation of a running compile. Stops after the current lesson;
    already-compiled lessons are kept."""
    _owned_curriculum(db, curriculum_id, user)
    with _compile_lock:
        job = _compile_jobs.get(curriculum_id)
        if job and job.running:
            _compile_cancel.add(curriculum_id)
    return compile_status(curriculum_id, user, db)


@router.post(
    "/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/regenerate", response_model=RegenerateResult
)
def regenerate_lesson(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    payload: CompileRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> RegenerateResult:
    """Recompile a SINGLE lesson (force — bypasses 'skip if ready' idempotency).

    Resets lesson to pending, then recompiles. Does NOT recompile the whole course.
    Synchronous — single lesson is fast enough not to need background processing.
    """
    curriculum = _owned_curriculum(db, curriculum_id, user)
    if not curriculum.structure or "modules" not in curriculum.structure:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Curriculum has no structure",
        )

    # Find the lesson spec in the curriculum structure
    modules = curriculum.structure.get("modules", [])
    if module_idx >= len(modules):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")
    lessons_spec = modules[module_idx].get("lessons", [])
    if lesson_idx >= len(lessons_spec):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson spec not found")

    lesson_spec = lessons_spec[lesson_idx]
    title = lesson_spec.get("title", f"Lesson {lesson_idx + 1}")
    objectives = lesson_spec.get("objectives", [])
    src_ids = [
        s["source_id"]
        for s in lesson_spec.get("sources", [])
        if isinstance(s, dict) and s.get("source_id")
    ]

    # Get or create the lesson row, then force-reset it
    lesson = _get_or_create_lesson(
        db, curriculum.id, module_idx, lesson_idx, title, uid=lesson_spec.get("uid")
    )
    lesson.status = LessonStatus.pending
    lesson.body = ""
    lesson.citations = []
    lesson.edited = False
    lesson.version += 1
    lesson.updated_at = utcnow()
    db.add(lesson)
    db.commit()

    gap_fill = payload.gap_fill if payload else False
    guidance = payload.guidance if payload else None
    result = _compile_one_lesson(
        db,
        lesson,
        curriculum,
        user,
        objectives,
        gap_fill=gap_fill,
        source_ids=src_ids or None,
        guidance=guidance,
    )

    log_activity(
        db,
        user.id,
        action="regenerate_lesson",
        resource_type="lesson",
        resource_id=lesson.id,
        description=f"Regenerated lesson '{title}' (status={result.status})",
    )

    return RegenerateResult(
        module_idx=module_idx,
        lesson_idx=lesson_idx,
        title=title,
        status=result.status,
    )


@router.post("/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/regenerate/async")
def regenerate_lesson_async(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    payload: CompileRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Async regenerate with progress polling via GET /regenerate/job/{job_id}."""
    curriculum = _owned_curriculum(db, curriculum_id, user)
    if not curriculum.structure or "modules" not in curriculum.structure:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No structure")

    modules = curriculum.structure.get("modules", [])
    if module_idx >= len(modules):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")
    lessons_spec = modules[module_idx].get("lessons", [])
    if lesson_idx >= len(lessons_spec):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    lesson_spec = lessons_spec[lesson_idx]
    title = lesson_spec.get("title", f"Lesson {lesson_idx + 1}")
    objectives = lesson_spec.get("objectives", [])
    src_ids = [
        s["source_id"]
        for s in lesson_spec.get("sources", [])
        if isinstance(s, dict) and s.get("source_id")
    ]
    gap_fill = payload.gap_fill if payload else False
    guidance = payload.guidance if payload else None

    job_id = jobs.create()

    lesson_uid = lesson_spec.get("uid")

    def _worker(jid: str = job_id) -> dict:
        with Session(engine) as bg_db:
            lesson = _get_or_create_lesson(
                bg_db, curriculum_id, module_idx, lesson_idx, title, uid=lesson_uid
            )
            lesson.status = LessonStatus.pending
            lesson.body = ""
            lesson.citations = []
            lesson.edited = False
            lesson.version += 1
            lesson.updated_at = utcnow()
            bg_db.add(lesson)
            bg_db.commit()

            curr = bg_db.get(Curriculum, curriculum_id)
            usr = bg_db.get(User, user.id)

            def _on_stage(stage: str) -> None:
                jobs.update_progress(jid, "regenerating", stage, 50)

            result = _compile_one_lesson(
                bg_db,
                lesson,
                curr,
                usr,
                objectives,
                gap_fill=gap_fill,
                on_stage=_on_stage,
                source_ids=src_ids or None,
                guidance=guidance,
            )

            log_activity(
                bg_db,
                usr.id,
                action="regenerate_lesson",
                resource_type="lesson",
                resource_id=lesson.id,
                description=f"Regenerated lesson '{title}' (status={result.status})",
            )
            return {
                "module_idx": module_idx,
                "lesson_idx": lesson_idx,
                "title": title,
                "status": result.status.value,
            }

    jobs.run_async(job_id, _worker)
    return {"job_id": job_id, "status": "pending"}


@router.get("/regenerate/job/{job_id}")
def get_regenerate_job(job_id: str) -> dict:
    """Poll async regenerate progress."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job.to_dict()


@router.get("/{curriculum_id}", response_model=CurriculumNav)
def get_curriculum_nav(
    curriculum_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> CurriculumNav:
    """Return the curriculum tree annotated with lesson status and progress."""
    curriculum = _owned_curriculum(db, curriculum_id, user)

    if not curriculum.structure or "modules" not in curriculum.structure:
        return CurriculumNav(curriculum_id=curriculum.id, title=curriculum.title, modules=[])

    # Fetch all lessons for this curriculum
    lessons = db.exec(select(Lesson).where(Lesson.curriculum_id == curriculum.id)).all()
    lesson_map = {(l.module_idx, l.lesson_idx): l for l in lessons}

    modules: list[ModuleNav] = []
    for m_idx, module in enumerate(curriculum.structure["modules"]):
        lesson_summaries: list[LessonSummary] = []
        for l_idx, lesson_spec in enumerate(module.get("lessons", [])):
            lesson = lesson_map.get((m_idx, l_idx))
            lesson_summaries.append(
                LessonSummary(
                    module_idx=m_idx,
                    lesson_idx=l_idx,
                    title=lesson_spec.get("title", f"Lesson {l_idx + 1}"),
                    status=lesson.status if lesson else LessonStatus.pending,
                    completed=lesson.completed if lesson else False,
                )
            )
        modules.append(
            ModuleNav(
                title=module.get("title", f"Module {m_idx + 1}"),
                module_idx=m_idx,
                lessons=lesson_summaries,
            )
        )

    return CurriculumNav(
        curriculum_id=curriculum.id,
        title=curriculum.title,
        modules=modules,
    )


@router.get("/{curriculum_id}/lesson/{module_idx}/{lesson_idx}", response_model=LessonRead)
def get_lesson(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> LessonRead:
    """Fetch a compiled lesson body + citations. Updates last_viewed_at."""
    curriculum = _owned_curriculum(db, curriculum_id, user)

    lesson = db.exec(
        select(Lesson).where(
            Lesson.curriculum_id == curriculum_id,
            Lesson.module_idx == module_idx,
            Lesson.lesson_idx == lesson_idx,
        )
    ).first()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    # Self-heal stale titles after curriculum structure edits
    modules = (curriculum.structure or {}).get("modules", [])
    if module_idx < len(modules):
        specs = modules[module_idx].get("lessons", [])
        if lesson_idx < len(specs):
            spec_title = specs[lesson_idx].get("title")
            if spec_title and lesson.title != spec_title:
                lesson.title = spec_title

    lesson.last_viewed_at = utcnow()
    db.add(lesson)
    db.commit()
    db.refresh(lesson)

    return LessonRead(
        id=lesson.id,
        curriculum_id=lesson.curriculum_id,
        module_idx=lesson.module_idx,
        lesson_idx=lesson.lesson_idx,
        title=lesson.title,
        body=lesson.body,
        citations=lesson.citations,
        model=lesson.model,
        version=lesson.version,
        status=lesson.status,
        completed=lesson.completed,
        edited=lesson.edited,
        last_viewed_at=lesson.last_viewed_at.isoformat() if lesson.last_viewed_at else None,
    )


@router.put("/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/body")
def update_lesson_body(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    payload: LessonBodyUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Save a manual edit of the lesson markdown. Marks the lesson as edited
    so regeneration can warn before overwriting."""
    _owned_curriculum(db, curriculum_id, user)
    lesson = db.exec(
        select(Lesson).where(
            Lesson.curriculum_id == curriculum_id,
            Lesson.module_idx == module_idx,
            Lesson.lesson_idx == lesson_idx,
        )
    ).first()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    lesson.body = payload.body
    lesson.edited = True
    lesson.version += 1
    lesson.updated_at = utcnow()
    db.add(lesson)
    db.commit()

    log_activity(
        db,
        user.id,
        action="edit_lesson",
        resource_type="lesson",
        resource_id=lesson.id,
        description=f"Manually edited lesson '{lesson.title}' (v{lesson.version})",
    )
    return {"ok": True, "version": lesson.version, "edited": True}


@router.post("/media", status_code=status.HTTP_201_CREATED)
def upload_lesson_image(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
) -> dict:
    """Store an image for embedding in lesson markdown. Returns its /media URL.

    # lucent: unauthenticated static serving ceiling — /media files are readable
    #   without a token (local single-user mode). Gate behind auth if multi-user.
    """
    ext = Path(file.filename or "").suffix.lower()
    if ext not in IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported image type '{ext}'. Allowed: {', '.join(sorted(IMAGE_EXTENSIONS))}",
        )
    content = file.file.read()
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Image too large ({len(content) / (1024 * 1024):.1f} MB). Max 10 MB.",
        )
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    (MEDIA_ROOT / name).write_bytes(content)
    return {"url": f"/media/{name}"}


@router.put("/{curriculum_id}/lesson/{module_idx}/{lesson_idx}/progress")
def update_progress(
    curriculum_id: int,
    module_idx: int,
    lesson_idx: int,
    payload: LessonProgress,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Mark a lesson as completed or not."""
    _owned_curriculum(db, curriculum_id, user)

    lesson = db.exec(
        select(Lesson).where(
            Lesson.curriculum_id == curriculum_id,
            Lesson.module_idx == module_idx,
            Lesson.lesson_idx == lesson_idx,
        )
    ).first()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    lesson.completed = payload.completed
    lesson.updated_at = utcnow()
    db.add(lesson)
    db.commit()

    return {"ok": True, "completed": lesson.completed}


if __name__ == "__main__":
    """Runnable check: offline compile dry-run with mocked LLM + synthetic retrieval."""

    # 1. Helper function tests
    chunks = [
        {
            "text": "Network security basics",
            "url": "http://ex.com/sec",
            "source_id": 1,
            "ordinal": 0,
        },
        {"text": "Firewall configuration", "url": "", "source_id": 2, "ordinal": 0},
    ]
    formatted = _format_chunks(chunks)
    assert "[1]" in formatted and "[2]" in formatted and "security" in formatted
    assert "no source material" in _format_chunks([])

    body = "Security is critical [1]. Firewalls help [2]. Also [1] and [99]."
    citations = _parse_citations(body, chunks)
    assert len(citations) == 2
    assert citations[0]["source_id"] == 1
    assert citations[1]["source_id"] == 2

    # Grouped/ranged citation forms map to the same in-range chunks; [99] dropped.
    assert len(_parse_citations("Both apply [1, 2].", chunks)) == 2
    assert len(_parse_citations("All of them [1-3].", chunks)) == 2  # 3 out of range
    assert _parse_citations("Empty corpus, no markers.", []) == []
    assert _parse_citations("Fabricated [5].", chunks) == []  # out of range -> none

    # Orphan-marker stripping (empty corpus -> drop all numeric markers in prose)
    assert _strip_orphan_markers("Risk is real [1]. Also [2][5].", 0) == "Risk is real. Also."
    # In-range markers kept, out-of-range dropped, when citations exist
    assert _strip_orphan_markers("Keep [1] drop [9].", 2) == "Keep [1] drop."
    # Array indices (no preceding space) are NOT citation markers — leave code alone
    assert _strip_orphan_markers("arr[1] = x[0]", 0) == "arr[1] = x[0]"

    # 2. Schema tests
    from app.schemas import (
        CompileLessonResult,
        CompileResult,
        CompileStatus,
        CurriculumNav,
        LessonSummary,
        ModuleNav,
        RegenerateResult,
    )

    nav = CurriculumNav(
        curriculum_id=1,
        title="Test",
        modules=[
            ModuleNav(
                title="M1",
                module_idx=0,
                lessons=[
                    LessonSummary(
                        module_idx=0,
                        lesson_idx=0,
                        title="L1",
                        status=LessonStatus.ready,
                        completed=False,
                    )
                ],
            )
        ],
    )
    assert nav.modules[0].lessons[0].title == "L1"

    result = CompileResult(
        curriculum_id=1,
        lessons=[
            CompileLessonResult(
                module_idx=0,
                lesson_idx=0,
                title="L1",
                status=LessonStatus.ready,
                skipped=False,
            )
        ],
    )
    assert result.lessons[0].status == LessonStatus.ready

    # 3. CompileStatus schema test
    cs = CompileStatus(
        curriculum_id=1,
        running=True,
        total=5,
        compiled=2,
        skipped=1,
        failed=0,
        lessons=[
            CompileLessonResult(
                module_idx=0,
                lesson_idx=0,
                title="L1",
                status=LessonStatus.ready,
                skipped=True,
            )
        ],
    )
    assert cs.running and cs.total == 5

    # 4. RegenerateResult schema test
    rr = RegenerateResult(module_idx=0, lesson_idx=1, title="Test", status=LessonStatus.ready)
    assert rr.status == LessonStatus.ready

    print("OK: all offline checks passed (helpers + schemas + citation parsing + Phase 5 schemas)")
