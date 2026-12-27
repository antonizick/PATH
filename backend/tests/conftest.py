"""pytest plumbing: a scratch Postgres for every test, never the live instance.

Each legacy check script in tests/checks/ runs in its own subprocess with
DATABASE_URL pointed at a throwaway database (see test_checks.py). The database
comes from, in order:

1. AIVU_TEST_DATABASE_URL: an admin URL for a Postgres you already run (CI uses
   its service container). A uniquely named database is created and dropped.
2. A disposable `postgres:16-alpine` container on a free loopback port, removed
   at the end of the session (needs Docker).

It refuses ports 5433/5434, the dev and live-instance databases.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

import pytest

FORBIDDEN_PORTS = {5433, 5434, 8130, 8131}

# Never read a developer's repo-root .env in tests (app/config.py loads it by
# absolute path since Phase 03); subprocesses inherit this.
os.environ["AIVU_ENV_FILE"] = os.devnull


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(url: str, timeout: float = 60.0) -> None:
    import psycopg2

    deadline = time.monotonic() + timeout
    while True:
        try:
            psycopg2.connect(url, connect_timeout=2).close()
            return
        except psycopg2.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


@pytest.fixture(scope="session")
def admin_database_url() -> Iterator[str]:
    url = os.environ.get("AIVU_TEST_DATABASE_URL")
    container = None
    if not url:
        if not shutil.which("docker"):
            pytest.skip("no AIVU_TEST_DATABASE_URL and no docker for a scratch Postgres")
        port = _free_port()
        name = f"aivu-test-pg-{uuid.uuid4().hex[:8]}"
        subprocess.run(
            ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=test",
             "-e", "POSTGRES_USER=test", "-e", "POSTGRES_DB=postgres",
             "-p", f"127.0.0.1:{port}:5432", "postgres:16-alpine"],
            check=True, capture_output=True,
        )  # fmt: skip
        container = name
        url = f"postgresql://test:test@127.0.0.1:{port}/postgres"
    port = urlsplit(url).port
    assert port not in FORBIDDEN_PORTS, f"refusing to use the dev/live database port {port}"
    try:
        _wait_ready(url)
        yield url
    finally:
        if container:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True)


@pytest.fixture(scope="session")
def scratch_database_url(admin_database_url: str) -> Iterator[str]:
    """A uniquely named database on the scratch server, dropped afterwards."""
    import psycopg2

    name = f"aivu_test_{uuid.uuid4().hex[:10]}"
    conn = psycopg2.connect(admin_database_url)
    conn.autocommit = True
    conn.cursor().execute(f'CREATE DATABASE "{name}"')
    parts = urlsplit(admin_database_url)
    url = urlunsplit(parts._replace(path=f"/{name}"))
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run(  # create the schema exactly as the app does at startup (Alembic)
        [sys.executable, "-c", "from app.database import init_db; init_db()"],
        cwd=backend, check=True, capture_output=True,
        env={**os.environ, "DATABASE_URL": url, "PYTHONPATH": backend},
    )  # fmt: skip
    try:
        yield url
    finally:
        cur = conn.cursor()
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.close()


@pytest.fixture
def empty_database_url(admin_database_url: str) -> Iterator[str]:
    """A brand-new empty database for one test (migration tests), dropped afterwards."""
    import psycopg2

    name = f"aivu_mig_{uuid.uuid4().hex[:10]}"
    conn = psycopg2.connect(admin_database_url)
    conn.autocommit = True
    conn.cursor().execute(f'CREATE DATABASE "{name}"')
    try:
        yield urlunsplit(urlsplit(admin_database_url)._replace(path=f"/{name}"))
    finally:
        conn.cursor().execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.close()
