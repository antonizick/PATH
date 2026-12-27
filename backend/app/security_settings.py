"""Resolves login-security policy: MFA enforcement + the admin contact shown
on login-denial messages. Singleton row (SecuritySettings), mirrors budgets.py.
"""

from sqlmodel import Session, select

from .config import settings
from .models import Role, SecuritySettings, User


def get_or_create_security_settings(session: Session) -> SecuritySettings:
    row = session.exec(select(SecuritySettings)).first()
    if not row:
        row = SecuritySettings()
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def effective_admin_contact(session: Session) -> str:
    row = get_or_create_security_settings(session)
    return row.admin_contact_email or settings.admin_email


def mfa_mandated_for(session: Session, user: User) -> bool:
    row = get_or_create_security_settings(session)
    if row.mfa_enforce_all:
        return True
    return row.mfa_enforce_admin and user.role == Role.admin
