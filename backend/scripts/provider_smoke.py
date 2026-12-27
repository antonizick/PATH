"""Smoke check of the provider layer against the configured lanes.

Runs from backend/:  .venv/bin/python -m scripts.provider_smoke

1. Imports the back-compat shim + router (catches refactor breakage) and checks
   every lane resolves to a known (provider, model).
2. If Ollama is reachable, runs one chat + one generate_json through it.
3. For each other provider a lane uses (Bedrock, OpenAI-compatible/OpenRouter,
   the built-in CPU embedder), runs the same calls through that lane, plus one
   embedding when the embed lane uses it. Unused providers are skipped, never
   failed, and nothing is sent to a hosted provider no lane has chosen.

Exit non-zero only on a real wiring/behaviour failure.
"""

import sys

from app.ollama_client import ChatResult, ModelRole, chat_with_meta, generate_json
from app.providers.router import (
    CHAT_PROVIDERS,
    EMBED_PROVIDERS,
    embed_provider_for,
    get_provider,
    resolve_provider_model,
)

LANES = (ModelRole.professor, ModelRole.fast, ModelRole.embed)


def check_wiring() -> None:
    for role in LANES:
        provider_name, model = resolve_provider_model(role)
        allowed = EMBED_PROVIDERS if role == ModelRole.embed else CHAT_PROVIDERS
        assert provider_name in allowed, (role, provider_name)
        assert model, f"empty model for {role}"
        print(f"✓ wiring: {role.value} → {provider_name} {model}")


def _chat_lane(provider: str):
    return next(
        (
            r
            for r in (ModelRole.fast, ModelRole.professor)
            if resolve_provider_model(r)[0] == provider
        ),
        None,
    )


def check_chat(provider: str) -> None:
    role = _chat_lane(provider)
    if role is None:
        print(f"· No chat lane on {provider} — skipping live calls")
        return
    if provider == "ollama" and get_provider(role)[0].health().get("reachable") is not True:
        print("· Ollama unreachable — skipping live Ollama calls")
        return
    if provider == "bedrock":
        try:
            import boto3  # noqa: F401
        except ImportError:
            print("· boto3 not installed — skipping live Bedrock calls")
            return
    r: ChatResult = chat_with_meta([{"role": "user", "content": "Say OK."}], role)
    assert r.content, f"empty {provider} chat result"
    j = generate_json('Return {"ok": true} as JSON.', role)
    assert "{" in j, f"{provider} JSON mode returned no object: {j!r}"
    print(f"✓ {provider}: chat + generate_json OK on {role.value} (model={r.model or 'n/a'})")


def check_embed() -> None:
    provider, model = resolve_provider_model(ModelRole.embed)
    if (
        provider == "ollama"
        and get_provider(ModelRole.embed)[0].health().get("reachable") is not True
    ):
        print("· Ollama unreachable — skipping the live embedding")
        return
    vec = embed_provider_for(provider).embed("PATH smoke test", model)
    assert vec and all(isinstance(x, float) for x in vec[:5]), f"bad {provider} embedding"
    print(f"✓ embed: {provider} {model} → {len(vec)} dimensions")


if __name__ == "__main__":
    check_wiring()
    for name in CHAT_PROVIDERS:
        check_chat(name)
    check_embed()
    print("smoke: PASS")
    sys.exit(0)
