"""Bedrock provider — hosted model lane over the AWS Bedrock Converse API.

boto3's ``bedrock-runtime`` ``converse`` / ``converse_stream`` are model-agnostic
(one shape across Claude, Titan, Llama, …), so this maps the Ollama-style call
surface onto Converse and normalizes results back to ``ChatResult``.

Translations that matter (see plan risks):
- messages/options → Converse ``messages`` + ``system`` + ``inferenceConfig``
  (Ollama inlines a ``system`` role; Converse takes it as a separate param).
- streaming → ConverseStream event blocks (``contentBlockDelta``/``metadata``)
  normalized to the same delta + meta shape Ollama yields.
- JSON mode → Bedrock has no ``format:"json"``; we instruct-and-parse (a strong
  system directive + fence stripping). Reliable for Claude on structured output.
  # lucent: instruct-and-parse ceiling — upgrade to Converse toolConfig forced
  #   tool-use (schema as a tool) if a model emits stray prose around the JSON.

boto3 is imported lazily so the package imports fine when boto3 is absent and no
lane is configured for Bedrock.
"""

import json as _json
import time
from collections.abc import Iterator
from typing import Any, Optional

from .base import ChatResult

# Converse needs a maxTokens; Ollama has no equivalent default. Generous ceiling
# so long lessons/answers aren't truncated; caller options.num_predict overrides.
# 8192 (was 4096): a full multi-module curriculum JSON can exceed 4k output tokens.
_DEFAULT_MAX_TOKENS = 8192


def _reasoning_defaults(model: str) -> dict[str, Any]:
    """Built-in additionalModelRequestFields for a *verified* model family.

    Every reasoning-capable model (Anthropic extended thinking, and — going by
    vendor docs, not yet individually verified against this account's live API —
    DeepSeek R1-style, Qwen3 "thinking" variants, gpt-oss's Harmony reasoning
    channel) can silently spend the whole output-token budget on a reasoning
    block Converse doesn't surface as visible text, then hit maxTokens with
    nothing to show for it (see BedrockEmptyOutputError below).

    This table only carries entries actually verified against Bedrock's live
    Converse API — guessing a vendor's field name is how you turn one bug into
    two. Unlisted families get {} here; the admin's per-lane "extra fields"
    override (Admin → Model Router → Advanced, resolved by the router and
    passed in as ``extra_fields``) is the sanctioned way to add one without a
    code change — see ``_request_fields``.
    """
    if "anthropic" in model or "claude" in model:
        return {"thinking": {"type": "disabled"}}
    return {}


def _request_fields(
    model: str, think: Optional[bool], extra_fields: Optional[dict[str, Any]]
) -> dict[str, Any]:
    """additionalModelRequestFields kwarg for a Converse call: the built-in
    default for a verified family, then the admin's per-lane override merged
    on top (admin wins on key collision — that's the point of the override).
    ``think=True`` skips only the built-in default, leaving the model's native
    behaviour; an explicit ``extra_fields`` override still applies either way.
    """
    fields = {} if think else _reasoning_defaults(model)
    if extra_fields:
        fields = {**fields, **extra_fields}
    return {"additionalModelRequestFields": fields} if fields else {}


class BedrockEmptyOutputError(RuntimeError):
    """A Converse/ConverseStream call hit its token ceiling and returned no
    visible text — the signature of a reasoning model spending the entire
    budget on a hidden reasoning block this app never sees as text. Not a
    botocore error, so the global exception handler shows this message as-is
    instead of a generic 500."""

    def __init__(self, model: str, max_tokens: int, output_tokens: int):
        super().__init__(
            f"{model} spent its full {max_tokens}-token budget ({output_tokens} tokens "
            "generated) without producing visible output — likely internal reasoning this "
            "app isn't reading as text for this model. In Admin → Model Router → Advanced: "
            "raise this lane's max-tokens override, or add an extra-fields override to "
            "disable the model's reasoning/thinking mode."
        )
        self.model = model
        self.max_tokens = max_tokens
        self.output_tokens = output_tokens


def _check_empty_output(
    text: str, stop_reason: Optional[str], output_tokens: int, model: str, max_tokens: int
) -> None:
    if stop_reason == "max_tokens" and output_tokens > 0 and not text.strip():
        raise BedrockEmptyOutputError(model, max_tokens, output_tokens)


_JSON_DIRECTIVE = (
    "You must respond with a single valid JSON value and nothing else — no prose, "
    "no markdown, no code fences."
)


