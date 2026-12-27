"""Server-profile switches and the installer's admin path (Phase 09).

- ENABLE_API_DOCS=false removes /docs, /redoc and /openapi.json (old S-2 half).
- The first-boot admin bootstrap never uses a blank password, nor the shipped
  "changeme" outside development (S2).
- `manage_users.py create-admin` (the installer's admin step) reads the
  password from stdin and leaves an existing admin alone.

Settings are read once per process, so each case runs in a subprocess.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _exec(argv: list[str], db: str | None, stdin: str, env: dict[str, str]):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ADMIN_", "LOCAL_MODE"))}
    if db:
        base["DATABASE_URL"] = db
    return subprocess.run(
        [sys.executable, *argv], cwd=BACKEND, input=stdin, capture_output=True, text=True,
        env={**base, "PYTHONPATH": str(BACKEND), **env},
    )  # fmt: skip


def _run(code: str, db: str | None = None, **env: str):
    return _exec(["-c", code], db, "", env)


def _create_admin(email: str, password: str, db: str):
    return _exec(["scripts/manage_users.py", "create-admin", email], db, password + "\n", {})


DOCS_PROBE = """
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app)
print(c.get('/docs').status_code, c.get('/redoc').status_code,
      c.get('/openapi.json').status_code, c.get('/').json()['docs'])
"""


def test_api_docs_on_by_default_and_off_on_request() -> None:
    assert _run(DOCS_PROBE).stdout.split() == ["200", "200", "200", "/docs"]
    assert _run(DOCS_PROBE, ENABLE_API_DOCS="false").stdout.split() == ["404", "404", "404", "None"]


BOOTSTRAP = """
from sqlmodel import Session, select
from app.database import engine
from app.database import init_db
from app.main import bootstrap_admin
from app.models import User
init_db(); bootstrap_admin()
with Session(engine) as s:
    print(len(s.exec(select(User)).all()))
"""


def test_bootstrap_admin_refuses_blank_and_default_passwords(empty_database_url: str) -> None:
    db = empty_database_url
    blank = _run(BOOTSTRAP, db, ADMIN_PASSWORD="")
    assert blank.stdout.strip() == "0" and "create-admin" in blank.stderr
    default = _run(BOOTSTRAP, db, ADMIN_PASSWORD="changeme", LOCAL_MODE="false")
    assert default.stdout.strip() == "0" and "Refusing" in default.stderr
    # Development (LOCAL_MODE=true) keeps the old convenience.
    assert _run(BOOTSTRAP, db, ADMIN_PASSWORD="changeme", LOCAL_MODE="true").stdout.strip() == "1"


def test_create_admin_reads_stdin_and_is_idempotent(empty_database_url: str) -> None:
    db = empty_database_url
    _run(BOOTSTRAP, db, ADMIN_PASSWORD="")  # schema only
    short = _create_admin("Owner@Example.com", "short", db)
    assert short.returncode == 1 and "12 characters" in short.stdout
    made = _create_admin("Owner@Example.com", "a-long-enough-passphrase", db)
    assert made.returncode == 0, made.stdout + made.stderr
    again = _create_admin("Owner@Example.com", "a-different-passphrase", db)
    assert again.returncode == 0 and "unchanged" in again.stdout
    check = """
from sqlmodel import Session, select
from app.database import engine
from app.models import User
from app.security import verify_password
with Session(engine) as s:
    u = s.exec(select(User)).one()
    print(u.email, u.role.value, verify_password('a-long-enough-passphrase', u.hashed_password))
"""
    assert _run(check, db).stdout.split() == ["owner@example.com", "admin", "True"]
