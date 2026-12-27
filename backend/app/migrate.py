"""Schema migrations at startup: Alembic owns the schema (Phase 03, ADR-0022).

`migrate()` brings any database to the Alembic head:

- empty database → `upgrade head` (the baseline creates everything);
- database with `alembic_version` → `upgrade head`;
- older database without `alembic_version` (pre-Alembic PATH) → adoption:
  create missing tables, run the legacy column adds once, each in its own
  transaction (`ADD COLUMN IF NOT EXISTS`), add missing enum labels, relax NOT
  NULL where the model allows NULL, run the legacy data backfills, then compare
  the live schema with the models. Only if nothing blocking remains is the
  baseline stamped; otherwise it stops with a message listing the differences.
  Adoption only adds or relaxes; it never drops or rewrites user data.

Replaces the old `migrations.py`, whose shared-transaction try/except aborted
on the first "already exists" and silently skipped every later column
(`InFailedSqlTransaction`, spec §10.2 R3).
"""

from __future__ import annotations

import logging
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection, Engine
from sqlmodel import SQLModel

log = logging.getLogger("path.migrate")

BACKEND = Path(__file__).resolve().parents[1]
BASELINE = "0001"
_LOCK_KEY = 0x41495655  # "AIVU": one migrator at a time per database

# Columns that pre-Alembic releases added at startup (the old migrations.py),
# plus columns added to the models without one. Applied only during adoption.
# Defaults are the values the old code shipped, except model_config, where ''
# means "inherit .env" (revision 0002, ADR-0023).
_LEGACY_COLUMNS: list[tuple[str, str, str]] = [
    ("users", "mfa_secret", "VARCHAR"),
    ("users", "mfa_enabled", "BOOLEAN NOT NULL DEFAULT false"),
    ("users", "password_reset_token", "VARCHAR"),
    ("users", "password_reset_expires_at", "TIMESTAMP"),
    ("users", "media_pref_voice", "VARCHAR NOT NULL DEFAULT ''"),
    ("users", "media_pref_speed", "DOUBLE PRECISION"),
    ("users", "media_pref_theme", "VARCHAR NOT NULL DEFAULT ''"),
    ("users", "media_pref_theme_overrides", "JSONB DEFAULT '{}'::jsonb"),
    ("users", "media_pref_detail_level", "VARCHAR NOT NULL DEFAULT ''"),
    ("users", "ai_budget_week", "VARCHAR NOT NULL DEFAULT ''"),
    ("users", "ai_curriculum_builds_limit", "INTEGER"),
    ("users", "ai_curriculum_builds_used", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "ai_slideshow_builds_limit", "INTEGER"),
    ("users", "ai_slideshow_builds_used", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "ai_video_builds_limit", "INTEGER"),
    ("users", "ai_video_builds_used", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "ai_test_generations_limit", "INTEGER"),
    ("users", "ai_test_generations_used", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "ai_professor_turns_limit", "INTEGER"),
    ("users", "ai_professor_turns_used", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "show_new_user_popup", "BOOLEAN NOT NULL DEFAULT true"),
    ("users", "banner_dismissed_version", "INTEGER NOT NULL DEFAULT 0"),
    ("sessions", "session_type", "VARCHAR NOT NULL DEFAULT 'general'"),
    ("lessons", "edited", "BOOLEAN NOT NULL DEFAULT false"),
    ("lessons", "lesson_uid", "VARCHAR"),
    ("assessments", "suppressed", "BOOLEAN NOT NULL DEFAULT false"),
    ("assessments", "parent_id", "INTEGER REFERENCES assessments(id)"),
    ("assessments", "action_origin", "VARCHAR"),
    ("assessments", "generation_params", "JSONB"),
    ("model_config", "provider_professor", "VARCHAR"),
    ("model_config", "provider_fast", "VARCHAR"),
    ("model_config", "provider_embed", "VARCHAR"),
    ("model_config", "bedrock_model_professor", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_model_fast", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_model_embed", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_region", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_access_key", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_secret_key", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_extra_professor", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_extra_fast", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_extra_embed", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "bedrock_max_tokens_professor", "INTEGER"),
    ("model_config", "bedrock_max_tokens_fast", "INTEGER"),
    ("model_config", "embed_serving_provider", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "embed_serving_model", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "provider_speech", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "speech_voice_piper", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "speech_voice_xtts", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "speech_voice_polly", "VARCHAR NOT NULL DEFAULT ''"),
    ("model_config", "polly_engine", "VARCHAR NOT NULL DEFAULT ''"),
]
_LEGACY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_sessions_session_type ON sessions (session_type)",
    "CREATE INDEX IF NOT EXISTS ix_lessons_lesson_uid ON lessons (lesson_uid)",
    "CREATE INDEX IF NOT EXISTS ix_assessments_parent_id ON assessments (parent_id)",
]
# Value-conditional backfills the old code ran at every start (now once): a row
# still at the value that shipped as the hardcoded default starts inheriting
# (budgets: BudgetDefaults; providers: .env); a customised value is kept.
_LEGACY_BACKFILLS = [
    ("users", "storage_quota_mb", 8192),
    ("users", "ai_curriculum_builds_limit", 2),
    ("users", "ai_slideshow_builds_limit", 2),
    ("users", "ai_video_builds_limit", 2),
    ("users", "ai_test_generations_limit", 10),
    ("users", "ai_professor_turns_limit", 100),
    ("model_config", "provider_professor", "ollama"),
    ("model_config", "provider_fast", "ollama"),
    ("model_config", "provider_embed", "ollama"),
]


