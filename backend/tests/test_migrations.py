"""Alembic adoption (Phase 03, ADR-0022): fresh, pre-Alembic and drifted databases.

Each test gets its own empty database on the scratch server (conftest.py).
The pre-Alembic fixtures are dumps made by older commits' own startup code
(tests/fixtures/pre_alembic/README.md).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import psycopg2
import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlmodel import SQLModel

from app.migrate import SchemaAdoptionError, current_revision, head_revision, migrate
from app.schema_check import compare

FIXTURES = Path(__file__).parent / "fixtures" / "pre_alembic"
COUNTED = ("users", "curricula", "sessions", "activity_logs", "model_config")


@pytest.fixture
def engine(empty_database_url: str) -> Iterator[sa.Engine]:
    eng = sa.create_engine(empty_database_url)
    yield eng
    eng.dispose()


def _load(url: str, dump: Path) -> None:
    conn = psycopg2.connect(url)  # own connection: the dump empties search_path
    conn.autocommit = True
    conn.cursor().execute(dump.read_text())
    conn.close()


def _counts(engine: sa.Engine, tables=COUNTED) -> dict[str, int]:
    with engine.connect() as c:
        live = set(sa.inspect(c).get_table_names())
        return {
            t: c.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar_one()
            for t in tables
            if t in live
        }


def test_fresh_database_is_created_at_head(engine: sa.Engine) -> None:
    assert migrate(engine) == "created"
    with engine.connect() as c:
        assert current_revision(c) == head_revision()
        report = compare(c)
        assert report.ok, report.problems
        # The baseline is exactly what the models describe (autogenerate finds nothing).
        diff = compare_metadata(MigrationContext.configure(c), SQLModel.metadata)
        assert diff == [], diff
    assert migrate(engine) == "current"


@pytest.mark.parametrize("commit", ["8749f65", "309f6a8", "45eabf4"])
def test_pre_alembic_database_is_adopted_without_data_loss(
    commit: str, engine: sa.Engine, empty_database_url: str
) -> None:
    _load(empty_database_url, FIXTURES / f"{commit}.sql")
    before = _counts(engine)
    assert before["users"] == 2 and before["curricula"] == 1

    assert migrate(engine) == "adopted"

    assert _counts(engine) == before
    with engine.connect() as c:
        assert current_revision(c) == head_revision()
        report = compare(c)
        assert report.ok, report.problems
        emails = c.execute(sa.text("SELECT email FROM users ORDER BY id")).scalars().all()
        assert emails == ["admin@fixture.test", "learner@fixture.test"]
        title = c.execute(sa.text("SELECT title FROM curricula")).scalar_one()
        assert title == "Fixture course"
        uids = c.execute(sa.text("SELECT lesson_uid FROM lessons")).scalars().all()
        assert uids and all(uids), "legacy lesson-uid backfill did not run"
        # Revision 0002: the bare row's baked code defaults now inherit .env.
        prof, region = c.execute(
            sa.text("SELECT model_professor, bedrock_region FROM model_config")
        ).one()
        assert (prof, region) == ("", "")
    assert migrate(engine) == "current"  # idempotent: the second start does nothing


def test_drifted_pre_alembic_database_is_not_stamped(
    engine: sa.Engine, empty_database_url: str
) -> None:
    _load(empty_database_url, FIXTURES / "45eabf4.sql")
    with engine.begin() as c:  # drift adoption cannot repair: a column the models need
        c.execute(sa.text("ALTER TABLE curricula DROP COLUMN granularity"))
    before = _counts(engine)

    with pytest.raises(SchemaAdoptionError) as exc:
        migrate(engine)

    msg = str(exc.value)
    assert "missing column curricula.granularity" in msg
    assert "nothing was removed" in msg
    assert _counts(engine) == before
    with engine.connect() as c:
        assert "alembic_version" not in sa.inspect(c).get_table_names()


def test_drift_after_adoption_is_reported(engine: sa.Engine) -> None:
    migrate(engine)
    with engine.begin() as c:
        c.execute(
            sa.text(
                "ALTER TABLE budget_defaults ALTER COLUMN storage_quota_mb_default TYPE varchar"
            )
        )
        c.execute(sa.text("ALTER TABLE curricula ADD COLUMN stray integer"))
    with engine.connect() as c:
        report = compare(c)
    assert any("budget_defaults.storage_quota_mb_default" in p for p in report.problems)
    assert "extra column curricula.stray (unused, kept)" in report.notes


def test_legacy_column_steps_do_not_poison_each_other(
    engine: sa.Engine, empty_database_url: str
) -> None:
    """The old bug: one 'already exists' aborted the transaction and later adds were lost."""
    _load(empty_database_url, FIXTURES / "8749f65.sql")
    with engine.begin() as c:  # mfa columns exist, the announcement ones do not
        cols = {col["name"] for col in sa.inspect(c).get_columns("users")}
    assert "mfa_enabled" in cols and "banner_dismissed_version" not in cols
    migrate(engine)
    with engine.connect() as c:
        cols = {col["name"] for col in sa.inspect(c).get_columns("users")}
    assert {"show_new_user_popup", "banner_dismissed_version", "password_reset_token"} <= cols
