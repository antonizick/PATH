"""Runtime model router.

Maps a logical role → (provider, model) from the persisted ModelConfig row
(.env is the fallback), and hands back a live provider instance. Short-TTL
cached; ``invalidate_model_cache()`` makes Admin edits instant.
"""

import time
from threading import Lock
from typing import Any, Optional

from ..config import settings
from .base import ModelRole
from .bedrock import BedrockProvider
from .cpu_embed import CpuEmbedProvider
from .ollama import OllamaProvider
from .openai_compat import OpenAICompatProvider

_CFG_TTL = 10.0
_cfg_cache: Optional[tuple[float, dict[str, Any]]] = None
_cfg_lock = Lock()

# Every provider name a lane may resolve to. "fastembed" (the built-in CPU
# embedder, ADR-0009) is valid on the embed lane only.
CHAT_PROVIDERS = ("ollama", "bedrock", "openai_compat")
EMBED_PROVIDERS = (*CHAT_PROVIDERS, "fastembed")

_ollama = OllamaProvider()
_cpu_embed = CpuEmbedProvider()
# Cache the Bedrock client keyed by its credentials so we rebuild only when
# region/keys change (boto3 client construction isn't free).
_bedrock_cache: Optional[tuple[tuple, BedrockProvider]] = None
# Same for the OpenAI-compatible client: it remembers per-model reasoning/JSON
# quirks it learned, so rebuild only when the server or key changes.
_compat_cache: Optional[tuple[tuple, OpenAICompatProvider]] = None


def invalidate_model_cache() -> None:
    """Drop cached config + Bedrock client so the next resolve re-reads the DB."""
    global _cfg_cache, _bedrock_cache, _compat_cache
    with _cfg_lock:
        _cfg_cache = None
        _bedrock_cache = None
        _compat_cache = None


