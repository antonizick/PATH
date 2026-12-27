"""Router config precedence for every field (Phase 03 task 6, ADR-0023; feeds verify check 13).

Contract: a value set in the model_config row wins; an empty/NULL field, a bare
row (what opening Admin -> Model Router creates) or no row at all falls back to
.env. Supersedes tests/checks/test_provider_config_precedence.py, which covered
only the three provider fields.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from sqlmodel import Session

from app import database
from app.config import settings
from app.migrate import migrate
from app.models import ModelConfig
from app.providers import router
from app.providers.base import ModelRole

# (row column, Settings attribute, resolved-config key, value the row sets, value .env sets)
FIELDS = [
    ("model_professor", "model_professor", "professor", "row-prof", "env-prof"),
    ("model_fast", "model_fast", "fast", "row-fast", "env-fast"),
    ("model_embed", "model_embed", "embed", "row-embed", "env-embed"),
    ("model_pin", "model_pin", "pin", "row-pin", "env-pin"),
    ("provider_professor", "bedrock_provider_professor", "provider_professor", "bedrock", "ollama"),
    ("provider_fast", "bedrock_provider_fast", "provider_fast", "ollama", "bedrock"),
    ("provider_embed", "bedrock_provider_embed", "provider_embed", "bedrock", "ollama"),
    ("bedrock_model_professor", "bedrock_model_professor", "bedrock_model_professor", "r-bp", "e-bp"),
    ("bedrock_model_fast", "bedrock_model_fast", "bedrock_model_fast", "r-bf", "e-bf"),
    ("bedrock_model_embed", "bedrock_model_embed", "bedrock_model_embed", "r-be", "e-be"),
    ("bedrock_region", "bedrock_region", "bedrock_region", "eu-west-1", "ap-south-1"),
    ("bedrock_access_key", "bedrock_access_key", "bedrock_access_key", "row-ak", "env-ak"),
    ("bedrock_secret_key", "bedrock_secret_key", "bedrock_secret_key", "row-sk", "env-sk"),
    ("provider_speech", "speech_provider", "provider_speech", "polly", "xtts"),
    ("speech_voice_piper", "piper_voice", "speech_voice_piper", "row-voice", "env-voice"),
    ("speech_voice_xtts", "xtts_reference", "speech_voice_xtts", "row.wav", "env.wav"),
    ("speech_voice_polly", "polly_voice", "speech_voice_polly", "Brian", "Amy"),
    ("polly_engine", "polly_engine", "polly_engine", "standard", "generative"),
    ("embed_serving_provider", "embed_serving_provider", "embed_serving_provider", "bedrock",
     "ollama"),
    ("embed_serving_model", "embed_serving_model", "embed_serving_model", "row-es", "env-es"),
    # Phase 04 (ADR-0025, ADR-0009)
    ("openai_compat_preset", "openai_compat_preset", "openai_compat_preset", "openai", "custom"),
    ("openai_compat_base_url", "openai_compat_base_url", "openai_compat_base_url", "http://row/v1",
     "http://env/v1"),
    ("openai_compat_api_key", "openai_compat_api_key", "openai_compat_api_key", "row-ck", "env-ck"),
    ("openai_compat_model_professor", "openai_compat_model_professor",
     "openai_compat_model_professor", "row/p", "env/p"),
    ("openai_compat_model_fast", "openai_compat_model_fast", "openai_compat_model_fast", "row/f",
     "env/f"),
    ("openai_compat_model_embed", "openai_compat_model_embed", "openai_compat_model_embed", "row/e",
     "env/e"),
    ("fastembed_model", "fastembed_model", "fastembed_model", "row/fe", "env/fe"),
    # Phase 08 (ADR-0029): premium voice. The two floats inherit when the row holds NULL.
    ("speech_model_openrouter", "speech_model_openrouter", "speech_model_openrouter", "row/m",
     "env/m"),
    ("speech_voice_openrouter", "speech_voice_openrouter", "speech_voice_openrouter", "row-v",
     "env-v"),
    ("speech_model_elevenlabs", "speech_model_elevenlabs", "speech_model_elevenlabs", "row_m",
     "env_m"),
    ("speech_voice_elevenlabs", "speech_voice_elevenlabs", "speech_voice_elevenlabs", "row-ev",
     "env-ev"),
    ("elevenlabs_api_key", "elevenlabs_api_key", "elevenlabs_api_key", "row-xk", "env-xk"),
    ("speech_daily_cap_usd", "premium_voice_daily_cap_usd", "speech_daily_cap_usd", 0.5, 3.0),
    ("piper_length_scale", "piper_length_scale", "piper_length_scale", 1.25, 0.9),
]  # fmt: skip


@pytest.fixture
def db(empty_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    eng = sa.create_engine(empty_database_url)
    migrate(eng)
    monkeypatch.setattr(database, "engine", eng)  # the router reads app.database.engine
    for _, attr, _, _, env_value in FIELDS:
        monkeypatch.setattr(settings, attr, env_value)
    router.invalidate_model_cache()
    with Session(eng) as s:
        yield s
    router.invalidate_model_cache()
    eng.dispose()


def _resolved() -> dict:
    router.invalidate_model_cache()
    return router._model_config()


def test_no_row_uses_env(db: Session) -> None:
    cfg = _resolved()
    for _, _, key, _, env_value in FIELDS:
        assert cfg[key] == env_value, key


def test_bare_row_still_uses_env(db: Session) -> None:
    """The defect: a bare ModelConfig() baked code defaults that outranked .env forever."""
    db.add(ModelConfig())
    db.commit()
    cfg = _resolved()
    for _, _, key, _, env_value in FIELDS:
        assert cfg[key] == env_value, f"{key}: a bare row must defer to .env"


def test_set_row_wins_over_env(db: Session) -> None:
    row = ModelConfig(**{col: row_value for col, _, _, row_value, _ in FIELDS})
    db.add(row)
    db.commit()
    cfg = _resolved()
    for _, _, key, row_value, _ in FIELDS:
        assert cfg[key] == row_value, f"{key}: an explicit row value must win"


def test_resolvers_follow_the_row_then_env(db: Session) -> None:
    db.add(ModelConfig(provider_professor="bedrock", bedrock_model_professor="r-bp"))
    db.commit()
    router.invalidate_model_cache()
    assert router.resolve_provider_model(ModelRole.professor) == ("bedrock", "r-bp")
    # fast: row empty -> .env says bedrock with model e-bf
    assert router.resolve_provider_model(ModelRole.fast) == ("bedrock", "e-bf")
    # embed: .env says ollama; the pin never applies to embeddings
    assert router.resolve_provider_model(ModelRole.embed) == ("ollama", "env-embed")
    assert router.resolve_speech() == ("xtts", "env.wav")


def test_admin_view_shows_effective_values(db: Session) -> None:
    from app.routers.admin import _router_config

    row = ModelConfig(model_fast="row-fast")
    db.add(row)
    db.commit()
    router.invalidate_model_cache()
    view = _router_config(row)
    assert view["model_fast"] == "row-fast"
    assert view["model_professor"] == "env-prof"  # never a blank or a stale code default
    assert view["bedrock_region"] == "ap-south-1"
    assert "bedrock_secret_key" not in view and view["bedrock_secret_set"] is False


def test_openai_compat_lane_resolution(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """openai_compat routes per lane; a blank model uses the preset's Best value
    pick; OPENROUTER_API_KEY applies to the openrouter preset only."""
    from app.providers import recommendations

    monkeypatch.setattr(settings, "openai_compat_api_key", "")
    monkeypatch.setattr(settings, "openrouter_api_key", "env-or-key")
    db.add(
        ModelConfig(
            provider_professor="openai_compat",
            provider_fast="openai_compat",
            openai_compat_preset="openrouter",
            openai_compat_model_professor="",
            openai_compat_model_fast="vendor/chosen",
        )
    )
    db.commit()
    monkeypatch.setattr(settings, "openai_compat_model_professor", "")
    router.invalidate_model_cache()
    pick = recommendations.default_model("openrouter", "professor")
    assert pick, "the data file must carry an OpenRouter Best value pick"
    assert router.resolve_provider_model(ModelRole.professor) == ("openai_compat", pick)
    assert router.resolve_provider_model(ModelRole.fast) == ("openai_compat", "vendor/chosen")
    assert router._model_config()["openai_compat_api_key"] == "env-or-key"
    # another preset never inherits the OpenRouter key
    db.execute(sa.update(ModelConfig).values(openai_compat_preset="custom"))
    db.commit()
    assert _resolved()["openai_compat_api_key"] == ""


def test_unknown_or_embed_only_provider_degrades(db: Session) -> None:
    db.add(
        ModelConfig(
            provider_professor="fastembed",
            provider_fast="nonsense",
            provider_embed="fastembed",
            fastembed_model="BAAI/bge-small-en-v1.5",
        )
    )
    db.commit()
    router.invalidate_model_cache()
    assert router.resolve_provider_model(ModelRole.professor)[0] == "ollama"
    assert router.resolve_provider_model(ModelRole.fast)[0] == "ollama"
    assert router.resolve_provider_model(ModelRole.embed) == ("fastembed", "BAAI/bge-small-en-v1.5")
    assert router.configured_embed() == ("fastembed", "BAAI/bge-small-en-v1.5")
