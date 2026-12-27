"""Admins change any account's email (Phase 16a, ADR-0040).

The email is the identity in every sign-in token, so a change ends the person's
sessions; everything else hangs off the user id and must survive. Also the
regression test for admin-created mixed-case emails that could never sign in.
Real sign-ins through /api/auth/login, no auth overrides.
"""

from __future__ import annotations

import importlib.util
import io
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import database
from app.config import settings
from app.database import get_session
from app.main import app
from app.migrate import migrate
from app.models import ActivityLog, Curriculum, ReviewCard, Role, SecuritySettings, User
from app.security import hash_password, normalise_email

PW = "correct horse battery"


@pytest.fixture
def env(empty_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(settings, "admin_email", "admin@example.test")

    def session_override():
        with Session(eng) as inner:
            yield inner

    app.dependency_overrides[get_session] = session_override
    with Session(eng) as s:
        for email, role in (("admin@example.test", Role.admin), ("learner@example.test", Role.user),
                            ("other@example.test", Role.user)):  # fmt: skip
            s.add(User(email=email, hashed_password=hash_password(PW), role=role))
        s.commit()
    try:
        yield TestClient(app), eng
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def login(c: TestClient, email: str) -> dict:
    r = c.post("/api/auth/login", data={"username": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def uid(eng, email: str) -> int:
    with Session(eng) as s:
        return s.exec(select(User).where(User.email == email)).one().id


def test_normaliser() -> None:
    assert normalise_email("  Bob@Example.COM ") == "bob@example.com"
    assert normalise_email("admin@path.local") == "admin@path.local"
    for bad in ("", "bob", "@x.com", "bob@", "bob@x", "a@b@c.com", "bo b@x.com", "bob@.x.com",
                "bob@x.com.", "bob@x\x00.com", "a" * 250 + "@x.com"):  # fmt: skip
        with pytest.raises(ValueError):
            normalise_email(bad)


def test_admin_changes_a_learners_email(env) -> None:
    c, eng = env
    admin = login(c, "admin@example.test")
    learner = login(c, "learner@example.test")
    lid = uid(eng, "learner@example.test")
    with Session(eng) as s:
        cur = Curriculum(owner_id=lid, title="Rust")
        s.add(cur)
        s.commit()
        s.add(ReviewCard(user_id=lid, curriculum_id=cur.id, objective="ownership"))
        s.commit()

    r = c.put(f"/api/admin/users/{lid}/email", json={"email": " New.Name@Example.test "},
              headers=admin)  # fmt: skip
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["email"] == "new.name@example.test"
    assert body["changed"] is True and body["self_changed"] is False
    assert body["contact_note"] is None

    assert c.get("/api/auth/me", headers=learner).status_code == 401  # their session ended
    again = login(c, "New.Name@example.test")
    assert c.get("/api/auth/me", headers=again).json()["id"] == lid
    with Session(eng) as s:  # same row, same data
        assert s.exec(select(Curriculum).where(Curriculum.owner_id == lid)).one().title == "Rust"
        assert s.exec(select(ReviewCard).where(ReviewCard.user_id == lid)).one()
        log = s.exec(select(ActivityLog).where(ActivityLog.action == "update_user_email")).one()
        assert log.extra_data["old_email"] == "learner@example.test"
        assert log.extra_data["new_email"] == "new.name@example.test"
        assert log.user_id == uid(eng, "admin@example.test")
    # unchanged address: a no-op, no second log row
    r = c.put(f"/api/admin/users/{lid}/email", json={"email": "new.name@example.test"},
              headers=admin)  # fmt: skip
    assert r.json()["changed"] is False


def test_duplicates_invalid_and_non_admin_are_refused(env) -> None:
    c, eng = env
    admin = login(c, "admin@example.test")
    lid = uid(eng, "learner@example.test")
    for taken in ("other@example.test", "OTHER@Example.Test"):
        r = c.put(f"/api/admin/users/{lid}/email", json={"email": taken}, headers=admin)
        assert (
            r.status_code == 409
            and r.json()["detail"] == "That email is already used by another account"
        )
    for bad in ("nope", "a b@x.com", "x@y"):
        r = c.put(f"/api/admin/users/{lid}/email", json={"email": bad}, headers=admin)
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    learner = login(c, "learner@example.test")
    oid = uid(eng, "other@example.test")
    r = c.put(f"/api/admin/users/{oid}/email", json={"email": "z@example.test"}, headers=learner)
    assert r.status_code == 403
    assert c.put("/api/admin/users/9999/email", json={"email": "z@example.test"},
                 headers=admin).status_code == 404  # fmt: skip
    with Session(eng) as s:  # both accounts unchanged
        emails = {u.email for u in s.exec(select(User)).all()}
        assert emails == {"admin@example.test", "learner@example.test", "other@example.test"}
        assert not s.exec(
            select(ActivityLog).where(ActivityLog.action == "update_user_email")
        ).all()


def test_admin_changes_their_own_email_and_the_contact_note(env) -> None:
    c, eng = env
    admin = login(c, "admin@example.test")
    aid = uid(eng, "admin@example.test")
    r = c.put(f"/api/admin/users/{aid}/email", json={"email": "boss@example.test"}, headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["self_changed"] is True
    assert "admin@example.test" in body["contact_note"] and "Settings" in body["contact_note"]
    assert c.get("/api/auth/me", headers=admin).status_code == 401
    boss = login(c, "boss@example.test")
    with Session(eng) as s:
        log = s.exec(select(ActivityLog).where(ActivityLog.action == "update_user_email")).one()
        assert "Admin admin@example.test changed" in log.description
        # with an explicit contact address set, no note
        row = s.exec(select(SecuritySettings)).one()
        row.admin_contact_email = "help@example.test"
        s.add(row)
        s.commit()
    lid = uid(eng, "learner@example.test")
    r = c.put(f"/api/admin/users/{lid}/email", json={"email": "l2@example.test"}, headers=boss)
    assert r.json()["contact_note"] is None


def test_admin_created_mixed_case_account_can_sign_in(env) -> None:
    c, eng = env
    admin = login(c, "admin@example.test")
    r = c.post("/api/admin/users", headers=admin,
               json={"email": "Mixed.Case@Example.com", "temporary_password": PW})  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "mixed.case@example.com"
    login(c, "mixed.case@example.com")
    dup = c.post("/api/admin/users", headers=admin, json={"email": "MIXED.case@example.com"})
    assert dup.status_code == 409
    bad = c.post("/api/admin/users", headers=admin, json={"email": "not-an-email"})
    assert bad.status_code == 422 and isinstance(bad.json()["detail"], str)


# ── CLI: ./manage.sh user change-email ───────────────────────────────────────
_spec = importlib.util.spec_from_file_location(
    "manage_users", Path(__file__).resolve().parent.parent / "scripts" / "manage_users.py"
)


def test_cli_change_email(env, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    _, eng = env
    mu = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(mu)
    monkeypatch.setattr(mu, "engine", eng)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    assert mu.cmd_change_email(["Learner@example.test", "Renamed@Example.test"]) == 0
    assert "learner@example.test → renamed@example.test" in capsys.readouterr().out
    assert mu.cmd_change_email(["renamed@example.test", "OTHER@example.test"]) == 1
    assert "already used" in capsys.readouterr().out
    assert mu.cmd_change_email(["ghost@example.test", "g@example.test"]) == 1
    assert "No user" in capsys.readouterr().out
    assert mu.cmd_change_email(["renamed@example.test", "bad"]) == 1
    assert mu.cmd_change_email(["only-one"]) == 1
    with Session(eng) as s:
        u = s.exec(select(User).where(User.email == "renamed@example.test")).one()
        log = s.exec(select(ActivityLog).where(ActivityLog.action == "update_user_email")).one()
        assert log.user_id is None and log.extra_data["by"] == "cli" and log.resource_id == u.id
