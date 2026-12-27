"""Router fields inherit .env unless chosen (ADR-0023). Data only; no schema change.

Before this revision a bare ModelConfig() row, created by merely opening Admin
-> Model Router, baked the code defaults (e.g. model_professor 'qwen3.6:27b')
into the database, where they outranked .env for good. The model now defaults
these columns to '' ("inherit .env"). This backfills existing rows the same
value-conditional way the old provider/budget migrations did: a column still
holding the value that shipped as the code default becomes '', so .env applies;
any other value is an admin's choice and is kept.

Not touched: model_embed and embed_serving_* (changing them re-embeds or
re-points the vector store, so an existing value stays authoritative), keys,
pin and the per-lane advanced overrides (they never had a non-empty default).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22 15:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# column -> every value earlier releases shipped as its code default
SHIPPED_DEFAULTS: dict[str, tuple[str, ...]] = {
    "model_professor": ("qwen3.6:27b",),
    "model_fast": ("qwen3-30b-a3b", "qwen3.5:latest"),
    "bedrock_model_professor": ("us.anthropic.claude-sonnet-5",),
    "bedrock_model_fast": (
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        "us.anthropic.claude-haiku-4-5",  # the invalid short alias older rows carry
    ),
    "bedrock_model_embed": ("amazon.titan-embed-text-v2:0",),
    "bedrock_region": ("us-east-1",),
    "provider_speech": ("piper",),
    "speech_voice_piper": ("en_GB-alan-medium",),
    "speech_voice_polly": ("Joanna",),
    "polly_engine": ("neural",),
}


def upgrade() -> None:
    for column, values in SHIPPED_DEFAULTS.items():
        op.execute(
            sa.text(f"UPDATE model_config SET {column} = '' WHERE {column} = ANY(:v)").bindparams(
                v=list(values)
            )
        )


def downgrade() -> None:
    pass  # data only: reset columns keep following .env, which is the intended state
