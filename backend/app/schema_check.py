"""Live database schema vs the models (Phase 03, ADR-0022).

Used by startup adoption (app/migrate.py), `./manage.sh health` and verify
check 2 (Phase 10). Run: cd backend && .venv/bin/python -m app.schema_check

Problems are differences the app cannot work with: a missing table or column,
an incompatible column type, a column the database keeps NOT NULL that the
model may leave empty, an enum label the database lacks, or a database that is
not at the Alembic head. Notes are differences that are harmless to the app
(extra tables/columns, TIMESTAMP with vs without time zone, a column that is
stricter in the model than in the database).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlmodel import SQLModel


@dataclass
class SchemaReport:
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _family(t: sa.types.TypeEngine) -> str:
    if isinstance(t, sa.Enum):  # model Enum and reflected postgresql.ENUM alike
        return "enum"
    return t._type_affinity.__name__ if t._type_affinity else type(t).__name__


def _compatible(model_t: sa.types.TypeEngine, db_t: sa.types.TypeEngine) -> bool:
    m, d = _family(model_t), _family(db_t)
    # An enum column stored as VARCHAR (or the reverse) still round-trips strings.
    return m == d or {m, d} == {"enum", "String"}


def db_enum_labels(conn: Connection) -> dict[str, list[str]]:
    rows = conn.execute(
        sa.text(
            "SELECT t.typname, e.enumlabel FROM pg_type t "
            "JOIN pg_enum e ON e.enumtypid = t.oid "
            "JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE n.nspname = current_schema() ORDER BY t.typname, e.enumsortorder"
        )
    )
    labels: dict[str, list[str]] = {}
    for name, label in rows:
        labels.setdefault(name, []).append(label)
    return labels


def model_enums() -> dict[str, list[str]]:
    """Named enum type -> labels the models may write (SQLAlchemy stores member names)."""
    from . import models  # noqa: F401  (registers every table)

    out: dict[str, list[str]] = {}
    for table in SQLModel.metadata.tables.values():
        for col in table.columns:
            if isinstance(col.type, sa.Enum) and col.type.name:
                out[col.type.name] = list(col.type.enums)
    return out


def compare(conn: Connection, check_revision: bool = True) -> SchemaReport:
    from . import models  # noqa: F401

    report = SchemaReport()
    insp = sa.inspect(conn)
    live_tables = set(insp.get_table_names())
    for name, table in sorted(SQLModel.metadata.tables.items()):
        if name not in live_tables:
            report.problems.append(f"missing table {name}")
            continue
        live = {c["name"]: c for c in insp.get_columns(name)}
        for col in table.columns:
            db = live.pop(col.name, None)
            where = f"{name}.{col.name}"
            if db is None:
                report.problems.append(f"missing column {where}")
                continue
            if not _compatible(col.type, db["type"]):
                report.problems.append(
                    f"column {where} is {db['type']} in the database, the model expects {col.type}"
                )
            elif isinstance(col.type, sa.DateTime) and bool(
                getattr(db["type"], "timezone", False)
            ) != bool(col.type.timezone):
                report.notes.append(f"column {where} is {db['type']} (model: {col.type})")
            if col.nullable and not db["nullable"] and not col.primary_key:
                report.problems.append(
                    f"column {where} is NOT NULL in the database but optional in the model"
                )
            elif not col.nullable and db["nullable"]:
                report.notes.append(f"column {where} allows NULL in the database")
        for extra in sorted(live):
            report.notes.append(f"extra column {name}.{extra} (unused, kept)")
    for extra in sorted(live_tables - set(SQLModel.metadata.tables) - {"alembic_version"}):
        report.notes.append(f"extra table {extra} (unused, kept)")

    live_enums = db_enum_labels(conn)
    for name, labels in sorted(model_enums().items()):
        if name not in live_enums:
            continue  # stored as VARCHAR or its table is missing: reported above
        missing = [label for label in labels if label not in live_enums[name]]
        if missing:
            report.problems.append(f"enum {name} lacks {', '.join(missing)}")

    if check_revision:
        from .migrate import current_revision, head_revision

        current, head = current_revision(conn), head_revision()
        if current != head:
            report.problems.append(
                f"database is at revision {current or 'none (not under Alembic)'}, code expects "
                f"{head}; restart the backend to migrate"
            )
    return report


def main() -> int:
    from .database import engine

    with engine.connect() as conn:
        report = compare(conn)
    for p in report.problems:
        print(f"PROBLEM: {p}")
    for n in report.notes:
        print(f"note: {n}")
    print("schema OK" if report.ok else f"schema has {len(report.problems)} problem(s)")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
