"""Source ingestion: file upload, URL ingest, list, delete.

Phase 0 — synchronous extraction. Phase 1 — chunk + embed + store in LanceDB.
"""

import logging
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, status
from fastapi.params import File, Form, Query
from fastapi.responses import PlainTextResponse
from sqlmodel import Session, select

from ..activity_log import log_activity
from ..budgets import effective_storage_quota_mb
from ..chunking import chunk_text
from ..database import engine, get_session
from ..embeddings import EmbeddingError, batch_embed
from ..extract import extract_text
from ..jobs import jobs
from ..models import Source, SourceKind, SourceOrigin, SourceStatus, User, utcnow
from ..research import research as run_research
from ..schemas import (
    ResearchCandidate,
    ResearchRequest,
    ResearchResult,
    SourceRead,
    SourceURLIngest,
)
from ..security import get_current_user
from ..vectorstore import add_chunks, delete_by_source

log = logging.getLogger("path.sources")

router = APIRouter(prefix="/api/sources", tags=["sources"])

# Uploads land here. Gitignored at project root.
UPLOADS_ROOT = Path(__file__).resolve().parent.parent.parent / "uploads"


def _embed_source(src: Source, db: Session) -> None:
    """Chunk extracted text, embed via Ollama, store in LanceDB.

    Advances source status from chunked → embedded on success, or → failed on error.
    # lucent: synchronous ceiling — move to background task (Phase 5) for large files
    """
    if not src.extracted_text or not src.extracted_text.strip():
        return

    try:
        chunks = chunk_text(src.extracted_text)
        if not chunks:
            return

        vectors = batch_embed(chunks)

        cred = src.credibility.get("score", -1.0) if src.credibility else -1.0

        add_chunks(
            source_id=src.id,
            curriculum_id=src.curriculum_id,
            chunks=chunks,
            vectors=vectors,
            url=src.url,
            credibility=cred,
        )

        src.status = SourceStatus.embedded
        log.info("Source %d embedded: %d chunks", src.id, len(chunks))
    except EmbeddingError as e:
        log.warning("Embedding failed for source %d: %s", src.id, e)
        src.status = SourceStatus.failed
        src.error = f"Embedding failed: {e}"
    except Exception as e:
        log.exception("Unexpected error embedding source %d", src.id)
        src.status = SourceStatus.failed
        src.error = f"Embedding error: {str(e)[:300]}"

    src.updated_at = utcnow()
    db.add(src)
    db.commit()
    db.refresh(src)


def _ingest_source_background(source_id: int) -> None:
    """Background worker: extract -> chunk -> embed an uploaded source.

    Runs after the response is sent (FastAPI BackgroundTasks), with its OWN DB
    session since the request session is closed by then — mirrors learn.py's
    compile worker. Keeps a 200-page PDF off the request thread so attaching a
    document never freezes the design chat.
    # lucent: in-process BackgroundTasks ceiling — no external job queue (Celery/
    #   Redis). Fine for a single local user; upgrade if concurrent large ingests pile up.
    """
    try:
        with Session(engine) as db:
            src = db.get(Source, source_id)
            if not src:
                log.error("Background ingest: source %d vanished", source_id)
                return

            # Extract (the slow part for big docs) if not already done.
            if not src.extracted_text or not src.extracted_text.strip():
                try:
                    full_path = UPLOADS_ROOT / src.file_path if src.file_path else None
                    text = extract_text(str(full_path), src.kind) if full_path else ""
                    src.extracted_text = text
                    src.status = SourceStatus.chunked if text.strip() else SourceStatus.failed
                    if not text.strip():
                        src.error = "No text could be extracted (scanned/image-only content?)"
                except Exception as e:
                    log.exception("Background extraction failed for source %s", source_id)
                    src.status = SourceStatus.failed
                    src.error = str(e)[:500]
                src.updated_at = utcnow()
                db.add(src)
                db.commit()
                db.refresh(src)

            if src.status == SourceStatus.chunked:
                _embed_source(src, db)  # chunked -> embedded (or failed); commits internally
    except Exception:
        log.exception("Background ingest crashed for source %s", source_id)