class SchemaAdoptionError(RuntimeError):
    """The database differs from the models in a way adoption will not fix."""


def alembic_config(connection: Connection | None = None) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(conn: Connection) -> str | None:
    return MigrationContext.configure(conn).get_current_revision()


def _step(conn: Connection, sql: str, params: dict | None = None) -> None:
    """One statement, one transaction: a failure cannot poison the next step."""
    if conn.in_transaction():
        conn.commit()  # close the read transaction an inspector call auto-began
    with conn.begin():
        conn.execute(sa.text(sql), params or {})


def _adopt(conn: Connection) -> None:
    from .schema_check import compare, db_enum_labels, model_enums

    log.info("Adopting a pre-Alembic database (additive only; no data is removed)")
    with conn.begin():
        SQLModel.metadata.create_all(conn)  # missing tables only; never alters
    live = sa.inspect(conn)
    tables = set(live.get_table_names())
    for table, column, ddl in _LEGACY_COLUMNS:
        if table in tables:
            _step(conn, f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")
    for sql in _LEGACY_INDEXES:
        _step(conn, sql)
    live_enums = db_enum_labels(conn)
    for name, labels in model_enums().items():
        for label in labels:
            if name in live_enums and label not in live_enums[name]:
                _step(conn, f"ALTER TYPE {name} ADD VALUE IF NOT EXISTS '{label}'")
    # Relax NOT NULL where the model allows NULL (the old nullable_* migrations,
    # and JSON columns older code created NOT NULL). Loosening loses nothing.
    live = sa.inspect(conn)
    for name, table in SQLModel.metadata.tables.items():
        db_cols = {c["name"]: c for c in live.get_columns(name)}
        for col in table.columns:
            db = db_cols.get(col.name)
            if db and col.nullable and not db["nullable"] and not col.primary_key:
                _step(conn, f"ALTER TABLE {name} ALTER COLUMN {col.name} DROP NOT NULL")
    for table, column, default in _LEGACY_BACKFILLS:
        _step(conn, f"UPDATE {table} SET {column} = NULL WHERE {column} = :v", {"v": default})

    report = compare(conn, check_revision=False)
    for note in report.notes:
        log.info("schema note: %s", note)
    # Adoption stamps the baseline and the upgrade that follows adds what later
    # revisions add, so those columns are expected to be missing here.
    later = {f"missing column {t}.{c}" for t, c in _added_after_baseline()}
    report.problems = [p for p in report.problems if p not in later]
    if not report.ok:
        raise SchemaAdoptionError(
            "This database was created by an older PATH and differs from what this version "
            "expects, so it was not adopted (nothing was removed; tables and columns that "
            "were missing have been added). Differences:\n  - "
            + "\n  - ".join(report.problems)
            + "\nRestore a backup made by the older version, or report this with the list "
            "above (docs/guides/UPGRADING.md)."
        )
    _backfill_lesson_uids(conn)
    command.stamp(alembic_config(conn), BASELINE)
    conn.commit()
    log.info("Pre-Alembic database adopted and stamped at baseline %s", BASELINE)


def _added_after_baseline() -> list[tuple[str, str]]:
    """(table, column) pairs added by revisions after the baseline: each such
    revision lists them in ``ADDED_COLUMNS`` (the adoption tests fail if one
    forgets, because the old fixtures then report the column as missing)."""
    scripts = ScriptDirectory.from_config(alembic_config())
    return [
        pair
        for rev in scripts.walk_revisions(base=BASELINE, head="heads")
        if rev.revision != BASELINE
        for pair in getattr(rev.module, "ADDED_COLUMNS", ())
    ]


def _backfill_lesson_uids(conn: Connection) -> None:
    """Stamp uids onto lesson specs and rows by position (old migrations.py, once)."""
    from sqlalchemy.orm.attributes import flag_modified
    from sqlmodel import Session, select

    from .lesson_identity import ensure_lesson_uids, lesson_uid_positions
    from .models import Curriculum, Lesson

    with Session(bind=conn) as db:
        for curr in db.exec(select(Curriculum)).all():
            if ensure_lesson_uids(curr.structure):
                flag_modified(curr, "structure")
                db.add(curr)
            uid_by_pos = {pos: uid for uid, pos in lesson_uid_positions(curr.structure).items()}
            rows = db.exec(
                select(Lesson).where(
                    Lesson.curriculum_id == curr.id,
                    Lesson.lesson_uid.is_(None),  # type: ignore[union-attr]
                )
            ).all()
            for row in rows:
                uid = uid_by_pos.get((row.module_idx, row.lesson_idx))
                if uid:
                    row.lesson_uid = uid
                    db.add(row)
        db.commit()


def migrate(engine: Engine | None = None) -> str:
    """Bring the database to the Alembic head. Returns what happened:
    ``created`` | ``adopted`` | ``upgraded`` | ``current``."""
    from . import models  # noqa: F401  (registers every table)

    if engine is None:
        from .database import engine
    with engine.connect() as conn:
        conn.execute(sa.text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_KEY})
        conn.commit()
        try:
            tables = set(sa.inspect(conn).get_table_names())
            conn.commit()
            head = head_revision()
            if "alembic_version" in tables:
                before = current_revision(conn)
                action = "current" if before == head else "upgraded"
            elif tables & set(SQLModel.metadata.tables):
                _adopt(conn)
                action = "adopted"
            else:
                action = "created"
            command.upgrade(alembic_config(conn), "head")
            conn.commit()
        finally:
            conn.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
            conn.commit()
    log.info("Database schema %s (revision %s)", action, head)
    return action
