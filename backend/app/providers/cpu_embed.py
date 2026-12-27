"""Built-in CPU embedder (ADR-0009): embeddings in-process with fastembed/ONNX.

A hosted-only install (OpenRouter, Bedrock, any OpenAI-compatible server) still
needs an embed lane; this gives it one with no Ollama, no key and no cost, and
source text never leaves the machine. Measured on the retrieval fixture
(``scripts/embed_eval.py``, 2026-12-22): ``BAAI/bge-small-en-v1.5`` recall@1
0.96 vs Ollama nomic-embed-text 0.92, about 2 ms per query on the CPU.

Embed-only: the chat methods of ``LLMProvider`` are not offered, because the
router never resolves a chat lane to this provider (admin.py refuses it).
fastembed is imported lazily, so it costs nothing unless the lane uses it.
"""

from __future__ import annotations

from threading import Lock
from typing import Any

from ..config import settings

_models: dict[str, Any] = {}
_lock = Lock()


def _model(name: str):
    with _lock:
        if name not in _models:
            from fastembed import TextEmbedding

            _models[name] = TextEmbedding(name, cache_dir=settings.fastembed_cache_path)
        return _models[name]


class CpuEmbedProvider:
    def embed(self, text: str, model: str) -> list[float]:
        return self.batch_embed([text], model)[0]

    def batch_embed(self, texts: list[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        return [list(map(float, v)) for v in _model(model).embed(texts)]

    def health(self) -> dict[str, Any]:
        try:
            import fastembed  # noqa: F401
        except ImportError:
            return {"reachable": False, "error": "fastembed is not installed."}
        return {"reachable": True, "model": settings.fastembed_model}
