"""Import a curriculum from a PATH JSON export (Phase 14, ADR-0034)."""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlmodel import Session

from ..activity_log import log_activity
from ..curriculum_json import MAX_IMPORT_BYTES, ImportRejected, import_curriculum, parse
from ..database import get_session
from ..models import User
from ..security import get_current_user

router = APIRouter(prefix="/api/import", tags=["import"])


def _import(session: Session, user: User, raw: bytes) -> dict:
    try:
        doc = parse(raw)
    except ImportRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    cur = import_curriculum(session, user, doc)
    log_activity(
        session,
        user.id,
        action="import_curriculum",
        resource_type="curriculum",
        resource_id=cur.id,
        description=f"Imported curriculum “{cur.title}” from a JSON export",
        extra_data={
            "lessons": len(doc.lessons),
            "tests": len(doc.tests),
            "cards": len(doc.review_cards),
        },
    )
    return {
        "id": cur.id,
        "title": cur.title,
        "lessons": len(doc.lessons),
        "tests": len(doc.tests),
        "review_cards": len(doc.review_cards),
        "sources_to_add": len(doc.sources),
    }


@router.post("/curriculum", status_code=status.HTTP_201_CREATED)
async def import_curriculum_file(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    """Create a new draft curriculum, owned by the caller, from an export file."""
    raw = await file.read(MAX_IMPORT_BYTES + 1)  # never buffer more than the cap allows
    return _import(session, user, raw)