def _model_config() -> dict[str, Any]:
    """Resolved router config: persisted ModelConfig row over .env fallback.

    Empty DB strings fall back to settings. Never raises — a config read must
    not break generation.
    """
    global _cfg_cache
    now = time.monotonic()
    with _cfg_lock:
        if _cfg_cache and now - _cfg_cache[0] < _CFG_TTL:
            return _cfg_cache[1]

    cfg: dict[str, Any] = {
        "professor": settings.model_professor,
        "fast": settings.model_fast,
        "embed": settings.model_embed,
        "pin": settings.model_pin or None,
        "provider_professor": settings.bedrock_provider_professor or "ollama",
        "provider_fast": settings.bedrock_provider_fast or "ollama",
        "provider_embed": settings.bedrock_provider_embed or "ollama",  # configured embed lane
        # Speech lane — piper is the default because it is bundled, CPU-only and
        # runs on any host. See docs/history/LESSON_MEDIA_PLAN Phase 7.
        "provider_speech": settings.speech_provider or "piper",
        "speech_voice_piper": settings.piper_voice,
        "speech_voice_xtts": settings.xtts_reference,
        "speech_voice_polly": settings.polly_voice,
        "polly_engine": settings.polly_engine,
        # Premium voice (ADR-0029): off unless provider_speech is openrouter/elevenlabs.
        "speech_model_openrouter": settings.speech_model_openrouter,
        "speech_voice_openrouter": settings.speech_voice_openrouter,
        "speech_model_elevenlabs": settings.speech_model_elevenlabs,
        "speech_voice_elevenlabs": settings.speech_voice_elevenlabs,
        "elevenlabs_api_key": settings.elevenlabs_api_key,
        "speech_daily_cap_usd": settings.premium_voice_daily_cap_usd,
        "piper_length_scale": settings.piper_length_scale,
        "bedrock_model_professor": settings.bedrock_model_professor,
        "bedrock_model_fast": settings.bedrock_model_fast,
        "bedrock_model_embed": settings.bedrock_model_embed,
        "bedrock_region": settings.bedrock_region,
        "bedrock_access_key": settings.bedrock_access_key,
        "bedrock_secret_key": settings.bedrock_secret_key,
        # Advanced per-lane overrides — DB-only, no .env fallback (admin-set).
        "bedrock_extra_professor": "",
        "bedrock_extra_fast": "",
        "bedrock_extra_embed": "",
        "bedrock_max_tokens_professor": None,
        "bedrock_max_tokens_fast": None,
        # OpenAI-compatible provider (ADR-0025). The key is resolved below, once
        # the preset is known (OPENROUTER_API_KEY applies to that preset only).
        "openai_compat_preset": settings.openai_compat_preset or "openrouter",
        "openai_compat_base_url": settings.openai_compat_base_url,
        "openai_compat_api_key": settings.openai_compat_api_key,
        "openai_compat_model_professor": settings.openai_compat_model_professor,
        "openai_compat_model_fast": settings.openai_compat_model_fast,
        "openai_compat_model_embed": settings.openai_compat_model_embed,
        "fastembed_model": settings.fastembed_model,
        # Phase C: what the vector store is currently populated with.
        "embed_serving_provider": settings.embed_serving_provider or "ollama",
        "embed_serving_model": settings.embed_serving_model or "nomic-embed-text",
    }
    try:
        from sqlmodel import Session, select

        from ..database import engine
        from ..models import ModelConfig

        with Session(engine) as s:
            row = s.exec(select(ModelConfig)).first()
        if row:
            cfg["professor"] = row.model_professor or cfg["professor"]
            cfg["fast"] = row.model_fast or cfg["fast"]
            cfg["embed"] = row.model_embed or cfg["embed"]
            cfg["pin"] = (row.model_pin or None) or cfg["pin"]
            cfg["provider_professor"] = row.provider_professor or cfg["provider_professor"]
            cfg["provider_fast"] = row.provider_fast or cfg["provider_fast"]
            cfg["provider_embed"] = row.provider_embed or cfg["provider_embed"]
            cfg["bedrock_model_professor"] = (
                row.bedrock_model_professor or cfg["bedrock_model_professor"]
            )
            cfg["bedrock_model_fast"] = row.bedrock_model_fast or cfg["bedrock_model_fast"]
            cfg["bedrock_model_embed"] = row.bedrock_model_embed or cfg["bedrock_model_embed"]
            cfg["bedrock_region"] = row.bedrock_region or cfg["bedrock_region"]
            cfg["bedrock_access_key"] = row.bedrock_access_key or cfg["bedrock_access_key"]
            cfg["bedrock_secret_key"] = row.bedrock_secret_key or cfg["bedrock_secret_key"]
            cfg["bedrock_extra_professor"] = row.bedrock_extra_professor or ""
            cfg["bedrock_extra_fast"] = row.bedrock_extra_fast or ""
            cfg["bedrock_extra_embed"] = row.bedrock_extra_embed or ""
            cfg["bedrock_max_tokens_professor"] = row.bedrock_max_tokens_professor
            cfg["bedrock_max_tokens_fast"] = row.bedrock_max_tokens_fast
            cfg["provider_speech"] = row.provider_speech or cfg["provider_speech"]
            cfg["speech_voice_piper"] = row.speech_voice_piper or cfg["speech_voice_piper"]
            cfg["speech_voice_xtts"] = row.speech_voice_xtts or cfg["speech_voice_xtts"]
            cfg["speech_voice_polly"] = row.speech_voice_polly or cfg["speech_voice_polly"]
            cfg["polly_engine"] = row.polly_engine or cfg["polly_engine"]
            for key in (
                "speech_model_openrouter",
                "speech_voice_openrouter",
                "speech_model_elevenlabs",
                "speech_voice_elevenlabs",
                "elevenlabs_api_key",
            ):
                cfg[key] = getattr(row, key, "") or cfg[key]
            for key in ("speech_daily_cap_usd", "piper_length_scale"):
                value = getattr(row, key, None)
                cfg[key] = value if value is not None else cfg[key]
            cfg["embed_serving_provider"] = (
                row.embed_serving_provider or cfg["embed_serving_provider"]
            )
            cfg["embed_serving_model"] = row.embed_serving_model or cfg["embed_serving_model"]
            for key in (
                "openai_compat_preset",
                "openai_compat_base_url",
                "openai_compat_api_key",
                "openai_compat_model_professor",
                "openai_compat_model_fast",
                "openai_compat_model_embed",
                "fastembed_model",
            ):
                cfg[key] = getattr(row, key, "") or cfg[key]
    except Exception:  # noqa: BLE001 — config read must never break generation
        pass

    if not cfg["openai_compat_api_key"] and cfg["openai_compat_preset"] == "openrouter":
        cfg["openai_compat_api_key"] = settings.openrouter_api_key

    with _cfg_lock:
        _cfg_cache = (now, cfg)
    return cfg


