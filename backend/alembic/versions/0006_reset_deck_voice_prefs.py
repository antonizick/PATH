"""Reset saved presentation voices once, so everyone starts on the Settings voice (Phase 16d).

ADR-0042: the presentation Voice list now opens on "Settings default", which follows
Admin -> Narration at build time. A pick saved before this (often ``piper:<the .env
voice>``, the only option the old list had) would otherwise keep hiding the voice the
admin chose. Data only: ``users.media_pref_voice`` becomes ``''`` (the Settings
default); no other column is touched and no schema changes.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-24 08:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE users SET media_pref_voice = '' WHERE media_pref_voice <> ''"))


def downgrade() -> None:
    # A no-op on purpose: the old picks are not kept, and nothing breaks without them.
    # Each user simply picks a voice again in Learn -> Presentations if they want one.
    pass
