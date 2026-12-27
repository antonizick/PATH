"""Backups (Phase 12): the database half of ./manage.sh backup | restore, and Admin → Backups.

backup_tool.py answers what only the application knows: the Alembic revision and embed space
a bundle belongs to, whether a database holds more than the installer's own admin, whether a
bundle's schema is one this code can read, and the `backups` rows Admin lists. The shell half
(pg_dump, tar, the typed DELETE) is install/tests/lifecycle.sh and the Incus run.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import database, vectorstore
from app.config import settings
from app.database import get_session
from app.main import app
from app.migrate import head_revision, migrate
from app.models import Backup, Curriculum, Role, User
from app.security import get_current_user, require_admin
from scripts import backup_tool


@pytest.fixture
def env(
    empty_database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sa.engine.Engine]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(backup_tool, "engine", eng)
    monkeypatch.setattr(vectorstore, "_DB_DIR", tmp_path / "lancedb")
    yield eng
    eng.dispose()


def run(*argv: str) -> int:
    return backup_tool.main(list(argv))


def test_meta_records_revision_embed_space_counts_and_checksums(env, tmp_path, capsys) -> None:
    (tmp_path / "lancedb" / "chunks__ollama__nomic-embed-text__768.lance").mkdir(parents=True)
    bundle = tmp_path / "b"
    bundle.mkdir()
    (bundle / "db.dump").write_bytes(b"dump")
    assert run("meta", "--dir", str(bundle), "--kind", "scheduled") == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["kind"] == "scheduled"
    assert meta["alembic_revision"] == meta["alembic_head"] == head_revision()
    assert meta["embed_space"]["provider"] and meta["embed_space"]["model"]
    assert set(meta["counts"]) == {"users", "curricula", "sources"}
    assert meta["files"]["db.dump"]["bytes"] == 4 and len(meta["files"]["db.dump"]["sha256"]) == 64
    assert "meta.json" not in meta["files"]  # a file cannot hash itself


def test_verify_catches_a_changed_or_missing_file(env, tmp_path, capsys) -> None:
    (tmp_path / "db.dump").write_bytes(b"good")
    run("meta", "--dir", str(tmp_path), "--kind", "manual")
    (tmp_path / "meta.json").write_text(capsys.readouterr().out)
    assert run("verify", "--dir", str(tmp_path)) == 0
    (tmp_path / "db.dump").write_bytes(b"bad!")
    assert run("verify", "--dir", str(tmp_path)) == 1
    assert "db.dump: checksum differs" in capsys.readouterr().err
    (tmp_path / "db.dump").unlink()
    assert run("verify", "--dir", str(tmp_path)) == 1


def test_a_bundle_from_a_newer_revision_is_refused_an_older_or_pre_alembic_one_is_not(
    env, tmp_path
) -> None:
    for rev, expected in (
        (head_revision(), 0),
        ("0001", 0),
        (None, 0),
        ("9999-from-the-future", 1),
    ):
        (tmp_path / "meta.json").write_text(json.dumps({"alembic_revision": rev}))
        assert run("compat", "--dir", str(tmp_path)) == expected, rev


def test_populated_ignores_the_installers_own_admin_only(env) -> None:
    with Session(env) as s:
        assert run("populated") == 1  # nothing at all
        s.add(User(email="a@example.test", hashed_password="x", role=Role.admin))
        s.commit()
        assert run("populated") == 1  # the installer's admin: nothing to protect
        u = s.exec(select(User)).one()
        s.add(Curriculum(owner_id=u.id, title="Mine"))
        s.commit()
    assert run("populated") == 0


def test_register_and_forget_keep_the_backups_table_in_step(env) -> None:
    assert run("register", "--label", "manual", "--location", "/b/one.tar", "--size", "10") == 0
    assert run("register", "--label", "scheduled", "--location", "/b/two.tar", "--size", "20") == 0
    assert run("forget", "--location", "/b/one.tar") == 0
    with Session(env) as s:
        assert [b.location for b in s.exec(select(Backup)).all()] == ["/b/two.tar"]


def test_admin_lists_backups_newest_first_with_the_schedule(env, monkeypatch) -> None:
    monkeypatch.setattr(settings, "backup_schedule", "Sun 03:00")
    monkeypatch.setattr(settings, "backup_keep", 4)
    with Session(env) as s:
        admin = User(email="admin@example.test", hashed_password="x", role=Role.admin)
        s.add(admin)
        s.commit()
        s.refresh(admin)
        s.add(Backup(label="manual", location="/b/old.tar", size_bytes=1))
        s.commit()
        s.add(Backup(label="before update to v1.1.0", location="/b/new.tar", size_bytes=2))
        s.commit()

    def session_override():
        with Session(env) as inner:
            yield inner

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_admin] = lambda: admin
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        body = TestClient(app).get("/api/admin/backups").json()
    finally:
        app.dependency_overrides.clear()
    assert body["schedule"] == "Sun 03:00" and body["keep"] == 4
    assert [b["location"] for b in body["backups"]] == ["/b/new.tar", "/b/old.tar"]


def test_admin_backups_needs_an_admin(env) -> None:
    assert TestClient(app).get("/api/admin/backups").status_code in (401, 403)