def resolve_provider_model(role: ModelRole) -> tuple[str, str]:
    """Role → (provider_name, model_id), honouring provider selection + pin."""
    cfg = _model_config()
    provider = cfg[f"provider_{role.value}"] or "ollama"
    allowed = EMBED_PROVIDERS if role == ModelRole.embed else CHAT_PROVIDERS
    if provider not in allowed:
        provider = "ollama"  # admin.py refuses these; an old .env value degrades safely

    if provider == "bedrock":
        return "bedrock", cfg[f"bedrock_model_{role.value}"]
    if provider == "openai_compat":
        from .recommendations import default_model

        model = cfg[f"openai_compat_model_{role.value}"] or default_model(
            cfg["openai_compat_preset"], role.value
        )
        return "openai_compat", model
    if provider == "fastembed":
        return "fastembed", cfg["fastembed_model"]

    # Ollama: pin overrides per-role model (avoids 27b<->30b swap), except embed.
    if cfg["pin"] and role != ModelRole.embed:
        return "ollama", cfg["pin"]
    return "ollama", cfg[role.value]


def resolve_speech() -> tuple[str, str]:
    """Speech lane → (engine, voice), from the Admin model router.

    Engine is ``piper`` | ``openrouter`` | ``elevenlabs`` | ``xtts`` | ``polly``. The
    voice string is whatever that engine needs: a Piper model name, a premium voice
    name or id, an XTTS reference clip, or a Polly voice id. Never raises: a bad
    config falls back to Piper, which is bundled and always present.
    """
    cfg = _model_config()
    engine = (cfg.get("provider_speech") or "piper").lower()
    if engine not in SPEECH_ENGINES:
        engine = "piper"
    voice = cfg.get(f"speech_voice_{engine}") or ""
    return engine, voice


def resolve_speech_piper() -> str:
    """The Piper voice chosen in Admin -> Narration, whichever lane is active."""
    return _model_config().get("speech_voice_piper") or ""


SPEECH_ENGINES = ("piper", "openrouter", "elevenlabs", "xtts", "polly")
PREMIUM_ENGINES = ("openrouter", "elevenlabs")


def premium_voice_settings() -> dict[str, Any]:
    """What the premium voice needs, resolved (ADR-0029). Keys never leave the server.

    The OpenRouter key is the one the AI provider uses, and only when that provider
    is the openrouter preset: a key typed for another server is never sent to OpenRouter.
    """
    cfg = _model_config()
    openrouter_ok = cfg["openai_compat_preset"] == "openrouter"
    return {
        "engine": (cfg.get("provider_speech") or "piper").lower(),
        "openrouter": {
            "model": cfg["speech_model_openrouter"],
            "voice": cfg["speech_voice_openrouter"],
            "key": cfg["openai_compat_api_key"] if openrouter_ok else "",
            "preset_ok": openrouter_ok,
        },
        "elevenlabs": {
            "model": cfg["speech_model_elevenlabs"],
            "voice": cfg["speech_voice_elevenlabs"],
            "key": cfg["elevenlabs_api_key"],
        },
        "cap_usd": float(cfg["speech_daily_cap_usd"]),
        "length_scale": float(cfg["piper_length_scale"]),
    }


