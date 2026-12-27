"""Runnable check: embed-lane provider config (docs/history/DEPLOYMENT_PLAN §9 Phase 0, item 1).

Before this fix, ``router.py``'s fallback dict hardcoded
``"provider_embed": "ollama"`` with no setting behind it — a Bedrock-only box
(no Ollama installed) would silently resolve the embed lane to Ollama anyway,
so ingestion/RAG/curriculum-from-sources would fail while chat kept working.

Asserts the router's resolved embed provider follows the new
``bedrock_provider_embed`` setting rather than a hardcoded default, exactly
like the existing professor/fast lanes. Temporarily blanks any persisted
``ModelConfig`` row's ``provider_embed`` (DB still wins over env when set —
that precedence bug is Phase 0 item 2, not this one) so the env fallback is
what's actually under test, and restores it afterward.

Run: cd backend && .venv/bin/python tests/checks/test_embed_provider_config.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlmodel import Session, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.models import ModelConfig  # noqa: E402
from app.providers.base import ModelRole  # noqa: E402
from app.providers.router import invalidate_model_cache, resolve_provider_model  # noqa: E402


def main() -> None:
    with Session(engine) as db:
        row = db.exec(select(ModelConfig)).first()
        original_provider_embed = row.provider_embed if row else None

        try:
            if row is not None:
                row.provider_embed = ""
                db.add(row)
                db.commit()

            original_setting = settings.bedrock_provider_embed
            try:
                settings.bedrock_provider_embed = "bedrock"
                invalidate_model_cache()
                provider, _model = resolve_provider_model(ModelRole.embed)
                assert (
                    provider == "bedrock"
                ), f"expected env fallback to route embed to bedrock, got {provider!r}"

                settings.bedrock_provider_embed = "ollama"
                invalidate_model_cache()
                provider, _model = resolve_provider_model(ModelRole.embed)
                assert (
                    provider == "ollama"
                ), f"expected env fallback to route embed to ollama, got {provider!r}"
            finally:
                settings.bedrock_provider_embed = original_setting
                invalidate_model_cache()
        finally:
            if row is not None:
                row.provider_embed = original_provider_embed
                db.add(row)
                db.commit()
            invalidate_model_cache()

    print("OK: embed-lane provider resolves from bedrock_provider_embed, not a hardcoded default.")


if __name__ == "__main__":
    main()
