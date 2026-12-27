"""The first-run banner's data (Phase 11): GET /api/admin/setup-status.

The lane check is verify check 18's ``lane_presence``; here it is replaced so the test
needs no AI provider. An unset model is a problem even when the provider answers.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlmodel import Session

from app.migrate import migrate
from app.models import Invite, Role, User, utcnow
from app.routers import admin
from app.verify import checks


@pytest.fixture
def s(empty_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    admin._setup_cache.clear()
    with Session(eng) as session:
        session.add(User(email="a@example.com", hashed_password="x", role=Role.admin))
        session.commit()
        yield session
    eng.dispose()


def _lanes(monkeypatch: pytest.MonkeyPatch, lines: list[str], missing: list[str]) -> dict:
    calls = {"n": 0}

    def fake() -> tuple[list[str], list[str]]:
        calls["n"] += 1
        return list(lines), list(missing)

    monkeypatch.setattr(checks, "lane_presence", fake)
    return calls


def test_a_decide_later_install_reports_what_is_missing(s: Session, monkeypatch) -> None:
    calls = _lanes(
        monkeypatch,
        ["professor\tollama\tqwen3:8b", "fast\tollama\tqwen3:4b", "embed\tbedrock\t"],
        ["professor: Ollama is not answering"],
    )
    out = admin.setup_status(fresh=False, _=None, session=s)
    assert out["ai_ready"] is False
    assert out["problems"] == ["professor: Ollama is not answering", "embed: no model chosen"]
    assert out["users"] == 1 and out["invites"] == 0
    admin.setup_status(fresh=False, _=None, session=s)
    assert calls["n"] == 1  # cached
    admin.setup_status(fresh=True, _=None, session=s)
    assert calls["n"] == 2  # "Check again"


def test_a_ready_install_then_counts_invites(s: Session, monkeypatch) -> None:
    _lanes(monkeypatch, ["professor\tollama\tm", "fast\tollama\tm", "embed\tollama\te"], [])
    assert admin.setup_status(fresh=True, _=None, session=s)["ai_ready"] is True
    s.add(Invite(token="t", created_by_id=1, expires_at=utcnow() + timedelta(hours=1)))
    s.commit()
    assert admin.setup_status(fresh=False, _=None, session=s)["invites"] == 1


def test_a_provider_that_raises_is_a_finding_not_an_error(s: Session, monkeypatch) -> None:
    def boom() -> tuple[list[str], list[str]]:
        raise RuntimeError("no route")

    monkeypatch.setattr(checks, "lane_presence", boom)
    out = admin.setup_status(fresh=True, _=None, session=s)
    assert out["ai_ready"] is False and "RuntimeError" in out["problems"][0]
