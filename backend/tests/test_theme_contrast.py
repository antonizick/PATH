"""WCAG 2.2 AA contrast of the design tokens in every look (Phase 13, ADR-0035).

Reads ``frontend/src/app.css``; no browser needed. Text pairs need 4.5:1, non-text (borders
of controls, focus ring) 3:1. The real pages are checked by axe in ``test_a11y.py``; this
catches a token edit before it ever reaches a page.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "app.css").read_text()


def _block(selector: str) -> dict[str, str]:
    m = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.S)
    assert m, selector
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", m.group(1)))


def _lum(hex_: str) -> float:
    h = hex_.strip().lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a: str, b: str) -> float:
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


dark = _block(":root")
light = {**dark, **_block("html[data-theme='light']")}
LOOKS = {
    "dark": dark,
    "light": light,
    "dark-boost": {**dark, **_block("html[data-boost='on'][data-theme='dark']")},
    "light-boost": {**light, **_block("html[data-boost='on'][data-theme='light']")},
}
TEXT = [
    "--text",
    "--text-dim",
    "--text-bright",
    "--accent",
    "--danger",
    "--success",
    "--warning",
    "--chart-tick",
]
SURFACES = ["--bg", "--bg-raised", "--bg-card", "--bg-alt"]


@pytest.mark.parametrize("look", LOOKS)
def test_text_tokens_meet_aa_on_every_surface(look: str) -> None:
    t = LOOKS[look]
    low = [
        f"{fg} on {bg}: {ratio(t[fg], t[bg]):.2f}"
        for fg in TEXT
        for bg in SURFACES
        if ratio(t[fg], t[bg]) < 4.5
    ]
    assert not low, low


@pytest.mark.parametrize("look", LOOKS)
def test_controls_and_focus_are_visible(look: str) -> None:
    t = LOOKS[look]
    for token in ("--border-strong", "--focus-ring"):
        for bg in ("--bg", "--bg-card"):
            assert ratio(t[token], t[bg]) >= 3.0, (token, bg, ratio(t[token], t[bg]))


@pytest.mark.parametrize("look", ["light", "light-boost"])
def test_light_primary_buttons_have_readable_labels(look: str) -> None:
    t = LOOKS[look]
    for bg in ("--btn-primary-bg", "--btn-accent-bg"):
        assert ratio(t["--on-accent"], t[bg]) >= 4.5, (bg, ratio(t["--on-accent"], t[bg]))
