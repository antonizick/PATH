"""Deck pictures in a real browser (Phase 16e): no overlap, AA contrast, offline.

A fixed spec with one two-tone backdrop slide and two inset slides is rendered in
a dark and a light theme, with real image files written by `lesson_imagery`, and
opened in Chromium with name resolution switched off:

* at 1280x720 and 390x844, no text box overlaps the inset picture, and every
  text box stays inside its slide;
* over the backdrop, the text meets WCAG AA against the worst pixel behind it
  (the text is made transparent, the region screenshotted, every pixel checked);
* every request is a local file: the pictures travel with the deck.

`DECK_SHOTS_DIR=<dir>` also saves one screenshot per slide, theme and viewport.
"""

from __future__ import annotations

import io
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

from app import lesson_imagery as li
from app.deck_template import render_deck
from app.deck_themes import relative_luminance, resolve_theme

pytestmark = pytest.mark.browser

VIEWPORTS = [(1280, 720), (390, 844)]
THEME_IDS = ["midnight", "parchment"]
TEXT = ".kicker, .statement, .statement-note, h2, .subtitle, li, .step-title, .step-detail, .term, .def-body"


def _photo() -> bytes:
    """A busy photo stand-in: hard light and dark bands, the worst case for a scrim."""
    im = Image.new("RGB", (1920, 1280))
    for x in range(0, 1920, 60):
        shade = 255 if (x // 60) % 2 else 0
        im.paste((shade, shade, shade), (x, 0, x + 60, 1280))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


def _spec(theme_id: str) -> dict:
    _, colors = resolve_theme(theme_id, None)
    credit = "Photo: Jane Example / CC BY 4.0"
    return {
        "title": "Pictures",
        "theme": colors,
        "animation_speed": "default",
        "slides": [
            {
                "type": "statement",
                "heading": "Why it matters",
                "statement": "Memories fade unless they are used",
                "note": "The forgetting curve is steep in the first day.",
                "image": "images/back.jpg",
                "image_alt": "a lake",
                "image_mode": "backdrop",
                "credit": credit,
                "narration": "n",
            },
            {
                "type": "content-list",
                "heading": "What helps",
                "subtitle": "Habits with evidence behind them",
                "items": [
                    {"label": "Retrieval", "detail": "test yourself before you reread the notes"},
                    {"label": "Spacing", "detail": "return to the material after a few days"},
                    {"label": "Interleaving", "detail": "mix related topics in one session"},
                    {"label": "Elaboration", "detail": "explain why each step works"},
                    "Sleep consolidates what you practised",
                ],
                "image": "images/inset.jpg",
                "image_alt": "a desk",
                "image_mode": "inset",
                "credit": credit,
                "narration": "n",
            },
            {
                "type": "steps",
                "heading": "A study week",
                "steps": [
                    {"title": "Day 1", "detail": "learn and self-test"},
                    {"title": "Day 3", "detail": "recall without notes"},
                    {"title": "Day 7", "detail": "mixed practice"},
                    {"title": "Day 14", "detail": "explain it to someone"},
                ],
                "image": "images/inset2.jpg",
                "image_alt": "a calendar",
                "image_mode": "inset",
                "credit": credit,
                "narration": "n",
            },
        ],
    }


@pytest.fixture(scope="module")
def decks(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out = {}
    raw = _photo()
    for tid in THEME_IDS:
        d = tmp_path_factory.mktemp(tid)
        (d / "images").mkdir()
        spec = _spec(tid)
        li._write_image(raw, d / "images" / "back.jpg", 1800, li.duotone_colors(spec["theme"]))
        for name in ("inset.jpg", "inset2.jpg"):
            li._write_image(raw, d / "images" / name, 1800, None)
        (d / "index.html").write_text(render_deck(spec), encoding="utf-8")
        out[tid] = d / "index.html"
    return out


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        yield b
        b.close()


def _rgb(css: str) -> tuple[int, int, int]:
    nums = css[css.index("(") + 1 : css.index(")")].replace("/", " ").replace(",", " ").split()
    return tuple(round(float(n)) for n in nums[:3])  # type: ignore[return-value]


def _lum(rgb: tuple[int, int, int]) -> float:
    return relative_luminance("#{:02x}{:02x}{:02x}".format(*rgb))


def _ratio(a: float, b: float) -> float:
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _overlap(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


def _open(browser, deck: Path, vw: int, vh: int):
    page = browser.new_page(viewport={"width": vw, "height": vh})
    requests: list[str] = []
    failed: list[str] = []
    page.on("request", lambda r: requests.append(r.url))
    # No narration in this fixture: the player's audio request is the one expected miss.
    page.on("requestfailed", lambda r: "/audio/" in r.url or failed.append(r.url))
    page.goto(deck.as_uri())
    page.add_style_tag(content="*{animation:none!important;transition:none!important}")
    page.wait_for_function("[...document.images].every(i => i.complete && i.naturalWidth > 0)")
    return page, requests, failed


@pytest.mark.parametrize("vw,vh", VIEWPORTS)
@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_inset_pictures_never_cover_text(browser, decks, theme_id: str, vw: int, vh: int) -> None:
    page, requests, failed = _open(browser, decks[theme_id], vw, vh)
    try:
        sections = page.locator("section.has-inset")
        assert sections.count() == 2
        for i in range(sections.count()):
            sec = sections.nth(i)
            sec.scroll_into_view_if_needed()
            pic = sec.locator(".inset-pic").bounding_box()
            box = sec.bounding_box()
            texts = sec.locator(".inset-text").locator(TEXT)
            assert texts.count() >= 3
            for j in range(texts.count()):
                t = texts.nth(j).bounding_box()
                assert not _overlap(t, pic), f"{theme_id} {vw}x{vh}: text {j} under the picture"
                assert t["y"] + t["height"] <= box["y"] + box["height"] + 1, "text clipped"
            credit = sec.locator(".inset-credit").bounding_box()
            assert credit["y"] >= pic["y"] + pic["height"] - 40, "credit sits under the picture"
            _shot(page, sec, f"inset{i + 1}-{theme_id}-{vw}x{vh}")
        assert failed == [], failed
        assert all(u.startswith("file://") for u in requests), requests
    finally:
        page.close()


@pytest.mark.parametrize("vw,vh", VIEWPORTS)
@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_backdrop_text_meets_aa_contrast(browser, decks, theme_id: str, vw: int, vh: int) -> None:
    page, _, failed = _open(browser, decks[theme_id], vw, vh)
    try:
        sec = page.locator("section.backdrop")
        sec.scroll_into_view_if_needed()
        _shot(page, sec, f"backdrop-{theme_id}-{vw}x{vh}")
        targets = sec.locator(".kicker, .statement, .statement-note")
        measured = []
        for j in range(targets.count()):
            el = targets.nth(j)
            color = _rgb(el.evaluate("e => getComputedStyle(e).color"))
            size = float(el.evaluate("e => parseFloat(getComputedStyle(e).fontSize)"))
            box = el.bounding_box()
            el.evaluate("e => { e.style.color = 'transparent'; e.style.textShadow = 'none'; }")
            png = page.screenshot(clip=box)
            el.evaluate("e => { e.style.color = ''; e.style.textShadow = ''; }")
            with Image.open(io.BytesIO(png)) as im:
                pixels = set(im.convert("RGB").resize((80, 20)).getdata())
            worst = min(_ratio(_lum(color), _lum(p)) for p in pixels)
            need = 3.0 if size >= 24 else 4.5  # WCAG large text: 18.66 px bold / 24 px
            measured.append(round(worst, 2))
            assert worst >= need, f"{theme_id} {vw}x{vh}: {worst:.2f} < {need} (font {size}px)"
        print(f"AA {theme_id} {vw}x{vh}: kicker, statement, note = {measured}")
        assert len(measured) == 3, measured
        assert failed == []
    finally:
        page.close()


def _shot(page, locator, name: str) -> None:
    dest = os.environ.get("DECK_SHOTS_DIR")
    if not dest:
        return
    Path(dest).mkdir(parents=True, exist_ok=True)
    locator.screenshot(path=str(Path(dest) / f"{name}.png"))


def test_the_deck_folder_is_self_contained(decks, tmp_path: Path) -> None:
    """Copied anywhere (the ZIP export, the video renderer), it still finds its pictures."""
    src = decks["midnight"].parent
    dst = tmp_path / "copy"
    shutil.copytree(src, dst)
    html = (dst / "index.html").read_text()
    for rel in ("images/back.jpg", "images/inset.jpg"):
        assert f'src="{rel}"' in html and (dst / rel).is_file()