def _split_system(messages: list[dict[str, str]]) -> tuple[list[dict], list[dict]]:
    """Pull ``system`` messages out (Converse takes system separately) and map
    the rest to Converse content blocks, merging consecutive same-role turns so
    the required user/assistant alternation always holds."""
    system: list[dict] = []
    convo: list[dict] = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if role == "system":
            if content:
                system.append({"text": content})
            continue
        role = "assistant" if role == "assistant" else "user"
        if convo and convo[-1]["role"] == role:
            convo[-1]["content"].append({"text": content})
        else:
            convo.append({"role": role, "content": [{"text": content}]})
    # Converse requires the conversation to start with a user turn — drop any
    # leading assistant turn(s), e.g. a canned UI greeting the frontend seeds
    # into history before the learner has said anything.
    while convo and convo[0]["role"] != "user":
        convo.pop(0)
    if not convo:  # Converse requires at least one message
        convo = [{"role": "user", "content": [{"text": ""}]}]
    return system, convo


def _inference_config(options: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Map Ollama options → Converse inferenceConfig (only shared knobs)."""
    options = options or {}
    cfg: dict[str, Any] = {"maxTokens": int(options.get("num_predict") or _DEFAULT_MAX_TOKENS)}
    if "temperature" in options:
        cfg["temperature"] = float(options["temperature"])
    if "top_p" in options:
        cfg["topP"] = float(options["top_p"])
    if options.get("stop"):
        stop = options["stop"]
        cfg["stopSequences"] = [stop] if isinstance(stop, str) else list(stop)
    return cfg  # presence_penalty et al. have no Converse equivalent — dropped


# Map opaque botocore error codes → actionable admin-facing messages (Phase D).
_ERROR_HINTS = {
    "AccessDeniedException": "Access denied — the IAM identity lacks bedrock:InvokeModel (or the model isn't enabled in this region).",
    "ValidationException": "Invalid request — usually the model ID isn't enabled for your account in this region, or the ID is wrong.",
    "ThrottlingException": "Throttled by Bedrock — reduce request rate or request a quota increase.",
    "ResourceNotFoundException": "Model not found — check the model/inference-profile ID for this region.",
    "UnrecognizedClientException": "Bad AWS credentials — access key/secret rejected.",
    "AccessDeniedException.NoCredentials": "No AWS credentials found — set keys in Admin or configure env/IAM role.",
}


def explain_bedrock_error(exc: Exception) -> str:
    """Turn a botocore/ClientError into a short, actionable string."""
    resp = getattr(exc, "response", None)
    error = resp.get("Error", {}) if isinstance(resp, dict) else {}
    code = error.get("Code") or type(exc).__name__
    msg = error.get("Message")
    hint = _ERROR_HINTS.get(code)
    if hint:
        # Same code can mean different things (e.g. ValidationException covers both
        # "model not enabled" and "conversation must start with a user message") —
        # keep AWS's actual message alongside the hint instead of masking it.
        return f"{hint} ({code}: {msg})" if msg else f"{hint} ({code})"
    return f"{code}: {exc}"


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


class BedrockProvider:
    def __init__(self, region: str, access_key: str = "", secret_key: str = ""):
        import boto3  # lazy: only needed when a lane is actually on Bedrock
        from botocore.config import Config

        self._region = region or "us-east-1"
        self._access_key = access_key
        self._secret_key = secret_key
        # Phase D hardening: bounded timeouts + adaptive retries so a throttled
        # or slow Bedrock call fails fast/backs off instead of hanging a request.
        self._boto_config = Config(
            region_name=self._region,
            retries={"max_attempts": 4, "mode": "adaptive"},
            connect_timeout=10,
            read_timeout=300,
        )
        self._client = boto3.client("bedrock-runtime", **self._client_kwargs())

    def _client_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"config": self._boto_config}
        # Explicit keys only when both present; otherwise boto3's default chain
        # (env vars → IAM instance role on EC2) applies. Hybrid credentials.
        if self._access_key and self._secret_key:
            kwargs["aws_access_key_id"] = self._access_key
            kwargs["aws_secret_access_key"] = self._secret_key
        return kwargs

    # ── chat ────────────────────────────────────────────────────────────────
    def chat_with_meta(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        json_mode: bool = False,
        think: Optional[bool] = None,  # Ollama-only knob; no Converse equivalent
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> ChatResult:
        if json_mode:
            text = self.generate_json(messages, model, options=options, extra_fields=extra_fields)
            return ChatResult(content=text, model=model)
        system, convo = _split_system(messages)
        inference_cfg = _inference_config(options)
        t0 = time.monotonic()
        resp = self._client.converse(
            modelId=model,
            messages=convo,
            **({"system": system} if system else {}),
            inferenceConfig=inference_cfg,
            **_request_fields(model, think, extra_fields),
        )
        return self._result(resp, model, t0, inference_cfg["maxTokens"])

    def _result(self, resp: dict, model: str, t0: float, max_tokens: int) -> ChatResult:
        blocks = resp.get("output", {}).get("message", {}).get("content", [])
        text = "".join(b.get("text", "") for b in blocks)
        usage = resp.get("usage", {})
        latency = resp.get("metrics", {}).get("latencyMs", int((time.monotonic() - t0) * 1000))
        _check_empty_output(
            text, resp.get("stopReason"), usage.get("outputTokens", 0), model, max_tokens
        )
        return ChatResult(
            content=text,
            model=model,
            eval_count=usage.get("outputTokens", 0),
            prompt_eval_count=usage.get("inputTokens", 0),
            total_duration_ns=int(latency) * 1_000_000,
        )

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        meta: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> Iterator[str]:
        system, convo = _split_system(messages)
        # Streaming paths (curriculum synthesis, lesson gen) are structured tasks —
        # thinking off (for verified families) so reasoning blocks don't consume
        # the budget or arrive as unparseable SDK_UNKNOWN_MEMBER deltas on old
        # botocore. extra_fields (admin override) covers unverified families.
        resp = self._client.converse_stream(
            modelId=model,
            messages=convo,
            **({"system": system} if system else {}),
            inferenceConfig=_inference_config(options),
            **_request_fields(model, None, extra_fields),
        )
        for event in resp["stream"]:
            if "contentBlockDelta" in event:
                delta = event["contentBlockDelta"]["delta"].get("text", "")
                if delta:
                    yield delta
            elif "messageStop" in event and meta is not None:
                meta["stop_reason"] = event["messageStop"].get("stopReason")
            elif "metadata" in event and meta is not None:
                usage = event["metadata"].get("usage", {})
                latency = event["metadata"].get("metrics", {}).get("latencyMs", 0)
                meta["model"] = model
                meta["eval_count"] = usage.get("outputTokens", 0)
                meta["prompt_eval_count"] = usage.get("inputTokens", 0)
                meta["total_duration"] = int(latency) * 1_000_000

    def chat_stream_to_result(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> ChatResult:
        buf: list[str] = []
        token_count = 0
        meta: dict[str, Any] = {}
        try:
            for delta in self.chat_stream(
                messages, model, options=options, meta=meta, extra_fields=extra_fields
            ):
                buf.append(delta)
                token_count += 1
                if on_token and token_count % 20 == 0:
                    on_token("".join(buf), token_count)
        except Exception as exc:  # capture partial output before re-raising
            from .. import build_debug

            build_debug.error("bedrock.chat_stream_to_result", exc, partial="".join(buf))
            raise
        content = "".join(buf)
        _check_empty_output(
            content,
            meta.get("stop_reason"),
            meta.get("eval_count", 0),
            model,
            _inference_config(options)["maxTokens"],
        )
        return ChatResult(
            content=content,
            model=meta.get("model", model),
            eval_count=meta.get("eval_count", 0),
            prompt_eval_count=meta.get("prompt_eval_count", 0),
            total_duration_ns=meta.get("total_duration", 0),
        )

    # ── JSON ──────────────────────────────────────────────────────────────────
    def generate_json(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str:
        system, convo = _split_system(messages)
        system = [{"text": _JSON_DIRECTIVE}] + system
        inference_cfg = _inference_config(options)
        resp = self._client.converse(
            modelId=model,
            messages=convo,
            system=system,
            inferenceConfig=inference_cfg,
            **_request_fields(model, None, extra_fields),
        )
        blocks = resp.get("output", {}).get("message", {}).get("content", [])
        text = _strip_fences("".join(b.get("text", "") for b in blocks))
        _check_empty_output(
            text,
            resp.get("stopReason"),
            resp.get("usage", {}).get("outputTokens", 0),
            model,
            inference_cfg["maxTokens"],
        )
        return text

    def generate_json_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str:
        # Bedrock has no read-timeout risk like local Ollama; a single blocking
        # Converse is simpler and gives clean fence-stripped JSON. Fire on_token
        # once so progress callers still tick.
        text = self.generate_json(messages, model, options=options, extra_fields=extra_fields)
        if on_token:
            on_token(1)
        return text

    # ── embeddings (Phase C) ──────────────────────────────────────────────────
    def embed(self, text: str, model: str) -> list[float]:
        return self.batch_embed([text], model)[0]

    def batch_embed(self, texts: list[str], model: str) -> list[list[float]]:
        """Embed texts on Bedrock. Cohere takes a native batch; Titan is one
        text per invoke, so we loop it. Model id selects the request shape."""
        if not texts:
            return []
        if model.startswith("cohere.embed"):
            return self._embed_cohere(texts, model)
        # Titan (amazon.titan-embed-*) and unknown models: one text per call.
        return [self._embed_titan(t, model) for t in texts]

    def _invoke(self, model: str, body: dict[str, Any]) -> dict[str, Any]:
        resp = self._client.invoke_model(
            modelId=model,
            body=_json.dumps(body),
            contentType="application/json",
            accept="application/json",
        )
        return _json.loads(resp["body"].read())

    def _embed_titan(self, text: str, model: str) -> list[float]:
        # Titan v2 supports a `normalize` flag; v1 ignores unknown keys.
        data = self._invoke(model, {"inputText": text, "normalize": True})
        return data["embedding"]

    def _embed_cohere(self, texts: list[str], model: str) -> list[list[float]]:
        # Cohere caps at 96 texts/request; chunk to stay under it.
        out: list[list[float]] = []
        for i in range(0, len(texts), 96):
            data = self._invoke(
                model, {"texts": texts[i : i + 96], "input_type": "search_document"}
            )
            out.extend(data["embeddings"])
        return out

    def _control_client(self):
        import boto3

        return boto3.client("bedrock", **self._client_kwargs())

    def health(self) -> dict[str, Any]:
        """Cheap reachability probe via list_foundation_models, using the same
        region/credentials this provider was constructed with (Phase B surfaces
        this in the admin UI). Maps common AWS errors to plain admin messages."""
        try:
            self._control_client().list_foundation_models()
            return {"reachable": True, "region": self._region}
        except Exception as exc:  # noqa: BLE001 — health probe must never raise
            return {"reachable": False, "error": explain_bedrock_error(exc), "region": self._region}

    def list_models(self) -> dict[str, list[dict[str, str]]]:
        """Catalog the account's usable models, split into ``text`` (chat lanes)
        and ``embedding`` (embed lane), each item ``{id, label, provider}``.

        The ``id`` is the form you actually pass to Converse: the bare model id
        for ON_DEMAND models, or the region's inference-profile id for models
        that are INFERENCE_PROFILE-only (all Anthropic) — so a picked value can
        never be the wrong id form (the trap that broke Haiku). Prefers a ``us.``
        profile over ``global.``. Dedupes on the resolved id."""
        ctrl = self._control_client()
        # foundation_model_id → best inference-profile id (region-local preferred)
        prof_map: dict[str, str] = {}
        for p in ctrl.list_inference_profiles(maxResults=200).get("inferenceProfileSummaries", []):
            pid = p["inferenceProfileId"]
            local = pid.startswith(f"{self._region.split('-')[0]}.")  # us./eu./apac.
            for m in p.get("models", []):
                fm = m.get("modelArn", "").split("/")[-1]
                if fm and (fm not in prof_map or local):
                    prof_map[fm] = pid

        text: dict[str, dict] = {}
        embed: dict[str, dict] = {}
        for m in ctrl.list_foundation_models().get("modelSummaries", []):
            if (m.get("modelLifecycle") or {}).get("status") != "ACTIVE":
                continue
            fm_id = m["modelId"]
            inf = m.get("inferenceTypesSupported") or []
            out = m.get("outputModalities") or []
            in_ = m.get("inputModalities") or []
            # Resolve the invocable id: prefer ON_DEMAND bare id, else profile id.
            if "ON_DEMAND" in inf:
                use_id = fm_id
            elif "INFERENCE_PROFILE" in inf and fm_id in prof_map:
                use_id = prof_map[fm_id]
            else:
                continue  # not invocable in this account without extra setup
            item = {
                "id": use_id,
                "label": m.get("modelName") or fm_id,
                "provider": m.get("providerName") or "?",
            }
            if "EMBEDDING" in out:
                embed.setdefault(use_id, item)
            elif "TEXT" in out and "TEXT" in in_:  # chat needs text in + text out
                text.setdefault(use_id, item)

        key = lambda d: (d["provider"].lower(), d["label"].lower())
        return {
            "text": sorted(text.values(), key=key),
            "embedding": sorted(embed.values(), key=key),
        }