def polly_settings() -> dict[str, Any]:
    """Credentials + engine for the Polly client. Shares the Bedrock creds."""
    cfg = _model_config()
    return {
        "region": cfg["bedrock_region"],
        "access_key": cfg["bedrock_access_key"],
        "secret_key": cfg["bedrock_secret_key"],
        "engine": cfg.get("polly_engine") or "neural",
    }


def bedrock_role_overrides(role: ModelRole) -> tuple[dict[str, Any], Optional[int]]:
    """Admin-configured (extra_fields, max_tokens) for this role's Bedrock call.

    ``extra_fields`` is raw JSON the admin pasted in Admin → Model Router →
    Advanced — merged into Converse's additionalModelRequestFields on top of
    the provider's built-in per-model-family defaults (admin wins on key
    collision). This is the escape hatch for any model's reasoning/thinking
    toggle we don't have a hard-coded default for. Short-circuits to ({}, None)
    when the role isn't actually routed to Bedrock — no reason to pay the JSON
    parse for an Ollama-routed call. embed has no max_tokens knob (embeddings
    aren't generation-length-bounded the same way).
    """
    provider_name, _ = resolve_provider_model(role)
    if provider_name != "bedrock":
        return {}, None
    cfg = _model_config()
    raw = cfg.get(f"bedrock_extra_{role.value}", "") or ""
    extra: dict[str, Any] = {}
    if raw.strip():
        try:
            import json

            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                extra = parsed
        except (ValueError, TypeError):
            pass  # malformed admin JSON must never break generation — ignored, not raised
    max_tokens = cfg.get(f"bedrock_max_tokens_{role.value}") if role != ModelRole.embed else None
    return extra, max_tokens


def embed_provider_for(provider_name: str):
    """Provider instance for an embed descriptor's provider name."""
    if provider_name == "bedrock":
        return _get_bedrock(_model_config())
    if provider_name == "openai_compat":
        return _get_compat(_model_config())
    if provider_name == "fastembed":
        return _cpu_embed
    return _ollama


def _norm_embed_model(model: str) -> str:
    """Normalize an embed model id for identity/table naming. Ollama's implicit
    ``:latest`` tag aliases the same model+dimension, so ``nomic-embed-text`` and
    ``nomic-embed-text:latest`` must compare equal — otherwise they'd look like
    two spaces and trigger a spurious re-index. Meaningful tags (``:0``) survive.
    """
    return model[:-7] if model.endswith(":latest") else model


def legacy_embed() -> tuple[str, str]:
    """(provider, model) of the PREVIOUS embed space — the one lazy migration
    drains from (backfill.py). Equals ``configured_embed()`` in the steady state,
    which is how "nothing to migrate" is detected.

    Stored in ModelConfig.embed_serving_* — the columns predate lazy migration and
    are kept to avoid a migration; only their meaning changed (they used to mean
    "the space retrieval reads from", which is now always the configured one)."""
    cfg = _model_config()
    return cfg["embed_serving_provider"], _norm_embed_model(cfg["embed_serving_model"])


def configured_embed() -> tuple[str, str]:
    """(provider, model) the admin has SELECTED for embeddings — the ACTIVE space.
    Queries and new ingestion hit it immediately; older chunks migrate in lazily."""
    provider, model = resolve_provider_model(ModelRole.embed)
    # lucent: the space is keyed by provider *kind*, so two OpenAI-compatible
    #   servers serving the same model id share a space (same model → same
    #   vectors; the dimension is in the key too). Key by base URL if that ever
    #   proves wrong.
    return provider, _norm_embed_model(model)


