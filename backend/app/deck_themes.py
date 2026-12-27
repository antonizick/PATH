"""Deck colour palettes and user fine-tuning.

Four hand-tuned palettes plus a validated override channel, so a student can
pick a look before a build and nudge individual colours without the backend
trusting whatever hex string arrives.

**Why overrides are validated here rather than only at render time.**
`deck_template._css_value` sanitizes theme values for the CSS context, which
stops a `</style>` breakout — but it would happily emit `--bg: haha;`, giving a
deck with an invalid declaration and no obvious cause. A strict hex allowlist at
the trust boundary means a bad value is dropped and the palette's own colour is
used instead, so the worst case is "my tweak didn't take", not a broken deck.

Fonts are deliberately not tunable: they are per-palette design decisions, and a
free-text font stack is exactly the sort of value that has already broken this
renderer once (see the `--font-body` regression in test_deck_render.py).
"""

from __future__ import annotations

import re
from typing import Any, Optional

__all__ = [
    "THEMES",
    "DEFAULT_THEME",
    "TUNABLE",
    "theme_catalog",
    "resolve_theme",
    "sanitize_overrides",
    "relative_luminance",
]

DEFAULT_THEME = "midnight"

# Only the knobs a colour picker can produce. `accent-success`, `shadow`, `glow`
# and the fonts stay with the palette — they are supporting values that look
# wrong when set independently of everything around them.
TUNABLE: tuple[tuple[str, str, str], ...] = (
    ("bg", "Background", "surface"),
    ("card-bg", "Panel", "surface"),
    ("card-border", "Border", "surface"),
    ("text", "Body text", "text"),
    ("text-dim", "Muted text", "text"),
    ("accent-primary", "Accent", "accent"),
    ("accent-primary-bright", "Headings", "accent"),
    ("accent-secondary", "Secondary", "accent"),
)
_TUNABLE_KEYS = {k for k, _, _ in TUNABLE}

# Colour pickers emit #rrggbb; #rgb and #rrggbbaa are accepted because a
# hand-written override or a future opacity control is a reasonable thing to
# send and costs nothing to allow.
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

_SERIF = "Georgia, 'Times New Roman', serif"
_SANS = "'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif"

