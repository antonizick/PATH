"""Phase 16f layouts in a real browser: every slide fits 1280x720, axe is clean, offline.

A fixed spec carries each new layout and each "fuller" existing layout twice (so
both design variants render), every sample written at its caps
(`tests/deck_samples.py`). In a dark and a light theme, with name resolution
switched off:

* no slide is taller or wider than the 1280x720 viewport, and no element pokes
  outside its slide (the caps in `deck_template` are fitted here);
* axe (WCAG 2.2 A/AA, colour contrast included) reports nothing serious or critical,
  and every icon is `aria-hidden`;
* every request is a local file.

`DECK_SHOTS_DIR=<dir>` also saves one screenshot per slide and theme.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from deck_samples import FULLER, NEW_LAYOUTS, deck

from app.deck_template import render_deck
from app.deck_themes import resolve_theme

pytestmark = pytest.mark.browser

THEME_IDS = ["midnight", "parchment"]
AXE = Path(__file__).resolve().parents[2] / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
SLIDES = [*NEW_LAYOUTS, *FULLER, *NEW_LAYOUTS, *FULLER]  # second pass = variant 1

# Every element inside a slide must sit inside it. Absolutely placed chrome
# (slide number, citation) is checked too: it is inside by construction.
_OVERFLOW_JS = """
() => {
  const out = [];
  const vw = innerWidth, vh = innerHeight;
  document.querySelectorAll('section.slide').forEach((sec, i) => {
    const s = sec.getBoundingClientRect();
    if (sec.scrollHeight > vh + 1 || s.height > vh + 1) out.push(`slide ${i}: height ${Math.round(sec.scrollHeight)} > ${vh}`);
    if (sec.scrollWidth > vw + 1) out.push(`slide ${i}: width ${sec.scrollWidth} > ${vw}`);
    sec.querySelectorAll('*').forEach(el => {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return;
      if (r.left < s.left - 1 || r.right > s.right + 1 || r.top < s.top - 1 || r.bottom > s.bottom + 1)
        out.push(`slide ${i} (${sec.className}): <${el.tagName.toLowerCase()} class="${el.className.baseVal ?? el.className}"> outside`);
    });
  });
  return out;
}
"""


@pytest.fixture(scope="module")
def decks(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out = {}
    for tid in THEME_IDS:
        _, colors = resolve_theme(tid, None)
        d = tmp_path_factory.mktemp(tid)
        (d / "index.html").write_text(render_deck(deck(SLIDES, colors)), encoding="utf-8")
        out[tid] = d / "index.html"
    return out


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        yield b
        b.close()


def _open(browser, path: Path):
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    requests: list[str] = []
    page.on("request", lambda r: requests.append(r.url))
    page.goto(path.as_uri())
    page.add_style_tag(content="*{animation:none!important;transition:none!important}")
    return page, requests


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_every_layout_fits_1280x720(browser, decks, theme_id: str) -> None:
    page, requests = _open(browser, decks[theme_id])
    try:
        problems = page.evaluate(_OVERFLOW_JS)
        assert problems == [], "\n".join(problems[:12])
        assert page.locator("section.slide").count() == len(SLIDES) + 1
        assert all(u.startswith("file://") for u in requests), requests
        dest = os.environ.get("DECK_SHOTS_DIR")
        if dest:
            Path(dest).mkdir(parents=True, exist_ok=True)
            secs = page.locator("section.slide")
            for i in range(1, secs.count()):
                kind = SLIDES[i - 1]["type"]
                v = "b" if i > len(SLIDES) // 2 else "a"
                secs.nth(i).scroll_into_view_if_needed()
                secs.nth(i).screenshot(path=str(Path(dest) / f"{theme_id}-{i:02d}-{kind}-{v}.png"))
    finally:
        page.close()


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_axe_finds_nothing_serious_and_icons_are_hidden(browser, decks, theme_id: str) -> None:
    assert AXE.exists(), "run `cd frontend && npm ci` (axe-core is a devDependency)"
    page, _ = _open(browser, decks[theme_id])
    try:
        icons = page.locator("svg.ic")
        assert icons.count() >= 20
        assert page.locator("svg.ic:not([aria-hidden='true'])").count() == 0
        page.add_script_tag(path=str(AXE))
        result = page.evaluate(
            "axe.run(document, {runOnly: {type: 'tag', values: "
            "['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})"
        )
        bad = [v for v in result["violations"] if v["impact"] in ("serious", "critical")]
        detail = [
            (v["id"], [n["target"] for n in v["nodes"][:4]], v["nodes"][0].get("failureSummary"))
            for v in bad
        ]
        assert bad == [], detail
    finally:
        page.close()


def test_both_variants_render(decks) -> None:
    html = decks["midnight"].read_text()
    for marker in (
        'class="slide rail"',
        "statement-slide left",
        'class="cards outlined"',
        'class="steps row"',
        'class="definition panel"',
        "split-grid flip",
        "callout-wrap side",
        'class="layers pyramid"',
        'class="example row"',
    ):
        assert marker in html, marker
