"""OpenAI-compatible provider and CPU embedder fields (Phase 04, ADR-0025, ADR-0009).

Additive only: new model_config columns, all '' ("inherit .env", ADR-0023), so
existing rows keep their behaviour and a bare row still follows .env.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22 16:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Read by app.migrate: adopting a pre-Alembic database checks it against the
# baseline, so columns a later revision adds are expected to be missing then.
ADDED_COLUMNS = tuple(
    ("model_config", name)
    for name in (
        "openai_compat_preset",
    "openai_compat_base_url",
    "openai_compat_api_key",
    "openai_compat_model_professor",
    "openai_compat_model_fast",
    "openai_compat_model_embed",
        "fastembed_model",
    )
)


def upgrade() -> None:
    for table, name in ADDED_COLUMNS:
        op.add_column(
            table,
            sa.Column(name, sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default=""),
        )


def downgrade() -> None:
    raise NotImplementedError("Downgrades are not supported; restore a backup instead.")
