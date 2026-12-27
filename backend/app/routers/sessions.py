"""Admin session review: list and inspect logged conversation sessions."""

from datetime import UTC, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from ..database import get_session
from ..models import Session as ChatSession
from ..models import SessionType, User
from ..schemas import SessionDetail, SessionRead
from ..security import require_admin

router = APIRouter(prefix="/api/admin/sessions", tags=["admin-sessions"])


@router.get("", response_model=list[SessionRead])
def list_sessions(
    skip: int = 0,
    limit: int = 50,
    days: int = 30,
    session_type: Optional[SessionType] = None,
    user_id: Optional[int] = None,
    _: User = Depends(require_admin),
    db: Session = Depends(get_session),
) -> list[SessionRead]:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    query = select(ChatSession).where(ChatSession.created_at >= cutoff)

    if session_type:
        query = query.where(ChatSession.session_type == session_type)
    if user_id:
        query = query.where(ChatSession.owner_id == user_id)

    rows = db.exec(query.order_by(ChatSession.updated_at.desc()).offset(skip).limit(limit)).all()

    return [
        SessionRead(
            id=s.id,
            owner_id=s.owner_id,
            curriculum_id=s.curriculum_id,
            session_type=s.session_type,
            title=s.title,
            message_count=len(s.messages),
            created_at=s.created_at.isoformat(),
            updated_at=s.updated_at.isoformat(),
        )
        for s in rows
    ]


@router.get("/{session_id}", response_model=SessionDetail)
def get_session_detail(
    session_id: int,
    _: User = Depends(require_admin),
    db: Session = Depends(get_session),
) -> SessionDetail:
    chat_session = db.get(ChatSession, session_id)
    if not chat_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    owner = db.get(User, chat_session.owner_id)
    return SessionDetail(
        id=chat_session.id,
        owner_id=chat_session.owner_id,
        owner_email=owner.email if owner else "(deleted)",
        curriculum_id=chat_session.curriculum_id,
        session_type=chat_session.session_type,
        title=chat_session.title,
        messages=chat_session.messages,
        notes=chat_session.notes,
        created_at=chat_session.created_at.isoformat(),
        updated_at=chat_session.updated_at.isoformat(),
    )
