"""OpenAI-compatible provider: OpenRouter, OpenAI, LM Studio, vLLM, llama.cpp,
Ollama's own ``/v1`` (ADR-0004, ADR-0025).

Plain ``httpx`` against ``/chat/completions``, ``/embeddings`` and ``/models``;
no SDK. Adapted from MeetingMaster3's ``llm/openai_compat.py`` (same owner),
made synchronous to match the other providers here.

Translations that matter:
- options (Ollama-style) → ``max_tokens``/``temperature``/``top_p``/``stop``/
  penalties/``seed``; Ollama-only knobs such as ``num_ctx`` are dropped.
- Reasoning. Thinking models spend ``max_tokens`` on hidden reasoning and can
  return empty content with ``finish_reason: length`` (measured on Ollama ``/v1``
  with qwen3, 2026-12-22, and by MM3 on OpenRouter Claude). Unless a caller asks
  for thinking, reasoning is switched off in the server's own dialect:
  OpenRouter ``reasoning: {"enabled": false}``, others ``reasoning_effort:
  "none"``. A server or model that refuses the switch is remembered per model and
  the call is repeated without it (OpenRouter "reasoning is mandatory" → low
  effort, excluded). Reasoning text (``reasoning``, ``reasoning_content``,
  ``reasoning_details``, inline ``<think>`` blocks) is never returned.
- JSON mode → ``response_format: {"type": "json_object"}``; a server that
  rejects it gets a prompt directive instead (as Bedrock does), and the answer is
  fence-stripped. Callers still parse with ``llm_parse``.
- Errors → ``OpenAICompatError`` with an actionable message. The API key is
  redacted from every message, because ``str(exc)`` reaches the client and the log.
"""

from __future__ import annotations

import json as _json
import re
import time
from collections.abc import Iterator
from typing import Any, Optional

import httpx

from ..llm_parse import strip_reasoning
from .base import ChatResult

PRESETS: dict[str, dict[str, str]] = {
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1"},
    "custom": {"label": "OpenAI-compatible server", "base_url": ""},
}

_CONNECT_TIMEOUT = 15.0
_READ_TIMEOUT = 600.0  # a long lesson from a slow self-hosted server
_PROBE_TIMEOUT = 15.0
_MAX_ATTEMPTS = 3
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_EMBED_BATCH = 64
_REASONING_ROOM = 4096  # extra max_tokens when a model must reason (only used tokens bill)
_REASON_CHARS = 300

_JSON_DIRECTIVE = (
    "You must respond with a single valid JSON value and nothing else — no prose, "
    "no markdown, no code fences."
)
# Ollama-style option → OpenAI request field. Everything else is dropped.
_OPTION_MAP = {
    "num_predict": "max_tokens",
    "temperature": "temperature",
    "top_p": "top_p",
    "stop": "stop",
    "presence_penalty": "presence_penalty",
    "frequency_penalty": "frequency_penalty",
    "seed": "seed",
}
_KEYLIKE_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+\S+)")


