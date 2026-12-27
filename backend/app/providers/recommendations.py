"""Model recommendations, lane rules and the Bedrock price table (ADR-0015).

All of it is data in ``model_recommendations.toml`` (stdlib ``tomllib``), so a
re-measurement or a price change is an edit, not a code change. The MM3 pattern
(its ADR-0042): picks are measured on PATH's own tasks
(``scripts/model_eval.py``), never computed from price; a pick a provider no
longer lists is dropped; Best value is pre-selected.
"""

from __future__ import annotations

import datetime as dt
import functools
import tomllib
from pathlib import Path
from typing import Any, Optional

DATA_FILE = Path(__file__).with_name("model_recommendations.toml")
SUPPORTED_VERSION = 1
STALE_AFTER_DAYS = 180
BADGE_LABELS = {"best-value": "Best value", "best-quality": "Best quality"}


@functools.cache
def data(path: Path = DATA_FILE) -> dict[str, Any]:
    loaded = tomllib.loads(path.read_text(encoding="utf-8"))
    if loaded.get("version") != SUPPORTED_VERSION:
        return {}  # an unknown format degrades to "no picks", never a crash
    return loaded


def picks(kind: str, lane: str) -> list[dict[str, Any]]:
    """Measured picks for a provider kind (ollama, bedrock, openrouter, openai, custom)."""
    out = []
    for p in data().get("picks", {}).get(kind, {}).get(lane, []):
        out.append({**p, "label": BADGE_LABELS.get(p["badge"], p["badge"])})
    return out


def default_model(kind: str, lane: str) -> str:
    """The Best value pick, used when a lane has no model chosen yet."""
    for p in picks(kind, lane):
        if p["badge"] == "best-value":
            return p["model"]
    return ""


def unsuitable_reason(kind: str, model_id: str) -> Optional[str]:
    mid = base_id(kind, model_id)
    for u in data().get("unsuitable", []):
        if kind in u.get("kinds", []) and mid.startswith(u["match"].lower()):
            return u["reason"]
    return None


def lane_rules(lane: str) -> dict[str, Any]:
    return data().get("lanes", {}).get(lane, {})


def usage(lane: str) -> list[dict[str, Any]]:
    """Typical token counts per lane, for the cost estimate shown in the picker."""
    return data().get("usage", {}).get(lane, [])


def base_id(kind: str, model_id: str) -> str:
    """Bedrock ids are matched without their us./eu./apac./global. profile prefix."""
    mid = model_id.lower()
    if kind == "bedrock" and mid.split(".", 1)[0] in ("us", "eu", "apac", "global", "jp", "au"):
        mid = mid.split(".", 1)[1]
    return mid


def bedrock_price(model_id: str) -> Optional[tuple[float, float]]:
    """(USD per 1M in, out) for a Bedrock model by longest id prefix, or None."""
    table = data().get("bedrock_prices", {})
    mid = base_id("bedrock", model_id)
    keys = [k for k in table.get("prices", {}) if mid.startswith(k.lower())]
    if not keys:
        return None
    row = table["prices"][max(keys, key=len)]
    return float(row["in"]), float(row["out"])


def bedrock_prices_as_of() -> str:
    return str(data().get("bedrock_prices", {}).get("as_of", ""))


def is_stale(as_of: str, today: Optional[dt.date] = None) -> bool:
    try:
        when = dt.date.fromisoformat(as_of[:10])
    except ValueError:
        return True
    return ((today or dt.date.today()) - when).days > STALE_AFTER_DAYS


def cost_usd(price_in: Optional[float], price_out: Optional[float], tin: int, tout: int):
    if price_in is None or price_out is None:
        return None
    return round((tin * price_in + tout * price_out) / 1_000_000, 6)
