"""Activity logging utilities for audit trail."""

from typing import Any, Optional

from sqlmodel import Session

from .models import ActivityLog


def log_activity(
    session: Session,
    user_id: Optional[int],
    action: str,
    resource_type: Optional[str] = None,
    resource_id: Optional[int] = None,
    description: str = "",
    extra_data: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> ActivityLog:
    """Log an activity to the audit trail."""
    log = ActivityLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        description=description,
        extra_data=extra_data or {},
        ip_address=ip_address,
    )
    session.add(log)
    session.commit()
    return log