class OpenAICompatError(RuntimeError):
    """A failed call, with a message an admin can act on (never the key)."""

    def __init__(self, message: str, status: Optional[int] = None, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.reason = reason


class EmptyOutputError(OpenAICompatError):
    """The model stopped at its token ceiling (or a filter) with no visible text:
    usually hidden reasoning that used the whole budget."""

    def __init__(self, provider: str, model: str, finish: Optional[str]):
        super().__init__(
            f"{provider} model {model} returned no visible text (finish reason "
            f"{finish!r}); it probably spent its output budget on hidden reasoning. "
            "Pick a non-reasoning model for this lane or raise the token limit."
        )


def strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def parse_pricing(pricing: object) -> tuple[Optional[float], Optional[float]]:
    """USD per 1M (input, output) tokens from OpenRouter's per-token strings.
    Missing, unparsable or negative (-1 = variable-price router) → (None, None):
    no price is shown rather than a wrong one."""
    if not isinstance(pricing, dict):
        return None, None
    try:
        per_in, per_out = float(pricing["prompt"]), float(pricing["completion"])
    except (KeyError, TypeError, ValueError):
        return None, None
    if per_in < 0 or per_out < 0:
        return None, None
    return round(per_in * 1_000_000, 6), round(per_out * 1_000_000, 6)


class _ThinkFilter:
    """Drops inline ``<think>…</think>`` spans from a stream of chunks, including
    tags split across chunks (a partial tag is held back until it resolves)."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.buf = ""
        self.inside = False

    def feed(self, piece: str) -> str:
        self.buf += piece
        out: list[str] = []
        while self.buf:
            tag = self.CLOSE if self.inside else self.OPEN
            at = self.buf.find(tag)
            if at >= 0:
                if not self.inside:
                    out.append(self.buf[:at])
                self.buf, self.inside = self.buf[at + len(tag) :], not self.inside
                continue
            keep = next(
                (
                    k
                    for k in range(min(len(tag) - 1, len(self.buf)), 0, -1)
                    if tag.startswith(self.buf[-k:])
                ),
                0,
            )
            if not self.inside:
                out.append(self.buf[: len(self.buf) - keep])
            self.buf = self.buf[len(self.buf) - keep :]
            break
        return "".join(out)

    def flush(self) -> str:
        rest, self.buf = ("" if self.inside else self.buf), ""
        return rest


class OpenAICompatProvider:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        preset: str = "custom",
        *,
        app_url: str = "",
        app_title: str = "",
        transport: Optional[httpx.BaseTransport] = None,
        sleep=time.sleep,
    ):
        self.preset = preset if preset in PRESETS else "custom"
        self.base_url = (base_url or PRESETS[self.preset]["base_url"]).rstrip("/")
        self.label = PRESETS[self.preset]["label"]
        self._key = api_key or ""
        self._headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        if self.preset == "openrouter":
            # App attribution, per openrouter.ai/docs/app-attribution (checked
            # 2026-12-22): HTTP-Referer + X-OpenRouter-Title (X-Title is legacy).
            if app_url:
                self._headers["HTTP-Referer"] = app_url
            if app_title:
                self._headers["X-OpenRouter-Title"] = app_title
        self._transport = transport
        self._sleep = sleep
        # model -> reasoning fields to send instead of "off" ({} = send nothing)
        self._reasoning: dict[str, dict[str, Any]] = {}
        self._no_json_format: set[str] = set()

    # ── plumbing ────────────────────────────────────────────────────────────
    def _client(self, read: float = _READ_TIMEOUT) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers=self._headers,
            timeout=httpx.Timeout(connect=_CONNECT_TIMEOUT, read=read, write=60.0, pool=60.0),
            transport=self._transport,
        )

    def redact(self, text: str) -> str:
        if self._key and len(self._key) >= 4:
            text = text.replace(self._key, "***")
        return _KEYLIKE_RE.sub("***", text)

    def _reason(self, body: str) -> str:
        """The server's own short error message from a JSON body, redacted."""
        try:
            data = _json.loads(body)
        except ValueError:
            return self.redact(" ".join(body.split()))[:_REASON_CHARS]
        err = data.get("error", data) if isinstance(data, dict) else data
        msg = err.get("message") if isinstance(err, dict) else err
        if not isinstance(msg, str):
            return ""
        return self.redact(" ".join(msg.split()))[:_REASON_CHARS]

    def _error(self, status: int, body: str) -> OpenAICompatError:
        reason = self._reason(body)
        if status in (401, 403):
            msg = f"{self.label} rejected the API key (HTTP {status}). Check the key in Admin → Model Router."
        elif status == 402:
            msg = f"{self.label} says the account is out of credit (HTTP 402)."
        elif status == 404:
            msg = f"{self.label} has no such model or endpoint (HTTP 404). Check the model id and base URL."
        elif status == 429:
            msg = f"{self.label} is rate limiting requests (HTTP 429). Wait and retry, or pick another model."
        else:
            msg = f"{self.label} returned HTTP {status}."
        if reason:
            msg += f" ({reason})"
        return OpenAICompatError(msg, status, reason)

    def _transport_error(self, exc: Exception) -> OpenAICompatError:
        if isinstance(exc, httpx.TimeoutException):
            return OpenAICompatError(f"{self.label} at {self.base_url} did not answer in time.")
        return OpenAICompatError(
            f"Cannot reach {self.label} at {self.base_url}: {self.redact(type(exc).__name__)}. "
            "Check that the server is running and the base URL is right."
        )

    def _send(
        self, client: httpx.Client, method: str, path: str, *, json=None, stream=False
    ) -> httpx.Response:
        """Bounded retries on 429/5xx and connection errors. With stream=True the
        caller closes the response."""
        for attempt in range(_MAX_ATTEMPTS):
            last = attempt == _MAX_ATTEMPTS - 1
            try:
                req = client.build_request(method, path, json=json)
                resp = client.send(req, stream=stream)
            except httpx.TimeoutException as exc:
                raise self._transport_error(exc) from None
            except httpx.TransportError as exc:
                if last:
                    raise self._transport_error(exc) from None
                self._sleep(0.5 * 2**attempt)
                continue
            if resp.status_code < 400:
                return resp
            body = resp.read().decode("utf-8", "replace")
            resp.close()
            if resp.status_code in _RETRY_STATUSES and not last:
                try:
                    wait = float(resp.headers.get("retry-after", ""))
                except ValueError:
                    wait = 0.5 * 2**attempt
                self._sleep(min(max(wait, 0.0), 10.0))
                continue
            raise self._error(resp.status_code, body)
        raise AssertionError("unreachable")  # pragma: no cover

    # ── request building ────────────────────────────────────────────────────
    def _body(
        self,
        messages: list[dict[str, str]],
        model: str,
        options: Optional[dict[str, Any]],
        *,
        stream: bool,
        json_mode: bool = False,
        think: Optional[bool] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        msgs = [{"role": m.get("role", "user"), "content": m.get("content", "")} for m in messages]
        if json_mode and model in self._no_json_format:
            msgs = [{"role": "system", "content": _JSON_DIRECTIVE}, *msgs]
        body: dict[str, Any] = {"model": model, "messages": msgs, "stream": stream}
        for src, dst in _OPTION_MAP.items():
            if (options or {}).get(src) is not None:
                body[dst] = options[src]
        if isinstance(body.get("stop"), str):
            body["stop"] = [body["stop"]]
        if stream:
            body["stream_options"] = {"include_usage": True}
        if json_mode and model not in self._no_json_format:
            body["response_format"] = {"type": "json_object"}
        if not think:
            learned = self._reasoning.get(model)
            if learned is None:
                body.update(self._reasoning_off())
            elif learned:
                body.update(learned)
                if body.get("max_tokens"):
                    body["max_tokens"] += _REASONING_ROOM
        if extra_fields:
            body.update(extra_fields)
        return body

    def _reasoning_off(self) -> dict[str, Any]:
        if self.preset == "openrouter":
            return {"reasoning": {"enabled": False}}
        return {"reasoning_effort": "none"}

    def _adapt(self, model: str, err: OpenAICompatError, json_mode: bool) -> bool:
        """Learn from a 400 that refused a switch; True means "send again"."""
        if err.status not in (400, 422):
            return False
        why = err.reason.lower()
        if model not in self._reasoning and ("reasoning" in why or "unsupported" in why):
            self._reasoning[model] = (
                {"reasoning": {"effort": "low", "exclude": True}}
                if self.preset == "openrouter" and "mandatory" in why
                else {}
            )
            return True
        if json_mode and model not in self._no_json_format and "response_format" in why:
            self._no_json_format.add(model)
            return True
        return False

    def _post(self, client: httpx.Client, body_fn, model: str, json_mode: bool, stream: bool):
        for _ in range(3):  # at most: reasoning refused, then response_format refused
            try:
                return self._send(
                    client, "POST", "/chat/completions", json=body_fn(), stream=stream
                )
            except OpenAICompatError as err:
                if not self._adapt(model, err, json_mode):
                    raise
        return self._send(client, "POST", "/chat/completions", json=body_fn(), stream=stream)

    # ── chat ────────────────────────────────────────────────────────────────
    def chat_with_meta(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        json_mode: bool = False,
        think: Optional[bool] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> ChatResult:
        t0 = time.monotonic()

        def body():
            return self._body(
                messages,
                model,
                options,
                stream=False,
                json_mode=json_mode,
                think=think,
                extra_fields=extra_fields,
            )

        with self._client() as client:
            resp = self._post(client, body, model, json_mode, stream=False)
            try:
                data = resp.json()
                choice = data["choices"][0]
                text = choice["message"].get("content") or ""
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise OpenAICompatError(f"Unexpected answer from {self.label}.") from None
        if "think>" in text.lower():
            text = strip_reasoning(text)
        finish = choice.get("finish_reason")
        if not text.strip() and finish in ("length", "content_filter"):
            raise EmptyOutputError(self.label, model, finish)
        if json_mode:
            text = strip_fences(text)
        usage = data.get("usage") or {}
        return ChatResult(
            content=text,
            model=data.get("model") or model,
            eval_count=usage.get("completion_tokens") or 0,
            prompt_eval_count=usage.get("prompt_tokens") or 0,
            total_duration_ns=int((time.monotonic() - t0) * 1e9),
        )

    def _stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        options: Optional[dict[str, Any]],
        meta: Optional[dict[str, Any]],
        extra_fields: Optional[dict[str, Any]],
        json_mode: bool = False,
    ) -> Iterator[str]:
        """SSE content deltas; reasoning deltas and inline <think> blocks dropped."""
        t0 = time.monotonic()
        meta = meta if meta is not None else {}

        def body():
            return self._body(
                messages,
                model,
                options,
                stream=True,
                json_mode=json_mode,
                extra_fields=extra_fields,
            )

        finish = None
        seen_text = False
        think = _ThinkFilter()
        with self._client() as client:
            resp = self._post(client, body, model, json_mode, stream=True)
            try:
                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue  # blank separators, ": keep-alive" comments
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        event = _json.loads(payload)
                    except ValueError:
                        raise OpenAICompatError(f"Malformed stream from {self.label}.") from None
                    if event.get("error"):
                        raise OpenAICompatError(
                            f"{self.label} reported an error mid-stream: "
                            + self._reason(_json.dumps(event))
                        )
                    if event.get("usage"):
                        meta["eval_count"] = event["usage"].get("completion_tokens") or 0
                        meta["prompt_eval_count"] = event["usage"].get("prompt_tokens") or 0
                    if event.get("model"):
                        meta["model"] = event["model"]
                    for choice in event.get("choices") or []:
                        finish = choice.get("finish_reason") or finish
                        piece = (choice.get("delta") or {}).get("content") or ""
                        out = think.feed(piece)
                        if out:
                            seen_text = seen_text or bool(out.strip())
                            yield out
                tail = think.flush()
                if tail:
                    seen_text = seen_text or bool(tail.strip())
                    yield tail
            except httpx.HTTPError as exc:
                raise self._transport_error(exc) from None
            finally:
                resp.close()
        meta.setdefault("model", model)
        meta["total_duration"] = int((time.monotonic() - t0) * 1e9)
        meta["stop_reason"] = finish
        if not seen_text and finish in ("length", "content_filter"):
            raise EmptyOutputError(self.label, model, finish)

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        meta: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> Iterator[str]:
        yield from self._stream(messages, model, options, meta, extra_fields)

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
        meta: dict[str, Any] = {}
        try:
            for n, delta in enumerate(
                self._stream(messages, model, options, meta, extra_fields), start=1
            ):
                buf.append(delta)
                if on_token and n % 20 == 0:
                    on_token("".join(buf), n)
        except Exception as exc:  # capture partial output before re-raising
            from .. import build_debug

            build_debug.error("openai_compat.chat_stream_to_result", exc, partial="".join(buf))
            raise
        return ChatResult(
            content="".join(buf),
            model=meta.get("model", model),
            eval_count=meta.get("eval_count", 0),
            prompt_eval_count=meta.get("prompt_eval_count", 0),
            total_duration_ns=meta.get("total_duration", 0),
        )

    # ── JSON ────────────────────────────────────────────────────────────────
    def generate_json(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str:
        return self.chat_with_meta(
            messages, model, options=options, json_mode=True, extra_fields=extra_fields
        ).content

    def generate_json_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,
    ) -> str:
        """Streamed so a slow self-hosted server never hits the read timeout."""
        buf: list[str] = []
        for n, delta in enumerate(
            self._stream(messages, model, options, None, extra_fields, json_mode=True), start=1
        ):
            buf.append(delta)
            if on_token and n % 20 == 0:
                on_token(n)
        return strip_fences("".join(buf))

    # ── embeddings ──────────────────────────────────────────────────────────
    def embed(self, text: str, model: str) -> list[float]:
        return self.batch_embed([text], model)[0]

    def batch_embed(self, texts: list[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        with self._client(read=120.0) as client:
            for i in range(0, len(texts), _EMBED_BATCH):
                batch = texts[i : i + _EMBED_BATCH]
                try:
                    resp = self._send(
                        client, "POST", "/embeddings", json={"model": model, "input": batch}
                    )
                except OpenAICompatError as err:
                    if err.status in (404, 405):
                        raise OpenAICompatError(
                            f"{self.label} does not serve embeddings for {model} "
                            f"(HTTP {err.status}). Choose another embedding model or provider."
                        ) from None
                    raise
                try:
                    items = sorted(resp.json()["data"], key=lambda d: int(d.get("index", 0)))
                    vectors = [list(map(float, d["embedding"])) for d in items]
                except (ValueError, KeyError, TypeError, AttributeError):
                    raise OpenAICompatError(
                        f"Unexpected embedding answer from {self.label}."
                    ) from None
                if len(vectors) != len(batch) or any(not v for v in vectors):
                    raise OpenAICompatError(
                        f"{self.label} returned {len(vectors)} embeddings for {len(batch)} texts."
                    )
                out.extend(vectors)
        return out

    # ── model list / health ─────────────────────────────────────────────────
    def list_models(self, embeddings: bool = False) -> list[dict[str, Any]]:
        """Raw ``/models`` entries (OpenRouter: ``/embeddings/models`` for embed)."""
        path = "/embeddings/models" if embeddings and self.preset == "openrouter" else "/models"
        with self._client(read=_PROBE_TIMEOUT) as client:
            resp = self._send(client, "GET", path)
        try:
            data = resp.json()["data"]
        except (ValueError, KeyError, TypeError):
            raise OpenAICompatError(f"Unexpected model list from {self.label}.") from None
        return [m for m in data if isinstance(m, dict) and m.get("id")]

    def health(self) -> dict[str, Any]:
        """Reachability via the model list. Never raises; never shows the key."""
        if not self.base_url:
            return {"reachable": False, "error": "No base URL configured.", "configured": False}
        t0 = time.monotonic()
        try:
            n = len(self.list_models())
        except OpenAICompatError as err:
            return {"reachable": False, "error": str(err), "base_url": self.base_url}
        except Exception as exc:  # noqa: BLE001 — health probe must never raise
            return {"reachable": False, "error": self.redact(str(exc)), "base_url": self.base_url}
        return {
            "reachable": True,
            "base_url": self.base_url,
            "preset": self.preset,
            "models": n,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
