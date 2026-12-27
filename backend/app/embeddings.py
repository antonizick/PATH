"""Batch embedding through the provider facade.

Live embedding (query vectors + normal source ingestion) uses the *configured*
embed lane — the admin's current pick — so a model change takes effect at once.
Chunks stored under a previous model migrate into the new space lazily, per
source, on first query (see backfill.py); retrieval never mismatches dimensions
because the query vector and the space it searches both come from this lane.
"""

import logging
from typing import Optional

log = logging.getLogger("path.embeddings")


class EmbeddingError(Exception):
    """Raised when embedding fails (provider unreachable, model missing, etc.)."""


def batch_embed(
    texts: list[str],
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> list[list[float]]:
    """Embed a list of texts, returning vectors in input order.

    Defaults to the configured (active) embed descriptor. Callers that must target
    a specific one (the backfill job) pass ``provider`` + ``model`` explicitly.

    Raises:
        EmbeddingError: On connection failure, model unavailable, or API error.
    """
    if not texts:
        return []

    from .providers.router import configured_embed, embed_provider_for

    if provider is None or model is None:
        provider, model = configured_embed()

    try:
        vectors = embed_provider_for(provider).batch_embed(texts, model)
    except Exception as e:  # normalize every provider failure to EmbeddingError
        raise EmbeddingError(f"{provider} embed ({model}) failed: {e}") from e

    if len(vectors) != len(texts):
        raise EmbeddingError(f"Expected {len(texts)} embeddings, got {len(vectors)}")
    return vectors
