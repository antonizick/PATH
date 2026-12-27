"""Premium narration voice: router fields and the spending ledger (Phase 08, ADR-0029).

Additive only. New model_config columns follow ADR-0023 ("" or NULL inherits .env), so
existing rows keep their behaviour; ``speech_spend`` is the premium voice's own ledger.
An existing install keeps whatever Piper voice it had chosen.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22 17:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TEXT = (
    "speech_model_openrouter",
    "speech_voice_openrouter",
    "speech_model_elevenlabs",
    "speech_voice_elevenlabs",
    "elevenlabs_api_key",
)
_FLOAT = ("speech_daily_cap_usd", "piper_length_scale")

# Read by app.migrate: adopting a pre-Alembic database checks it against the baseline.
ADDED_COLUMNS = tuple(("model_config", name) for name in (*_TEXT, *_FLOAT))


def upgrade() -> None:
    for name in _TEXT:
        op.add_column(
            "model_config",
            sa.Column(name, sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default=""),
        )
    for name in _FLOAT:
        op.add_column("model_config", sa.Column(name, sa.Float(), nullable=True))
    # Adopting a pre-Alembic database runs create_all first, which already made the table.
    if not sa.inspect(op.get_bind()).has_table("speech_spend"):
        op.create_table(
            "speech_spend",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("engine", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("model", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("chars", sa.Integer(), nullable=False),
            sa.Column("usd", sa.Float(), nullable=False),
            sa.Column("note", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_speech_spend_created_at"), "speech_spend", ["created_at"])


def downgrade() -> None:
    raise NotImplementedError("Downgrades are not supported; restore a backup instead.")
