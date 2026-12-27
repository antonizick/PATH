"""Model inventory per provider, one capability filter, prices and picks (ADR-0015).

Pulled on demand only: when the Admin picker first asks, when an admin presses
Refresh, and otherwise served from a per-provider cache that expires after a day.
Nothing polls; nothing is fetched while nobody looks (S7).

Every model is normalised to::

    {id, name, kind: "text"|"embedding", context, price_in, price_out,
     price_source: "live"|"table"|None, text_io, json_mode}

where ``None`` means "the provider does not say". ``assess`` is the one rule for
"can this model serve this lane" (MM3 ADR-0042): hidden models carry a reason
and still appear under "Show all".
"""

from __future__ import annotations

import time
from threading import Lock
from typing import Any, Optional

import httpx

from ..config import settings
from . import recommendations as rec
from .openai_compat import parse_pricing

CACHE_TTL_S = 24 * 3600
_EMBED_HINTS = ("embed", "bge-", "e5-", "gte-", "minilm", "mpnet", "nomic-bert")
_cache: dict[tuple, tuple[float, list[dict[str, Any]]]] = {}
_lock = Lock()


# ── per-provider listings ───────────────────────────────────────────────────
def _openai_compat(embeddings: bool) -> list[dict[str, Any]]:
    from .router import compat_provider

    client = compat_provider()
    out = []
    for m in client.list_models(embeddings=embeddings):
        arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
        outs = arch.get("output_modalities")
        is_embed = (outs is not None and "embeddings" in outs) or (
            outs is None and any(h in m["id"].lower() for h in _EMBED_HINTS)
        )
        text_io = None
        if outs is not None and not is_embed:
            text_io = "text" in (arch.get("input_modalities") or []) and outs == ["text"]
        params = m.get("supported_parameters")
        json_mode = None
        if isinstance(params, list):
            json_mode = "response_format" in params or "structured_outputs" in params
        price_in, price_out = parse_pricing(m.get("pricing"))
        out.append(
            {
                "id": m["id"],
                "name": m.get("name") or m["id"],
                "kind": "embedding" if (embeddings or is_embed) else "text",
                "context": m.get("context_length") or m.get("context_window"),
                "price_in": price_in,
                "price_out": price_out,
                "price_source": "live" if price_in is not None else None,
                "text_io": text_io,
                "json_mode": json_mode,
            }
        )
    return out


def _ollama() -> list[dict[str, Any]]:
    base = settings.ollama_base_url.rstrip("/")
    with httpx.Client(timeout=10.0) as client:
        tags = client.get(f"{base}/api/tags").json().get("models", [])
        out = []
        for t in tags:
            name = t["name"]
            caps: list[str] = []
            context = None
            try:  # local and cheap: capabilities + context window per model
                show = client.post(f"{base}/api/show", json={"model": name}).json()
                caps = show.get("capabilities") or []
                context = next(
                    (
                        v
                        for k, v in (show.get("model_info") or {}).items()
                        if k.endswith(".context_length")
                    ),
                    None,
                )
            except (httpx.HTTPError, ValueError):
                pass
            is_embed = "embedding" in caps or (not caps and any(h in name for h in _EMBED_HINTS))
            out.append(
                {
                    "id": name,
                    "name": name,
                    "kind": "embedding" if is_embed else "text",
                    "context": context,
                    "price_in": 0.0,
                    "price_out": 0.0,
                    "price_source": "local",
                    "text_io": None if is_embed else ("completion" in caps if caps else None),
                    "json_mode": None,
                    "size_gb": round((t.get("size") or 0) / 1e9, 2),
                }
            )
    return out


def _bedrock() -> list[dict[str, Any]]:
    from .router import bedrock_models

    listing = bedrock_models()
    if listing.get("error"):
        raise RuntimeError(listing["error"])
    out = []
    for kind, items in (("text", listing["text"]), ("embedding", listing["embedding"])):
        for m in items:
            price = rec.bedrock_price(m["id"])
            out.append(
                {
                    "id": m["id"],
                    "name": f"{m['provider']}: {m['label']}",
                    "kind": kind,
                    "context": None,
                    "price_in": price[0] if price else None,
                    "price_out": price[1] if price else None,
                    "price_source": "table" if price else None,
                    "text_io": True if kind == "text" else None,
                    "json_mode": None,
                }
            )
    return out


def _fastembed() -> list[dict[str, Any]]:
    from fastembed import TextEmbedding

    return [
        {
            "id": m["model"],
            "name": m["model"],
            "kind": "embedding",
            "context": None,
            "price_in": 0.0,
            "price_out": 0.0,
            "price_source": "local",
            "text_io": None,
            "json_mode": None,
            "size_gb": m.get("size_in_GB"),
            "dim": m.get("dim"),
        }
        for m in TextEmbedding.list_supported_models()
    ]


def _cache_key(provider: str, lane: str) -> tuple:
    embeddings = lane == "embed"
    if provider == "openai_compat":
        from .router import _model_config

        cfg = _model_config()
        # the key itself is not part of the cache key; a changed key flushes all
        return (provider, cfg["openai_compat_preset"], cfg["openai_compat_base_url"], embeddings)
    return (provider,)


