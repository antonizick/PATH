"""Per-user display preferences (Phase 13, ADR-0035): PUT /api/users/me/prefs."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlmodel import Session

from app.migrate import migrate
from app.models import User
from app.routers import users
from app.schemas import UiPrefsUpdate


@pytest.fixture
def s(empty_database_url: str) -> Iterator[Session]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    with Session(eng) as session:
        yield session
    eng.dispose()


def test_new_user_has_no_preferences_and_saving_round_trips(s: Session) -> None:
    u = User(email="a@example.com", hashed_password="x")
    s.add(u)
    s.commit()
    assert u.ui_prefs == {}
    out = users.update_prefs(UiPrefsUpdate(theme="light", boost=True), user=u, session=s)
    s.expire_all()
    assert out.ui_prefs == {"theme": "light", "boost": True}
    assert s.get(User, u.id).ui_prefs == {"theme": "light", "boost": True}


def test_an_unknown_theme_is_rejected() -> None:
    with pytest.raises(ValidationError):
        UiPrefsUpdate(theme="neon")