def set_legacy_embed(provider: str, model: str) -> None:
    """Point the legacy descriptor at *provider/model* (called on reclaim, once
    the old space is fully drained) and drop the config cache."""
    from sqlmodel import Session, select

    from ..database import engine
    from ..models import ModelConfig

    with Session(engine) as s:
        row = s.exec(select(ModelConfig)).first()
        if row is None:
            row = ModelConfig()
            s.add(row)
        row.embed_serving_provider = provider
        row.embed_serving_model = model
        s.add(row)
        s.commit()
    invalidate_model_cache()


def _get_bedrock(cfg: dict[str, Any]) -> BedrockProvider:
    global _bedrock_cache
    key = (cfg["bedrock_region"], cfg["bedrock_access_key"], cfg["bedrock_secret_key"])
    with _cfg_lock:
        if _bedrock_cache and _bedrock_cache[0] == key:
            return _bedrock_cache[1]
    provider = BedrockProvider(
        region=cfg["bedrock_region"],
        access_key=cfg["bedrock_access_key"],
        secret_key=cfg["bedrock_secret_key"],
    )
    with _cfg_lock:
        _bedrock_cache = (key, provider)
    return provider


def _get_compat(cfg: dict[str, Any]) -> OpenAICompatProvider:
    global _compat_cache
    key = (
        cfg["openai_compat_preset"],
        cfg["openai_compat_base_url"],
        cfg["openai_compat_api_key"],
    )
    with _cfg_lock:
        if _compat_cache and _compat_cache[0] == key:
            return _compat_cache[1]
    provider = OpenAICompatProvider(
        base_url=cfg["openai_compat_base_url"],
        api_key=cfg["openai_compat_api_key"],
        preset=cfg["openai_compat_preset"],
        app_url=settings.openrouter_app_url,
        app_title=settings.openrouter_app_title,
    )
    with _cfg_lock:
        _compat_cache = (key, provider)
    return provider


def compat_provider() -> OpenAICompatProvider:
    """The configured OpenAI-compatible client (inventory, health, smoke tests)."""
    return _get_compat(_model_config())


def get_provider(role: ModelRole):
    """Role → (provider_instance, model_id)."""
    provider_name, model = resolve_provider_model(role)
    if provider_name == "bedrock":
        return _get_bedrock(_model_config()), model
    if provider_name in ("openai_compat", "fastembed"):
        return embed_provider_for(provider_name), model
    return _ollama, model


def resolve_model(role: ModelRole) -> str:
    """Back-compat: role → concrete model name only."""
    return resolve_provider_model(role)[1]


def ollama_health() -> dict[str, Any]:
    """Ollama reachability + installed-model check for the configured lanes."""
    cfg = _model_config()
    wanted = {"professor": cfg["professor"], "fast": cfg["fast"], "embed": cfg["embed"]}
    return _ollama.health(wanted=wanted, pin=cfg["pin"])


def bedrock_health() -> dict[str, Any]:
    """Bedrock reachability probe using the currently configured region/creds."""
    cfg = _model_config()
    try:
        return _get_bedrock(cfg).health()
    except Exception as exc:  # noqa: BLE001 — health probe must never raise
        return {"reachable": False, "error": str(exc)}


def openai_compat_health() -> dict[str, Any]:
    """Reachability of the configured OpenAI-compatible server; never raises."""
    try:
        return compat_provider().health()
    except Exception as exc:  # noqa: BLE001 — health probe must never raise
        return {"reachable": False, "error": type(exc).__name__}


def bedrock_models() -> dict[str, Any]:
    """Account model catalog for the admin dropdowns (text + embedding lanes)."""
    cfg = _model_config()
    try:
        return _get_bedrock(cfg).list_models()
    except Exception as exc:  # noqa: BLE001
        from .bedrock import explain_bedrock_error

        return {"error": explain_bedrock_error(exc), "text": [], "embedding": []}
