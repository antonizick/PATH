"""Back-compat shim over the provider layer.

Historically this module *was* the Ollama client + router. It now delegates to
``app.providers`` so every existing call site (``from .ollama_client import
ModelRole, chat, chat_stream, …``) keeps working unchanged while lanes can run
on Ollama or Bedrock per-role. New code should prefer ``app.providers.router``.
"""

from collections.abc import Iterator
from typing import Any, Optional

from .providers.base import ChatResult, ModelRole
from .providers.router import (
    bedrock_role_overrides,
    get_provider,
    invalidate_model_cache,
    ollama_health,
    resolve_model,
    resolve_provider_model,
)


def _with_overrides(
    role: ModelRole, options: Optional[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Merge the role's admin-configured Bedrock overrides into (options, extra_fields).

    Caller-supplied options win over the max-tokens override on key collision
    (an explicit num_predict at the call site is a deliberate choice, e.g. the
    finalize JSON-mode call's sampling override). No-op for Ollama-routed roles
    — bedrock_role_overrides short-circuits to ({}, None) itself.
    """
    extra, max_tokens = bedrock_role_overrides(role)
    merged = {**({"num_predict": max_tokens} if max_tokens else {}), **(options or {})}
    return merged, extra


__all__ = [
    "ChatResult",
    "ModelRole",
    "resolve_model",
    "resolve_provider_model",
    "invalidate_model_cache",
    "chat",
    "chat_with_meta",
    "chat_stream",
    "chat_stream_to_result",
    "generate_json",
    "generate_json_stream",
    "embed",
    "health",
]


def chat(
    messages: list[dict[str, str]],
    role: ModelRole = ModelRole.professor,
    *,
    options: Optional[dict[str, Any]] = None,
) -> str:
    """Blocking chat completion. Returns the assistant message content."""
    return chat_with_meta(messages, role, options=options).content


def chat_with_meta(
    messages: list[dict[str, str]],
    role: ModelRole = ModelRole.professor,
    *,
    options: Optional[dict[str, Any]] = None,
    json_mode: bool = False,
    think: Optional[bool] = None,
) -> ChatResult:
    """Blocking chat completion. Returns content + model/token metadata."""
    provider, model = get_provider(role)
    options, extra_fields = _with_overrides(role, options)
    return provider.chat_with_meta(
        messages,
        model,
        options=options,
        json_mode=json_mode,
        think=think,
        extra_fields=extra_fields,
    )


def chat_stream(
    messages: list[dict[str, str]],
    role: ModelRole = ModelRole.professor,
    *,
    options: Optional[dict[str, Any]] = None,
    meta: Optional[dict[str, Any]] = None,
) -> Iterator[str]:
    """Streaming chat. Yields content deltas; populates *meta* on completion."""
    provider, model = get_provider(role)
    options, extra_fields = _with_overrides(role, options)
    yield from provider.chat_stream(
        messages, model, options=options, meta=meta, extra_fields=extra_fields
    )


def chat_stream_to_result(
    messages: list[dict[str, str]],
    role: ModelRole = ModelRole.professor,
    *,
    options: Optional[dict[str, Any]] = None,
    on_token: Optional[callable] = None,
) -> ChatResult:
    """Stream internally, accumulate full response. Never hits read timeout."""
    provider, model = get_provider(role)
    options, extra_fields = _with_overrides(role, options)
    return provider.chat_stream_to_result(
        messages, model, options=options, on_token=on_token, extra_fields=extra_fields
    )


def generate_json(
    prompt: str,
    role: ModelRole = ModelRole.fast,
    *,
    system: Optional[str] = None,
    options: Optional[dict[str, Any]] = None,
) -> str:
    """Generate JSON. Returns raw JSON text (caller parses)."""
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    provider, model = get_provider(role)
    options, extra_fields = _with_overrides(role, options)
    return provider.generate_json(messages, model, options=options, extra_fields=extra_fields)


def generate_json_stream(
    prompt: str,
    role: ModelRole = ModelRole.fast,
    *,
    system: Optional[str] = None,
    options: Optional[dict[str, Any]] = None,
    on_token: Optional[callable] = None,
) -> str:
    """Generate JSON via streaming (avoids read timeouts on slow models)."""
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    provider, model = get_provider(role)
    options, extra_fields = _with_overrides(role, options)
    return provider.generate_json_stream(
        messages, model, options=options, on_token=on_token, extra_fields=extra_fields
    )


def embed(text: str) -> list[float]:
    # Active (configured) descriptor — the space queries and new chunks both use.
    from .providers.router import configured_embed, embed_provider_for

    provider_name, model = configured_embed()
    return embed_provider_for(provider_name).embed(text, model)


def health() -> dict[str, Any]:
    """Ollama reachability + installed-model check (admin UI / /api/health)."""
    return ollama_health()