def models(provider: str, lane: str, refresh: bool = False) -> tuple[list[dict], float]:
    """Raw normalised listing for a provider, cached per CACHE_TTL_S."""
    key = _cache_key(provider, lane)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
    if hit and not refresh and now - hit[0] < CACHE_TTL_S:
        return hit[1], hit[0]
    if provider == "openai_compat":
        listing = _openai_compat(embeddings=lane == "embed")
    elif provider == "ollama":
        listing = _ollama()
    elif provider == "bedrock":
        listing = _bedrock()
    elif provider == "fastembed":
        listing = _fastembed()
    else:
        raise ValueError(f"unknown provider {provider!r}")
    with _lock:
        _cache[key] = (now, listing)
    return listing, now


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# ── the one capability rule ─────────────────────────────────────────────────
def assess(m: dict[str, Any], lane: str, kind: str) -> Optional[str]:
    """None if the model suits the lane, else the reason it is hidden."""
    rules = rec.lane_rules(lane)
    if lane == "embed":
        return None if m["kind"] == "embedding" else "Not an embedding model."
    if m["kind"] == "embedding":
        return "An embedding model (used for search), not a text model."
    if m.get("text_io") is False:
        return "Does not take text in and give text out."
    known = rec.unsuitable_reason(kind, m["id"])
    if known:
        return f"Measured as unsuitable: {known}"
    need = rules.get("min_context")
    if need and m.get("context") and m["context"] < need:
        return f"Reads only {m['context']:,} tokens; the {lane} lane needs {need:,}."
    if rules.get("needs_json") and m.get("json_mode") is False:
        return f"No JSON mode; the {lane} lane writes JSON (tests, grading)."
    return None


def _estimates(m: dict[str, Any], lane: str) -> list[dict[str, Any]]:
    out = []
    for u in rec.usage(lane):
        usd = rec.cost_usd(m.get("price_in"), m.get("price_out"), u["tokens_in"], u["tokens_out"])
        out.append({"label": u["label"], "usd": usd})
    return out


def kind_of(provider: str) -> str:
    """The key picks and unsuitable rules use: the preset for openai_compat."""
    if provider == "openai_compat":
        from .router import _model_config

        return _model_config()["openai_compat_preset"]
    return provider


def inventory(provider: str, lane: str, refresh: bool = False) -> dict[str, Any]:
    """What the Admin picker shows for one provider and lane. Never raises."""
    kind = kind_of(provider)
    try:
        listing, fetched = models(provider, lane, refresh)
        error = None
    except Exception as exc:  # noqa: BLE001 — the picker shows the reason and a custom field
        listing, fetched, error = [], time.time(), str(exc)[:300]
    lane_picks = picks_for(kind, lane, listing)
    if lane == "embed" and provider == "ollama" and not error:
        listing = listing + _uninstalled_picks(listing)
        lane_picks = picks_for(kind, lane, listing)
    by_id = {p["model"]: p for p in lane_picks}
    rows = []
    for m in listing:
        reason = assess(m, lane, kind)
        badges = [by_id[k]["label"] for k in by_id if rec.base_id(kind, m["id"]) == k.lower()]
        rows.append(
            {
                **m,
                "capable": reason is None,
                "reason": reason,
                "badges": badges,
                "estimates": _estimates(m, lane),
            }
        )
        if lane == "embed":
            rows[-1]["note"] = _embed_note(provider, m, bool(badges))
    rows.sort(key=lambda r: (not r["capable"], not r["badges"], r["name"].lower()))
    suggested = next(
        (
            r["id"]
            for p in lane_picks
            if p["badge"] == "best-value"
            for r in rows
            if r["capable"] and rec.base_id(kind, r["id"]) == p["model"].lower()
        ),
        None,
    )
    out = {
        "provider": provider,
        "kind": kind,
        "lane": lane,
        "fetched_at": int(fetched),
        "error": error,
        "models": rows,
        "picks": lane_picks,
        "suggested": suggested,
        "usage": rec.usage(lane),
    }
    if lane == "embed":
        out["switch_note"] = SWITCH_NOTE
    if provider == "bedrock":
        as_of = rec.bedrock_prices_as_of()
        out["prices_as_of"] = as_of
        out["prices_stale"] = rec.is_stale(as_of)
    return out


SWITCH_NOTE = (
    "Switching the embedding model re-embeds your sources lazily: each one moves to the new "
    "model the first time it is searched, and nothing is lost. Hosted models bill per token "
    "(the per-100-page-document estimate beside each one)."
)


def _uninstalled_picks(listing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ollama picks that are not pulled yet, as unselectable rows with their pull command.

    The API never pulls a model (Phase 16b scope): the admin runs the command.
    """
    have = {m["id"].lower() for m in listing}
    out = []
    for p in rec.picks("ollama", "embed"):
        if p["model"].lower() in have:
            continue
        name = p["model"]
        out.append(
            {
                "id": name,
                "name": name,
                "kind": "embedding",
                "context": None,
                "price_in": 0.0,
                "price_out": 0.0,
                "price_source": "local",
                "text_io": None,
                "json_mode": None,
                "size_gb": p.get("size_gb"),
                "installed": False,
            }
        )
    return out


def _embed_note(provider: str, m: dict[str, Any], picked: bool) -> Optional[str]:
    size = f" ({m['size_gb']} GB)" if m.get("size_gb") else ""
    if m.get("installed") is False:
        cmd = m["id"].removesuffix(":latest")
        return f"Not installed: run `ollama pull {cmd}`{size}, then refresh."
    if provider == "fastembed" and picked:
        return f"Downloads on first use{size}."
    return None


def overall_embed_picks() -> list[dict[str, Any]]:
    """The cross-provider Best value / Best quality for the embed lane, from the data."""
    out = []
    for badge, ref in rec.data().get("overall", {}).get("embed", {}).items():
        for p in rec.picks(ref["kind"], "embed"):
            if p["badge"] == badge and p["model"] == ref["model"]:
                out.append({**p, "kind": ref["kind"]})
    return out


def picks_for(kind: str, lane: str, listing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Picks whose model is still listed; an unlisted pick is dropped (ADR-0015)."""
    listed = {rec.base_id(kind, m["id"]) for m in listing}
    return [p for p in rec.picks(kind, lane) if p["model"].lower() in listed]
