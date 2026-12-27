"""Resolves effective per-user storage/AI budgets: a user's own override if
set, else the admin-configured system default (BudgetDefaults singleton row,
Admin -> Budget Defaults tab). See BudgetDefaults' docstring in models.py and
security.require_budget for how the resolved values get enforced.
"""

from sqlmodel import Session, select

from .models import BudgetDefaults, User

# category -> (User override field, BudgetDefaults default field)
CATEGORY_FIELDS: dict[str, tuple[str, str]] = {
    "curriculum": ("ai_curriculum_builds_limit", "ai_curriculum_builds_limit_default"),
    "slideshow": ("ai_slideshow_builds_limit", "ai_slideshow_builds_limit_default"),
    "video": ("ai_video_builds_limit", "ai_video_builds_limit_default"),
    "test": ("ai_test_generations_limit", "ai_test_generations_limit_default"),
    "professor": ("ai_professor_turns_limit", "ai_professor_turns_limit_default"),
}


def get_or_create_defaults(session: Session) -> BudgetDefaults:
    defaults = session.exec(select(BudgetDefaults)).first()
    if not defaults:
        defaults = BudgetDefaults()
        session.add(defaults)
        session.commit()
        session.refresh(defaults)
    return defaults


def effective_storage_quota_mb(session: Session, user: User) -> int:
    if user.storage_quota_mb is not None:
        return user.storage_quota_mb
    return get_or_create_defaults(session).storage_quota_mb_default


def effective_budget_limit(session: Session, user: User, category: str) -> int:
    override_field, default_field = CATEGORY_FIELDS[category]
    override = getattr(user, override_field)
    if override is not None:
        return override
    return getattr(get_or_create_defaults(session), default_field)
