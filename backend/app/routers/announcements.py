"""User-facing read/dismiss for the new-user popup + site banner. Admin CRUD
lives in routers/admin.py."""

from typing import Optional

from fastapi import APIRouter, Depends, status
from sqlmodel import Session, select

from ..database import get_session
from ..models import BannerAnnouncement, NewUserAnnouncement, User, utcnow
from ..schemas import BannerRead, NewUserPopupRead
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["announcements"])


@router.get("/new-user-popup", response_model=Optional[NewUserPopupRead])
def get_new_user_popup(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if not user.show_new_user_popup:
        return None
    announcement = session.exec(select(NewUserAnnouncement)).first()
    if not announcement or not announcement.is_enabled:
        return None
    return NewUserPopupRead(html_content=announcement.html_content)


@router.post("/new-user-popup/suppress", status_code=status.HTTP_204_NO_CONTENT)
def suppress_new_user_popup(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Permanent 'show next time' opt-out."""
    user.show_new_user_popup = False
    user.updated_at = utcnow()
    session.add(user)
    session.commit()


@router.get("/banner", response_model=Optional[BannerRead])
def get_banner(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    banner = session.exec(select(BannerAnnouncement)).first()
    if not banner or not banner.is_enabled:
        return None
    if user.banner_dismissed_version >= banner.version:
        return None
    return BannerRead(html_content=banner.html_content, version=banner.version)


@router.post("/banner/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_banner(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Permanent 'don't show again' — pins the user to the current banner version."""
    banner = session.exec(select(BannerAnnouncement)).first()
    user.banner_dismissed_version = banner.version if banner else 0
    user.updated_at = utcnow()
    session.add(user)
    session.commit()