ALLOWED_EXTENSIONS: dict[str, SourceKind] = {
    ".pdf": SourceKind.pdf,
    ".docx": SourceKind.docx,
    ".pptx": SourceKind.pptx,
    ".xlsx": SourceKind.xlsx,
    ".txt": SourceKind.txt,
    ".md": SourceKind.md,
}


def _to_read(src: Source) -> SourceRead:
    return SourceRead(
        id=src.id,
        owner_id=src.owner_id,
        curriculum_id=src.curriculum_id,
        origin=src.origin,
        kind=src.kind,
        title=src.title,
        url=src.url,
        bytes=src.bytes,
        status=src.status,
        error=src.error,
        extracted_text_length=len(src.extracted_text) if src.extracted_text else 0,
        credibility=src.credibility if src.credibility else None,
        created_at=src.created_at.isoformat(),
        updated_at=src.updated_at.isoformat(),
    )


def _check_quota(db: Session, user: User, incoming_bytes: int) -> None:
    """Reject if user's total stored bytes + incoming exceeds storage_quota_mb."""
    result = db.exec(select(Source).where(Source.owner_id == user.id))
    total = sum(s.bytes for s in result)
    quota_mb = effective_storage_quota_mb(db, user)
    quota_bytes = quota_mb * 1024 * 1024
    if total + incoming_bytes > quota_bytes:
        used_mb = total / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Storage quota exceeded. Used: {used_mb:.1f} MB / {quota_mb} MB. "
            f"Upload size: {incoming_bytes / (1024 * 1024):.1f} MB.",
        )


