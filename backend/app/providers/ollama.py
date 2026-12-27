"""Ollama provider — local model lane over the Ollama HTTP API.

This is the original ollama_client logic, refactored to take a concrete model
string per call (role resolution moved to the router). Behaviour is unchanged.
"""

import json as _json
from collections.abc import Iterator
from typing import Any, Optional

import httpx

from ..config import settings
from .base import ChatResult

# First token can take 10+ min on 27B with a large prompt (prompt eval).
_STREAM_READ_TIMEOUT = 1800.0

# Modelfile defaults (qwen3.5 ships temperature=1, presence_penalty=1.5) corrupt
# long structured output — presence penalty punishes the repeated JSON keys.
# JSON-mode calls pin safe sampling; explicit caller options still override.
_JSON_SAFE_OPTIONS: dict[str, Any] = {"temperature": 0.7, "presence_penalty": 0.0}


def _timeout(*, streaming: bool = False) -> httpx.Timeout:
    read = _STREAM_READ_TIMEOUT if streaming else settings.ollama_timeout_seconds
    return httpx.Timeout(connect=60.0, read=read, write=60.0, pool=60.0)


def _url(path: str) -> str:
    return f"{settings.ollama_base_url.rstrip('/')}{path}"


class OllamaProvider:
    def chat_with_meta(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        json_mode: bool = False,
        think: Optional[bool] = None,
        extra_fields: Optional[dict[str, Any]] = None,  # Bedrock-only knob; no Ollama equivalent
    ) -> ChatResult:
        """Blocking chat. json_mode → Ollama ``format: json``; think=False
        disables chain-of-thought. The two are mutually exclusive (Ollama drops
        the format grammar when ``think`` is present); json_mode wins."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": options or {},
        }
        if json_mode:
            payload["format"] = "json"
        elif think is not None:
            payload["think"] = think
        with httpx.Client(timeout=_timeout()) as client:
            resp = client.post(_url("/api/chat"), json=payload)
            resp.raise_for_status()
            data = resp.json()
            return ChatResult(
                content=data["message"]["content"],
                model=data.get("model", ""),
                eval_count=data.get("eval_count", 0),
                prompt_eval_count=data.get("prompt_eval_count", 0),
                total_duration_ns=data.get("total_duration", 0),
            )

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        meta: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,  # Bedrock-only knob; no Ollama equivalent
    ) -> Iterator[str]:
        """Streaming chat. Yields content deltas. Populates *meta* from the
        final chunk (model, eval_count, prompt_eval_count, total_duration)."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": options or {},
        }
        with httpx.Client(timeout=_timeout(streaming=True)) as client:
            with client.stream("POST", _url("/api/chat"), json=payload) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    chunk = _json.loads(line)
                    delta = chunk.get("message", {}).get("content", "")
                    if delta:
                        yield delta
                    if chunk.get("done"):
                        if meta is not None:
                            meta["model"] = chunk.get("model", "")
                            meta["eval_count"] = chunk.get("eval_count", 0)
                            meta["prompt_eval_count"] = chunk.get("prompt_eval_count", 0)
                            meta["total_duration"] = chunk.get("total_duration", 0)
                        break

    def chat_stream_to_result(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,  # Bedrock-only knob; no Ollama equivalent
    ) -> ChatResult:
        """Stream internally, accumulate full response. Never hits read timeout.
        Calls on_token(accumulated_text, token_count) every 20 tokens."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": options or {},
        }
        buf: list[str] = []
        token_count = 0
        meta: dict[str, Any] = {}

        try:
            with httpx.Client(timeout=_timeout(streaming=True)) as client:
                with client.stream("POST", _url("/api/chat"), json=payload) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        chunk = _json.loads(line)
                        delta = chunk.get("message", {}).get("content", "")
                        if delta:
                            buf.append(delta)
                            token_count += 1
                            if on_token and token_count % 20 == 0:
                                on_token("".join(buf), token_count)
                        if chunk.get("done"):
                            meta = {
                                "model": chunk.get("model", ""),
                                "eval_count": chunk.get("eval_count", 0),
                                "prompt_eval_count": chunk.get("prompt_eval_count", 0),
                                "total_duration": chunk.get("total_duration", 0),
                            }
                            break
        except Exception as exc:  # capture partial output before re-raising
            from .. import build_debug

            build_debug.error("chat_stream_to_result", exc, partial="".join(buf))
            raise

        return ChatResult(
            content="".join(buf),
            model=meta.get("model", ""),
            eval_count=meta.get("eval_count", 0),
            prompt_eval_count=meta.get("prompt_eval_count", 0),
            total_duration_ns=meta.get("total_duration", 0),
        )

    def generate_json(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        extra_fields: Optional[dict[str, Any]] = None,  # Bedrock-only knob; no Ollama equivalent
    ) -> str:
        """Generate with Ollama JSON mode. Returns raw JSON text."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {**_JSON_SAFE_OPTIONS, **(options or {})},
        }
        with httpx.Client(timeout=_timeout()) as client:
            resp = client.post(_url("/api/chat"), json=payload)
            resp.raise_for_status()
            return resp.json()["message"]["content"]

    def generate_json_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        *,
        options: Optional[dict[str, Any]] = None,
        on_token: Optional[callable] = None,
        extra_fields: Optional[dict[str, Any]] = None,  # Bedrock-only knob; no Ollama equivalent
    ) -> str:
        """Generate JSON via streaming (avoids read timeouts on slow models).
        Calls on_token(token_count) every 20 tokens."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "format": "json",
            "options": {**_JSON_SAFE_OPTIONS, **(options or {})},
        }
        buf: list[str] = []
        token_count = 0

        with httpx.Client(timeout=_timeout(streaming=True)) as client:
            with client.stream("POST", _url("/api/chat"), json=payload) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    chunk = _json.loads(line)
                    delta = chunk.get("message", {}).get("content", "")
                    if delta:
                        buf.append(delta)
                        token_count += 1
                        if on_token and token_count % 20 == 0:
                            on_token(token_count)
                    if chunk.get("done"):
                        break

        return "".join(buf)

    def embed(self, text: str, model: str) -> list[float]:
        return self.batch_embed([text], model)[0]

    def batch_embed(self, texts: list[str], model: str) -> list[list[float]]:
        """Embed many texts in one call — Ollama /api/embed takes a list natively."""
        if not texts:
            return []
        payload = {"model": model, "input": texts}
        with httpx.Client(timeout=_timeout()) as client:
            resp = client.post(_url("/api/embed"), json=payload)
            resp.raise_for_status()
            data = resp.json()
            embeddings = data.get("embeddings")
            if not embeddings:
                single = data.get("embedding")
                embeddings = [single] if single else []
            if len(embeddings) != len(texts):
                raise ValueError(f"Expected {len(texts)} embeddings, got {len(embeddings)}")
            return embeddings

    def health(
        self, wanted: Optional[dict[str, Optional[str]]] = None, pin: Optional[str] = None
    ) -> dict[str, Any]:
        """Report reachability + which configured models are installed.

        *wanted* maps role → model name (from the router); *pin* is the optional
        pinned model. Kept optional so a bare ``health()`` still works.
        """
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(_url("/api/tags"))
                resp.raise_for_status()
                installed = {m["name"] for m in resp.json().get("models", [])}
        except Exception as exc:  # noqa: BLE001 — health probe must never raise
            return {"reachable": False, "error": str(exc), "models": {}}

        def model_matches(name: str, installed_set: set[str]) -> bool:
            if not name:
                return False
            if name in installed_set or f"{name}:latest" in installed_set:
                return True
            return any(n.startswith(f"{name}:") for n in installed_set)

        wanted = wanted or {}
        return {
            "reachable": True,
            "installed": sorted(installed),
            "models": {
                role: {"name": name, "present": model_matches(name or "", installed)}
                for role, name in wanted.items()
            },
            "pin": pin,
        }
