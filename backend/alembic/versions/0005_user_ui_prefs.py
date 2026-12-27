"""Per-user display preferences: theme and Visibility Boost (Phase 13, ADR-0035).

Additive only: one JSONB column with an empty-object default, so existing users keep the
dark theme until they choose otherwise.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22 23:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Read by app.migrate: adopting a pre-Alembic database checks it against the baseline.
ADDED_COLUMNS = (("users", "ui_prefs"),)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("ui_prefs", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    raise NotImplementedError("Downgrades are not supported; restore a backup instead.")