@router.post("/upload", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def upload_source(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    curriculum_id: int | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SourceRead:
    """Accept a file and return immediately with status=extracting.

    Extraction + embedding (the slow part for large docs) run in a background task,
    so attaching a 200-page PDF mid-conversation never blocks the request. The client
    polls GET /api/sources/{id} until the status is terminal (embedded/failed).
    """
    # Validate extension
    filename = file.filename or "untitled"
    ext = os.path.splitext(filename)[1].lower()
    kind = ALLOWED_EXTENSIONS.get(ext)
    if kind is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    # Read file content (fast) + quota check before we accept it.
    content = file.file.read()
    file_bytes = len(content)
    _check_quota(db, user, file_bytes)

    # Save raw file to disk
    user_dir = UPLOADS_ROOT / str(user.id)
    user_dir.mkdir(parents=True, exist_ok=True)
    # Avoid collisions with a simple timestamp suffix
    stem = Path(filename).stem
    dest = user_dir / f"{stem}_{int(utcnow().timestamp())}{ext}"
    dest.write_bytes(content)

    # Create the source record up front; extraction/embedding happen in the background.
    src = Source(
        owner_id=user.id,
        curriculum_id=curriculum_id,
        origin=SourceOrigin.upload,
        kind=kind,
        title=filename,
        file_path=str(dest.relative_to(UPLOADS_ROOT)),
        bytes=file_bytes,
        status=SourceStatus.extracting,
    )
    db.add(src)
    db.commit()
    db.refresh(src)

    background_tasks.add_task(_ingest_source_background, src.id)

    log_activity(
        db,
        user.id,
        action="source_upload",
        resource_type="source",
        resource_id=src.id,
        description=f"Uploaded {filename} ({file_bytes} bytes) — ingesting in background",
    )

    return _to_read(src)


def _ingest_url_background(source_id: int) -> None:
    """Background worker: fetch URL → extract → chunk → embed."""
    try:
        with Session(engine) as db:
            src = db.get(Source, source_id)
            if not src:
                log.error("Background URL ingest: source %d vanished", source_id)
                return

            try:
                text = extract_text(src.url, SourceKind.url)
                src.extracted_text = text
                src.bytes = len(text.encode("utf-8"))
                src.status = SourceStatus.chunked if text.strip() else SourceStatus.failed
                if not text.strip():
                    src.error = "No text could be extracted from URL"
            except Exception as e:
                log.exception("Background URL extraction failed for source %d", source_id)
                src.status = SourceStatus.failed
                src.error = str(e)[:500]

            src.updated_at = utcnow()
            db.add(src)
            db.commit()
            db.refresh(src)

            if src.status == SourceStatus.chunked:
                _embed_source(src, db)
    except Exception:
        log.exception("Background URL ingest crashed for source %d", source_id)


@router.post("/url", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def ingest_url(
    background_tasks: BackgroundTasks,
    payload: SourceURLIngest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SourceRead:
    """Accept a URL and return immediately; extraction runs in background.

    Client polls GET /api/sources/{id} until status is terminal (embedded/failed).
    """
    src = Source(
        owner_id=user.id,
        curriculum_id=payload.curriculum_id,
        origin=SourceOrigin.web,
        kind=SourceKind.url,
        title=payload.url,
        url=payload.url,
        bytes=0,
        status=SourceStatus.extracting,
    )
    db.add(src)
    db.commit()
    db.refresh(src)

    background_tasks.add_task(_ingest_url_background, src.id)

    log_activity(
        db,
        user.id,
        action="source_url_ingest",
        resource_type="source",
        resource_id=src.id,
        description=f"URL {payload.url} — ingesting in background",
    )

    return _to_read(src)


@router.post("/research", response_model=ResearchResult)
def research_topic(
    payload: ResearchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> ResearchResult:
    """Search the web, score source credibility, ingest the vetted results.

    Runs search -> fetch -> credibility score -> drop below-threshold -> ingest
    accepted pages as Source(origin=web) via the existing embed pipeline. Returns
    BOTH accepted and rejected candidates with scores + rationale so the UI can
    show why something was excluded.

    # lucent: synchronous ceiling — fetch+score+embed run inline; move to a
    #   background job with progress streaming in Phase 5 for large n.
    """
    # Owner-scope the curriculum tag if provided.
    if payload.curriculum_id is not None:
        from ..models import Curriculum

        curr = db.get(Curriculum, payload.curriculum_id)
        if not curr or curr.owner_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found"
            )

    candidates = run_research(payload.query, n=payload.n)

    from ..research import CREDIBILITY_THRESHOLD

    accepted_out: list[ResearchCandidate] = []
    rejected_out: list[ResearchCandidate] = []
    ingested = 0

    for c in candidates:
        rc = ResearchCandidate(
            url=c.url,
            title=c.title,
            score=c.score,
            rationale=c.rationale,
            accepted=c.accepted,
            signals=c.signals,
            fetch_error=c.fetch_error,
        )
        if not c.accepted:
            rejected_out.append(rc)
            continue

        # Phase 5: quota enforcement on research-ingested sources
        text_bytes = len(c.text.encode("utf-8"))
        try:
            _check_quota(db, user, text_bytes)
        except HTTPException:
            rc.fetch_error = "Storage quota exceeded — source not ingested"
            rc.accepted = False
            rejected_out.append(rc)
            continue

        # Ingest the vetted page. Text is already extracted; tag provenance.
        src = Source(
            owner_id=user.id,
            curriculum_id=payload.curriculum_id,
            origin=SourceOrigin.web,
            kind=SourceKind.web_search,
            title=c.title or c.url,
            url=c.url,
            bytes=text_bytes,
            status=SourceStatus.chunked,
            extracted_text=c.text,
            credibility={
                "score": c.score,
                "rationale": c.rationale,
                "signals": c.signals,
                "query": payload.query,
            },
        )
        db.add(src)
        db.commit()
        db.refresh(src)

        _embed_source(src, db)  # chunked -> embedded (or failed); commits internally
        rc.source_id = src.id
        rc.status = src.status
        if src.status == SourceStatus.embedded:
            ingested += 1
        accepted_out.append(rc)

    log_activity(
        db,
        user.id,
        action="source_research",
        resource_type="curriculum",
        resource_id=payload.curriculum_id,
        description=f"Web research '{payload.query}': {len(accepted_out)} accepted "
        f"({ingested} embedded), {len(rejected_out)} rejected",
        extra_data={
            "query": payload.query,
            "accepted": len(accepted_out),
            "rejected": len(rejected_out),
            "embedded": ingested,
        },
    )

    return ResearchResult(
        query=payload.query,
        threshold=CREDIBILITY_THRESHOLD,
        accepted=accepted_out,
        rejected=rejected_out,
    )


def _research_background(
    job_id: str, user_id: int, query: str, curriculum_id: int | None, n: int
) -> dict:
    """Background worker for async research: search → score → ingest.

    Returns the result dict; run_async handles completion/failure tracking.
    """
    from ..research import CREDIBILITY_THRESHOLD

    jobs.update_progress(job_id, "searching", f"Searching for: {query}", 10)
    candidates = run_research(query, n=n)

    accepted_out: list[dict] = []
    rejected_out: list[dict] = []
    ingested = 0
    total = len(candidates)

    with Session(engine) as db:
        for i, c in enumerate(candidates):
            pct = 20 + int(70 * (i + 1) / max(total, 1))
            rc = {
                "url": c.url,
                "title": c.title,
                "score": c.score,
                "rationale": c.rationale,
                "accepted": c.accepted,
                "signals": c.signals,
                "fetch_error": c.fetch_error,
                "source_id": None,
                "status": None,
            }
            if not c.accepted:
                rejected_out.append(rc)
                continue

            jobs.update_progress(job_id, "ingesting", f"Ingesting: {c.title[:60]}", pct)

            user = db.get(User, user_id)
            text_bytes = len(c.text.encode("utf-8"))
            try:
                _check_quota(db, user, text_bytes)
            except HTTPException:
                rc["fetch_error"] = "Storage quota exceeded — source not ingested"
                rc["accepted"] = False
                rejected_out.append(rc)
                continue

            src = Source(
                owner_id=user_id,
                curriculum_id=curriculum_id,
                origin=SourceOrigin.web,
                kind=SourceKind.web_search,
                title=c.title or c.url,
                url=c.url,
                bytes=text_bytes,
                status=SourceStatus.chunked,
                extracted_text=c.text,
                credibility={
                    "score": c.score,
                    "rationale": c.rationale,
                    "signals": c.signals,
                    "query": query,
                },
            )
            db.add(src)
            db.commit()
            db.refresh(src)

            _embed_source(src, db)
            rc["source_id"] = src.id
            rc["status"] = src.status.value if src.status else None
            if src.status == SourceStatus.embedded:
                ingested += 1
            accepted_out.append(rc)

        log_activity(
            db,
            user_id,
            action="source_research",
            resource_type="curriculum",
            resource_id=curriculum_id,
            description=f"Web research '{query}': {len(accepted_out)} accepted "
            f"({ingested} embedded), {len(rejected_out)} rejected",
            extra_data={
                "query": query,
                "accepted": len(accepted_out),
                "rejected": len(rejected_out),
                "embedded": ingested,
            },
        )

    jobs.update_progress(job_id, "done", "Research complete", 100)
    return {
        "query": query,
        "threshold": CREDIBILITY_THRESHOLD,
        "accepted": accepted_out,
        "rejected": rejected_out,
    }


@router.post("/research/async")
def research_topic_async(
    payload: ResearchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> dict:
    """Kick off web research in background, return job_id for polling."""
    if payload.curriculum_id is not None:
        from ..models import Curriculum

        curr = db.get(Curriculum, payload.curriculum_id)
        if not curr or curr.owner_id != user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum not found"
            )

    job_id = jobs.create()
    jobs.run_async(
        job_id,
        lambda: _research_background(
            job_id, user.id, payload.query, payload.curriculum_id, payload.n
        ),
    )
    return {"job_id": job_id}


@router.get("/research/job/{job_id}")
def research_job_status(job_id: str) -> dict:
    """Poll a background research job."""
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job.to_dict()


@router.get("", response_model=list[SourceRead])
def list_sources(
    curriculum_id: int | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> list[SourceRead]:
    stmt = select(Source).where(Source.owner_id == user.id)
    if curriculum_id is not None:
        stmt = stmt.where(Source.curriculum_id == curriculum_id)
    stmt = stmt.order_by(Source.created_at.desc())  # type: ignore[union-attr]
    sources = db.exec(stmt).all()
    return [_to_read(s) for s in sources]


@router.get("/{source_id}", response_model=SourceRead)
def get_source(
    source_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SourceRead:
    """Fetch one source — used by the client to poll ingest status to terminal."""
    src = db.get(Source, source_id)
    if not src or src.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return _to_read(src)


@router.get("/{source_id}/text", response_class=PlainTextResponse)
def get_source_text(
    source_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> str:
    """Return the extracted text content of a source."""
    src = db.get(Source, source_id)
    if not src or src.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if not src.extracted_text:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No extracted text available"
        )
    return src.extracted_text


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    source_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    src = db.get(Source, source_id)
    if not src or src.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    # Remove raw file from disk
    if src.file_path:
        full_path = UPLOADS_ROOT / src.file_path
        if full_path.exists():
            full_path.unlink()

    # Phase 1: remove chunks from LanceDB
    delete_by_source(src.id)

    log_activity(
        db,
        user.id,
        action="source_delete",
        resource_type="source",
        resource_id=src.id,
        description=f"Deleted source '{src.title}'",
    )

    db.delete(src)
    db.commit()


@router.post("/{source_id}/retry", response_model=SourceRead)
def retry_source(
    source_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> SourceRead:
    """Re-ingest a failed source: re-extract (if file/URL), re-chunk, re-embed.

    Only works on sources with status=failed. Clears existing chunks first.
    """
    src = db.get(Source, source_id)
    if not src or src.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if src.status != SourceStatus.failed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only failed sources can be retried (current status: {src.status})",
        )

    # Clear old chunks from LanceDB
    delete_by_source(src.id)

    # Re-extract if text is missing
    if not src.extracted_text or not src.extracted_text.strip():
        src.status = SourceStatus.extracting
        src.error = None
        db.add(src)
        db.commit()

        try:
            if src.kind == SourceKind.url and src.url:
                text = extract_text(src.url, SourceKind.url)
            elif src.file_path:
                full_path = UPLOADS_ROOT / src.file_path
                text = extract_text(str(full_path), src.kind)
            else:
                raise ValueError("No file or URL to re-extract from")
            src.extracted_text = text
            src.status = SourceStatus.chunked if text.strip() else SourceStatus.failed
            if not text.strip():
                src.error = "No text could be extracted on retry"
        except Exception as e:
            log.exception("Retry extraction failed for source %s", src.id)
            src.status = SourceStatus.failed
            src.error = f"Retry extraction failed: {str(e)[:300]}"
            src.updated_at = utcnow()
            db.add(src)
            db.commit()
            db.refresh(src)
            return _to_read(src)
    else:
        src.status = SourceStatus.chunked
        src.error = None

    src.updated_at = utcnow()
    db.add(src)
    db.commit()
    db.refresh(src)

    # Re-embed
    if src.status == SourceStatus.chunked:
        _embed_source(src, db)

    log_activity(
        db,
        user.id,
        action="source_retry",
        resource_type="source",
        resource_id=src.id,
        description=f"Retried source '{src.title}' (status={src.status})",
    )

    return _to_read(src)