THEMES: dict[str, dict[str, Any]] = {
    "midnight": {
        "name": "Midnight",
        "description": "PATH's academic dark — near-black with a cool blue accent.",
        "colors": {
            "bg": "#0a0a0a",
            "card-bg": "#17171b",
            "card-border": "#26262c",
            "text": "#c0c0c0",
            "text-dim": "#8a8a92",
            "accent-primary": "#00bfff",
            "accent-primary-bright": "#7fdcff",
            "accent-secondary": "#5bc0de",
            "accent-success": "#4f9d69",
            "accent-warn": "#c1666b",
            "shadow": "0 20px 60px rgba(0,0,0,0.5)",
            "glow": "0 0 24px rgba(0,191,255,0.45)",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    "ember": {
        "name": "Ember",
        "description": "Warm dark — charcoal and copper. Easier on the eyes at night.",
        "colors": {
            "bg": "#100c0a",
            "card-bg": "#1c1613",
            "card-border": "#302620",
            "text": "#d6cbc2",
            "text-dim": "#9a8b80",
            "accent-primary": "#d08b4f",
            "accent-primary-bright": "#f0b57e",
            "accent-secondary": "#c2766a",
            "accent-success": "#93a35f",
            "accent-warn": "#c9564f",
            "shadow": "0 20px 60px rgba(0,0,0,0.55)",
            "glow": "0 0 24px rgba(208,139,79,0.4)",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    "forest": {
        "name": "Forest",
        "description": "Deep green with sage accents — quiet and low-contrast.",
        "colors": {
            "bg": "#090f0c",
            "card-bg": "#141d18",
            "card-border": "#223029",
            "text": "#c3cec6",
            "text-dim": "#7f9187",
            "accent-primary": "#5fae82",
            "accent-primary-bright": "#96d9b0",
            "accent-secondary": "#8fb0c0",
            "accent-success": "#b0bf72",
            "accent-warn": "#c98f6a",
            "shadow": "0 20px 60px rgba(0,0,0,0.5)",
            "glow": "0 0 24px rgba(95,174,130,0.4)",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    # ── Light palettes ───────────────────────────────────────────────────────
    # On a light palette `accent-primary-bright` must be *darker* than
    # `accent-primary`, not lighter: it colours headings, and "bright" means
    # "more prominent against the background", which inverts with the
    # background. Getting this backwards is how you end up with pale headings
    # nobody can read on a projector.
    "parchment": {
        "name": "Parchment",
        "description": "Light — warm paper and ink. The one to pick for a projector.",
        "colors": {
            "bg": "#f4f1ea",
            "card-bg": "#fbf9f4",
            "card-border": "#ddd6c8",
            "text": "#2f2b25",
            "text-dim": "#6d675c",
            "accent-primary": "#2f5d7c",
            "accent-primary-bright": "#1e4560",
            "accent-secondary": "#7a5c3e",
            "accent-success": "#4a6b4f",
            "accent-warn": "#a1443c",
            "shadow": "0 18px 44px rgba(70,60,42,0.16)",
            # A halo behind dark ink on paper reads as a printing fault.
            "glow": "none",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    "mist": {
        "name": "Mist",
        "description": "Light — cool blue-grey with a deep teal accent. Crisp and clinical.",
        "colors": {
            "bg": "#eef2f5",
            "card-bg": "#f9fbfc",
            "card-border": "#ccd7de",
            "text": "#1e2830",
            "text-dim": "#596773",
            "accent-primary": "#286b78",
            "accent-primary-bright": "#164a55",
            "accent-secondary": "#4c6b85",
            "accent-success": "#3f6b52",
            "accent-warn": "#9d4038",
            "shadow": "0 18px 44px rgba(35,55,70,0.14)",
            "glow": "none",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    "linen": {
        "name": "Linen",
        "description": "Light — soft warm grey with terracotta. Gentler than Parchment.",
        "colors": {
            "bg": "#f6f3ef",
            "card-bg": "#fdfbf8",
            "card-border": "#e0d8cd",
            "text": "#2b2724",
            "text-dim": "#665e55",
            "accent-primary": "#9c5539",
            "accent-primary-bright": "#743a24",
            "accent-secondary": "#6a6250",
            "accent-success": "#4f6b4a",
            "accent-warn": "#a03f36",
            "shadow": "0 18px 44px rgba(70,58,45,0.14)",
            "glow": "none",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
    "sage": {
        "name": "Sage",
        "description": "Light — pale green-grey with moss. Low-glare for long sessions.",
        "colors": {
            "bg": "#eef2ec",
            "card-bg": "#f8faf6",
            "card-border": "#cfd9c9",
            "text": "#212820",
            "text-dim": "#586154",
            "accent-primary": "#416d48",
            "accent-primary-bright": "#2b4d32",
            "accent-secondary": "#5a6f7c",
            "accent-success": "#4b6b3f",
            "accent-warn": "#9a4238",
            "shadow": "0 18px 44px rgba(45,60,42,0.14)",
            "glow": "none",
            "font-heading": _SERIF,
            "font-body": _SANS,
        },
    },
}


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance, 0 (black) to 1 (white).

    Used to label a palette light or dark rather than hand-tagging it: a tag can
    drift when a palette is retuned, a measurement cannot.
    """
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def theme_catalog() -> list[dict[str, Any]]:
    """Palettes for the picker UI — the frontend must not carry its own copy of
    these hex values, or the two drift the first time a palette is retuned."""
    return [
        {
            "id": tid,
            "name": t["name"],
            "description": t["description"],
            # Measured, not declared — lets the picker group light and dark
            # without a hand-kept tag that can drift from the actual colours.
            "mode": "light" if relative_luminance(t["colors"]["bg"]) > 0.5 else "dark",
            "colors": dict(t["colors"]),
            # Enough to draw a swatch without knowing which keys matter.
            "swatch": [
                t["colors"][k]
                for k in ("bg", "card-bg", "accent-primary", "accent-primary-bright", "text")
            ],
        }
        for tid, t in THEMES.items()
    ]


def sanitize_overrides(raw: Optional[dict[str, Any]]) -> dict[str, str]:
    """Keep only tunable keys carrying a valid hex colour. Everything else is
    dropped silently — a rejected tweak should never fail a ten-minute build."""
    if not isinstance(raw, dict):
        return {}
    return {
        k: v.strip()
        for k, v in raw.items()
        if k in _TUNABLE_KEYS and isinstance(v, str) and _HEX_RE.match(v.strip())
    }


def resolve_theme(
    theme_id: Optional[str], overrides: Optional[dict[str, Any]] = None
) -> tuple[str, dict[str, str]]:
    """(theme_id, full colour map) for a build. Unknown id falls back to the
    default rather than erroring — a stale id in a saved preference is not worth
    refusing a build over."""
    tid = theme_id if theme_id in THEMES else DEFAULT_THEME
    colors = dict(THEMES[tid]["colors"])
    colors.update(sanitize_overrides(overrides))
    return tid, colors
