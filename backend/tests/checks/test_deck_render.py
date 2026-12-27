"""Runnable check: deck renderer golden path + the web-slide hard requirements.

No LLM, no DB, no network — a hand-written spec in, HTML out. If this passes,
any spec-shaped input renders a working deck, so Phase 1 only has to get the
*content* right.

Run: cd backend && .venv/bin/python tests/checks/test_deck_render.py
     (writes a viewable sample deck; path printed at the end)
"""

import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.deck_template import PATH_THEME, DeckSpecError, lint_spec, render_deck  # noqa: E402

# ── Golden-path spec — what Phase 1's generator will emit ────────────────────
SPEC = {
    "version": 1,
    "title": "Firewall Rule Evaluation Order",
    "subtitle": "Module 3 · Lesson 2",
    "author": "PATH",
    "date": "28 July 2026",
    "animation_speed": "default",
    "slides": [
        {
            "type": "title",
            "heading": "Firewall Rule Evaluation Order",
            "subtitle": "How a packet finds its verdict",
            "lede": "Every packet is tested against an ordered list. Understanding that order is the difference between a rule that works and one that never fires.",
            "tags": ["Networking", "Security"],
            "audio": "audio/slide.02.mp3",
            "narration": "In this lesson we work out exactly what happens to a packet.",
        },
        {
            "type": "content-list",
            "heading": "Top-down, first-match-wins",
            "subtitle": "The evaluation loop",
            "items": [
                {"label": "Ordered", "detail": "rules evaluate from the top"},
                {"label": "Terminating", "detail": "the first match decides"},
                "Later rules never see the packet",
            ],
            "covers": ["s2"],
            "audio": "audio/slide.03.mp3",
            "narration": "A firewall does not weigh your rules against each other. " * 12,
            "citation": {"label": "NIST SP 800-41r1", "url": "https://example.org/800-41"},
        },
        {
            "type": "cards-grid",
            "heading": "Where ordering goes wrong",
            "subtitle": "Three failure modes",
            "cards": [
                {
                    "title": "Shadowed rule",
                    "points": ["A broader rule sits above it", "It never fires"],
                },
                {"title": "Permissive catch-all", "points": ["Any/any placed too high"]},
                {
                    "title": "Split intent",
                    "points": ["Allow and deny for one flow", "Separated by 40 rules"],
                },
            ],
            "covers": ["s3"],
            "audio": "audio/slide.04.mp3",
            "narration": "The first failure mode is shadowing. " * 20,
        },
        {
            "type": "cards-image",
            "heading": "Reading the rule table",
            "subtitle": "Annotated example",
            "items": ["Hit counters expose dead rules", "Zero hits after a month is a smell"],
            "image": "images/ruletable.png",
            "image_alt": "Annotated firewall rule table",
            "audio": "audio/slide.05.mp3",
            "narration": "Look at the hit counters. " * 20,
        },
        {
            "type": "closing",
            "heading": "Recap",
            "closing_line": "Order is policy",
            "closing_body": "Rules are evaluated top-down and the first match terminates.",
            "audio": "audio/slide.06.mp3",
            "narration": "To recap. " * 20,
        },
    ],
}

html = render_deck(SPEC)

# ── Structure ────────────────────────────────────────────────────────────────
assert html.startswith("<!DOCTYPE html>"), "must be a complete standalone document"
assert html.rstrip().endswith("</html>")
sections = re.findall(r'<section class="slide[^"]*"', html)
assert (
    len(sections) == len(SPEC["slides"]) + 1
), f"expected {len(SPEC['slides'])} authored slides + 1 auto intro, got {len(sections)}"
assert html.count('class="slide-num"') == len(sections), "every slide carries a slide-num span"

# ── Hard requirement 1: colors as CSS custom properties at :root ─────────────
root_block = re.search(r":root \{(.*?)\n  \}", html, re.S)
assert root_block, ":root theme block missing"
for var in ("--bg:", "--accent-primary:", "--card-border:", "--text-dim:"):
    assert var in root_block.group(1), f"{var} must be declared in :root"
assert "#00bfff" in root_block.group(1), "PATH accent should be the default theme"
# Overriding one key must not drop the rest.
themed = render_deck({**SPEC, "theme": {"accent-primary": "#d4af37"}})
assert "--accent-primary: #d4af37;" in themed and "--card-bg: #17171b;" in themed

# Theme values live in a <style> block, where HTML entity escaping is not
# decoded — entity-escaping the quotes in a font stack makes the whole custom
# property invalid and every font falls back to the initial serif. Caught in a
# browser, not by string assertions, so it gets a regression check here.
assert "--font-body: 'Inter', system-ui" in html, "font stack must keep literal quotes"
assert "&#x27;" not in root_block.group(1), "no HTML entities inside <style>"
# ...but the CSS context still has to be sealed against a breakout.
evil = render_deck(
    {
        **SPEC,
        "theme": {
            "bg": "red;} body{display:none} .x{a:b",
            "ev<il>": "#000",
            "u": "</style><script>x()</script>",
        },
    }
)
evil_root = re.search(r":root \{(.*?)\n  \}", evil, re.S).group(1)
for line in evil_root.strip().splitlines():
    decl = line.split(":", 1)[1].rstrip().removesuffix(";")  # drop our own terminator
    # One declaration in, one declaration out: nothing that could terminate it
    # or the style element survives. The payload text may remain — inert.
    assert not any(c in decl for c in "{};<>"), f"breakout char survived in {line!r}"
assert "--evil: #000;" in evil, "identifier sanitized, not dropped"
assert "</style><script>" not in evil

# ── Hard requirement 2: metadata block, upper-left, left-aligned, slide 00 ───
meta = re.search(r'<div class="metadata">(.*?)</div>\s*</div>', html, re.S)
assert meta, "title slide needs a metadata block"
assert "Author: PATH" in meta.group(1) and "28 July 2026" in meta.group(1)
assert html.index('class="metadata"') < html.index(
    'class="slide-num"'
), "metadata belongs to slide 00"
assert re.search(
    r"\.metadata \{[^}]*text-align: left;", html
), "metadata must override .title-slide centering"
assert html.count('class="metadata"') == 1, "metadata appears once, on the intro slide only"

# ── Hard requirement 3: plain-language navigation instructions on slide 00 ───
intro = html.split("</section>")[0]
for word in ("Arrow keys", "Page Up", "Page Down", "spacebar", "click"):
    assert word in intro, f"intro slide must tell the viewer about {word!r}"

# ── Hard requirement 4: nav controls lower-right, all three input paths ──────
assert re.search(
    r"\.nav-controls \{[^}]*position: fixed;[^}]*bottom: 2rem; right: 2rem;", html, re.S
)
assert 'id="prevBtn"' in html and 'id="nextBtn"' in html and 'id="autoAdvanceToggle"' in html
for key in ("ArrowDown", "ArrowRight", "PageDown", "PageUp", "Spacebar"):
    assert key in html, f"keyboard nav must handle {key}"
assert "slide.addEventListener('click'" in html, "click-anywhere advances"
assert "localStorage" in html, "auto-advance preference persists"

# ── Hard requirement 5: nav buttons resize on mobile + viewport meta ─────────
assert '<meta name="viewport" content="width=device-width, initial-scale=1.0">' in html
assert re.search(
    r"@media \(max-width: 640px\) \{.*?\.nav-btn \{ width: 88px; height: 88px;", html, re.S
)
assert re.search(r"\.nav-btn \{\s*width: 44px; height: 44px;", html), "44px desktop baseline"

# ── Hard requirement 6: audio auto-sync + autoplay-policy workaround ─────────
assert "audio.muted = true;" in html and "audio.muted = false;" in html
assert "audio.pause();" in html and "audio.currentTime = 0;" in html
assert "{ once: true }" in html, "unmute-on-first-click fallback"
assert "audio.addEventListener('ended'" in html, "ended -> auto-advance"
# Explicit per-slide audio (deviation #1) with the positional fallback intact.
assert 'data-audio="audio/slide.03.mp3"' in html
assert "slides[index].dataset.audio" in html and "audio/slide.${String(index + 1)" in html

# ── Hard requirement 7: slide numbers computed by JS, never hand-typed ───────
assert '<span class="slide-num"></span>' in html, "slide-num is empty in markup"
assert "padStart(2, '0')" in html and "lastIndex" in html
assert not re.search(r'class="slide-num">\s*\d', html), "no hand-typed slide numbers"

# ── Hard requirement 8: entrance animation, tunable from the top ────────────
assert "IntersectionObserver" in html and "observer.unobserve(entry.target)" in html
for var in (
    "--anim-duration-card:",
    "--anim-duration-fade:",
    "--anim-duration-image:",
    "--anim-stagger:",
):
    assert var in root_block.group(1), f"{var} must be tunable in the :root block"
fast = render_deck({**SPEC, "animation_speed": "fast"})
assert "--anim-duration-card: 0.72s;" in fast, "animation_speed must scale the duration vars"
assert "--anim-duration-card: 1.2s;" in html, "default keeps the template's baseline timing"

# ── Hard requirement 9: font sizes match the template baseline ──────────────
assert "font-size: clamp(2.9rem, 7vw, 5rem);" in html, "h1 baseline"
assert "font-size: clamp(2.3rem, 5vw, 3.4rem);" in html, "h2 baseline"
assert "font-size: clamp(1.3rem, 2.5vw, 1.7rem);" in html, "subtitle baseline"
assert "font-size: clamp(3.5rem, 10vw, 6.8rem);" in html, "title-slide h1 baseline"
assert ".lede-list li { font-size: 1.3rem;" in html

# ── Hard requirement 10: .lede-list width cap on image slides ────────────────
assert "section.slide:has(.shot-wrap) > .lede-list { max-width: 45%; }" in html
assert re.search(r"@media \(max-width: 768px\).*?\.lede-list \{ max-width: 100%; \}", html, re.S)

# ── Escaping — lesson bodies are not trusted input ───────────────────────────
xss = render_deck(
    {
        "title": '<script>alert("x")</script>',
        "slides": [
            {
                "type": "content-list",
                "heading": "A & B <b>",
                "items": ['" onerror="alert(1)'],
                "narration": "n",
            }
        ],
    }
)
assert "<script>alert" not in xss.replace("<script>\n", ""), "title must be escaped"
assert "&lt;script&gt;" in xss and "A &amp; B &lt;b&gt;" in xss
assert 'onerror="alert(1)' not in xss, "attribute-breaking bullet text must be escaped"

# ── Citations render, and only where present ────────────────────────────────
assert 'class="cite"' in html and "NIST SP 800-41r1" in html
assert 'href="https://example.org/800-41"' in html
# noreferrer, not just noopener: a deck's own URL is an unguessable capability,
# and without this a click on a citation hands it to the third-party site in the
# Referer header. Regression guard — this shipped wrong once.
assert 'rel="noopener noreferrer"' in html, "citation links must not leak the deck URL"
assert '<meta name="referrer" content="no-referrer">' in html, "page-level referrer policy"
assert html.count('class="cite"') == 1, "only the one slide that declared a citation"

# ── Structural errors are loud ───────────────────────────────────────────────
for bad, why in [
    ({"slides": []}, "empty slide list"),
    ({"slides": [{"type": "nope"}]}, "unknown slide type"),
    ({"slides": [{"type": "cards-image", "heading": "x"}]}, "cards-image without an image"),
    ({"slides": [{"type": "title"}], "animation_speed": "warp"}, "bad animation_speed"),
    ({"slides": ["not an object"]}, "non-object slide"),
]:
    try:
        render_deck(bad)
    except DeckSpecError:
        pass
    else:
        raise AssertionError(f"expected DeckSpecError for {why}")

# ── lint_spec: warnings, not failures ────────────────────────────────────────
assert lint_spec(SPEC) == [], f"golden spec should lint clean, got {lint_spec(SPEC)}"
noisy = lint_spec(
    {
        "slides": [
            {
                "type": "content-list",
                "heading": "Too much",
                "items": ["a", "b", "c", "d", "e", "f", "g", " ".join(["word"] * 31)],
                "narration": "",
            }
        ]
    }
)
assert any("bullets, max 6" in w for w in noisy), noisy
assert any("over 30 words" in w for w in noisy), noisy
assert any("no narration" in w for w in noisy), noisy
# A linted-dirty spec still renders — quality problems never block the build.
assert render_deck(
    {
        "title": "t",
        "slides": [{"type": "content-list", "heading": "h", "items": ["x"] * 9, "narration": ""}],
    }
)

# ── Layout variety ───────────────────────────────────────────────────────────
# Every teaching layout renders from JSON alone: no image, no font, no script
# beyond what the deck already carries. A layout that needs an asset the
# generator cannot produce is a layout that silently never gets used.
LAYOUTS = {
    "title": "Every Layout",
    "slides": [
        {
            "type": "statement",
            "heading": "The rule",
            "statement": "The first matching rule decides, and nothing after it runs.",
            "note": "Everything else in this lesson follows from that sentence.",
            "narration": "n " * 130,
        },
        {
            "type": "compare",
            "heading": "Two orderings",
            "columns": [
                {"title": "Specific first", "tone": "good", "points": ["Narrow rules on top"]},
                {"title": "Catch-all first", "tone": "bad", "points": ["Everything below is dead"]},
            ],
            "narration": "n " * 130,
        },
        {
            "type": "steps",
            "heading": "How a packet is judged",
            "steps": [
                {"title": "Read the header", "detail": "source, destination, port"},
                {"title": "Walk the list", "detail": "top to bottom"},
                "Apply the verdict",
            ],
            "narration": "n " * 130,
        },
        {
            "type": "definition",
            "heading": "Terminology",
            "term": "Shadowed rule",
            "definition": "A rule that can never match, because a broader rule sits above it.",
            "items": ["Shows zero hits forever"],
            "narration": "n " * 130,
        },
        {
            "type": "quote",
            "quote": "Order is policy. The list is the program.",
            "attribution": "NIST SP 800-41r1",
            "narration": "n " * 130,
        },
        {
            "type": "stat",
            "heading": "Scale",
            "stats": [
                {"value": "40k", "label": "rules in a large estate"},
                {"value": "18%", "label": "typically unreachable"},
            ],
            "narration": "n " * 130,
        },
        {
            "type": "timeline",
            "heading": "How rule sets rot",
            "events": [
                {"when": "Day 1", "title": "Clean list", "detail": "Twelve rules"},
                {"when": "Year 3", "title": "Nobody deletes", "detail": "Nine hundred"},
            ],
            "narration": "n " * 130,
        },
        {
            "type": "code",
            "heading": "Reading hit counters",
            "language": "bash",
            "code": "iptables -L -v -n --line-numbers | awk '$1 == 0'",
            "items": ["-v exposes packet counts", "Zero after a month is a smell"],
            "narration": "n " * 130,
        },
        # Two content-lists so the alternating split variant has something to
        # alternate between.
        {"type": "content-list", "heading": "First list", "items": ["a", "b"], "narration": "n"},
        {"type": "content-list", "heading": "Second list", "items": ["c", "d"], "narration": "n"},
    ],
}
lay = render_deck(LAYOUTS)
for marker, why in [
    ('class="statement"', "statement"),
    ('class="kicker"', "statement kicker"),
    ('class="compare-col tone-good"', "compare tone"),
    ('class="compare-col tone-bad"', "compare tone"),
    ('class="step-n">1<', "steps are numbered by the renderer"),
    ('class="step-n">3<', "a bare-string step still gets a number"),
    ('class="term"', "definition"),
    ('class="def-body"', "definition body"),
    ('class="pull-quote"', "quote"),
    ('class="attribution"', "quote attribution"),
    ('class="stat-value"', "stat"),
    ('class="tl-when"', "timeline"),
    ('<pre class="code">', "code"),
    ('class="code-lang"', "code language label"),
]:
    assert marker in lay, f"{why} did not render ({marker})"
# Slide text is escaped in every new layout too — same untrusted lesson bodies.
assert "awk &#x27;$1 == 0&#x27;" in lay, "code content must be escaped, not raw"
# The alternating split variant: second content-list only, and it must not have
# leaked back into the caller's spec.
assert lay.count('class="slide rail"') == 1, "every other content-list gets the rail variant"
assert lay.count('class="col-head"') == 1
assert all("_v" not in s for s in LAYOUTS["slides"]), "render must not mutate the spec"
# Each new layout animates on entry, or it pops in fully-formed while its
# neighbours fade — both the CSS rule and the observer's selector are needed.
observer_sel = re.search(r"entry\.target\.querySelectorAll\('([^']+)'\)", lay).group(1)
for sel in (".compare-col", ".step", ".stat", ".tl-item", ".statement", ".pull-quote", "pre.code"):
    assert f"{sel}.animating" in lay, f"{sel} has no entrance animation rule"
    assert sel in observer_sel, f"{sel} is never given .animating"

# Missing payloads are structural errors, not empty panels.
for bad, why in [
    ({"slides": [{"type": "statement", "heading": "x"}]}, "statement without text"),
    (
        {"slides": [{"type": "compare", "columns": [{"title": "only one"}]}]},
        "compare with one column",
    ),
    ({"slides": [{"type": "steps", "heading": "x"}]}, "steps without steps"),
    ({"slides": [{"type": "definition", "definition": "d"}]}, "definition without a term"),
    ({"slides": [{"type": "code", "language": "bash"}]}, "code without code"),
]:
    try:
        render_deck(bad)
    except DeckSpecError:
        pass
    else:
        raise AssertionError(f"expected DeckSpecError for {why}")

# Layout monotony is measured, not assumed — this is what "the slides are
# repetitive" means in a form the repair prompt can act on.
mono = lint_spec(
    {
        "slides": [
            {"type": "content-list", "heading": f"H{i}", "items": ["x"], "narration": "n"}
            for i in range(5)
        ]
    }
)
assert any("layout monotony" in w for w in mono), mono
assert not any(
    "layout monotony" in w for w in lint_spec(LAYOUTS)
), "a varied deck is not monotonous"
# Three slides is under the floor: a short deck has no room to vary.
assert not any(
    "layout monotony" in w
    for w in lint_spec(
        {"slides": [{"type": "content-list", "heading": "h", "items": ["x"], "narration": "n"}] * 3}
    )
)
# Per-layout caps warn without failing the render.
overfull = lint_spec(
    {
        "slides": [
            {"type": "steps", "heading": "h", "steps": [{"title": "s"}] * 9, "narration": "n"},
            {"type": "stat", "heading": "h", "stats": [{"value": "1"}] * 5, "narration": "n"},
            {
                "type": "statement",
                "heading": "h",
                "statement": " ".join(["word"] * 40),
                "narration": "n",
            },
        ]
    }
)
assert any("9 steps, max 6" in w for w in overfull), overfull
assert any("5 stats, max 3" in w for w in overfull), overfull
assert any("statement over 30 words" in w for w in overfull), overfull

# ── Palettes ─────────────────────────────────────────────────────────────────
from app.deck_themes import (  # noqa: E402
    DEFAULT_THEME,
    THEMES,
    TUNABLE,
    relative_luminance,
    resolve_theme,
    sanitize_overrides,
    theme_catalog,
)

assert len(THEMES) == 7, "seven palettes are offered at build time"
assert DEFAULT_THEME in THEMES
_keys = {k for k, _, _ in TUNABLE}
for tid, theme in THEMES.items():
    missing = set(PATH_THEME) - set(theme["colors"])
    assert not missing, f"palette {tid} is missing {missing} — those vars would fall back to blue"
    assert _keys <= set(theme["colors"]), f"palette {tid} lacks a tunable key"
    for key in _keys:
        assert re.match(
            r"^#[0-9a-fA-F]{6}$", theme["colors"][key]
        ), f"{tid}.{key} must be a 6-digit hex — a colour picker cannot show anything else"
assert all(len(t["swatch"]) >= 3 for t in theme_catalog()), "picker needs swatch colours"


# ── Readability is measured, not eyeballed ───────────────────────────────────
# These decks get shown on projectors and printed. "Light background, dark
# writing" is a contrast requirement, so it gets asserted as one — a palette
# retuned by eye cannot quietly ship unreadable body text.
def _contrast(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


assert round(_contrast("#ffffff", "#000000"), 1) == 21.0, "luminance maths sanity check"

light = [t for t in theme_catalog() if t["mode"] == "light"]
dark = [t for t in theme_catalog() if t["mode"] == "dark"]
assert len(light) >= 4, f"at least four light palettes; got {[t['id'] for t in light]}"
assert dark, "the dark palettes must not have been dropped"

for theme in theme_catalog():
    c, tid, bg = theme["colors"], theme["id"], theme["colors"]["bg"]
    # AAA for body text, AA-large for headings, AA for muted text, and the
    # non-text-contrast minimum for anything that only draws a rule or a bullet.
    for key, floor in (
        ("text", 7.0),
        ("accent-primary-bright", 4.5),
        ("text-dim", 4.5),
        ("accent-primary", 3.0),
        ("accent-success", 3.0),
        ("accent-warn", 3.0),
    ):
        got = _contrast(c[key], bg)
        assert got >= floor, f"{tid}.{key} contrast {got:.1f} against bg, need {floor}"

    if theme["mode"] == "light":
        # A light palette must actually be light *and* written in dark ink —
        # not merely higher-contrast than its own background.
        assert relative_luminance(bg) > 0.5, tid
        assert relative_luminance(c["text"]) < 0.2, f"{tid} body text is not dark ink"
        assert relative_luminance(c["card-bg"]) > 0.5, f"{tid} panels must stay light"
        # `bright` means "more prominent against this background", which inverts
        # on a light theme. Getting it backwards gives pale, unreadable headings.
        assert relative_luminance(c["accent-primary-bright"]) < relative_luminance(
            c["accent-primary"]
        ), f"{tid}: heading colour must be darker than the accent on a light background"
        assert c["glow"] == "none", f"{tid}: a glow behind dark ink reads as a printing fault"
    else:
        assert relative_luminance(bg) < 0.5, tid
        assert relative_luminance(c["accent-primary-bright"]) > relative_luminance(
            c["accent-primary"]
        ), f"{tid}: heading colour must be lighter than the accent on a dark background"

# Overrides: only tunable keys carrying a real colour survive. This is the trust
# boundary — these values end up inside a <style> block.
clean = sanitize_overrides(
    {
        "accent-primary": "#ff0000",
        "bg": " #fff ",
        "text": "red",
        "font-body": "'Evil'",
        "card-bg": "#12345",
        "unknown-key": "#000000",
        "accent-secondary": 42,
    }
)
assert clean == {"accent-primary": "#ff0000", "bg": "#fff"}, clean

tid, colors = resolve_theme("parchment", {"accent-primary": "#123456"})
assert tid == "parchment" and colors["accent-primary"] == "#123456"
assert colors["bg"] == THEMES["parchment"]["colors"]["bg"], "an override must not reset the palette"
assert (
    resolve_theme("no-such-theme", None)[0] == DEFAULT_THEME
), "unknown id falls back, never raises"
assert resolve_theme(None, None)[0] == DEFAULT_THEME

# A palette actually reaches the rendered CSS, fonts intact.
for tid in THEMES:
    _, colors = resolve_theme(tid, None)
    doc = render_deck({**SPEC, "theme": colors})
    block = re.search(r":root \{(.*?)\n  \}", doc, re.S).group(1)
    assert f"--bg: {colors['bg']};" in block, f"{tid} background did not reach :root"
    assert "--font-body: 'Inter', system-ui" in block, f"{tid} font stack mangled"
    assert "&#" not in block, f"{tid} smuggled an HTML entity into <style>"

# ── Deck imagery (docs/history/LESSON_MEDIA_PLAN Phase 9) ─────────────────────────────────
# The mission is a decent frequency of DISTINCT images. Both halves are asserted
# here because both have failed in the wild: a deck with no photos, and a deck
# with one photo repeated to hit a ratio.
from app.deck_spec import apply_images, image_mode_for, select_image_slides  # noqa: E402
from app.lesson_imagery import passes_shape, short_credit  # noqa: E402
from app.config import settings  # noqa: E402

_ten = [{"type": "content-list", "items": ["a"]} for _ in range(10)]
_chosen = select_image_slides(_ten)
assert _chosen, "no slide selected for imagery on a 10-slide deck"
_run = _best = 0
for _i in range(len(_ten)):
    _run = 0 if _i in _chosen else _run + 1
    _best = max(_best, _run)
assert _best <= settings.lesson_image_max_run, f"{_best} consecutive image-less slides"
assert len(_chosen) / len(_ten) >= settings.lesson_image_share - 0.11, "imagery share too low"

# Layouts whose content is the point are never given a backdrop.
assert select_image_slides([{"type": "code", "code": "x"}]) == []
assert select_image_slides([{"type": "compare", "columns": []}]) == []
# Text load picks the treatment (Phase 16e): a short slide gets a backdrop, a
# fuller one an inset picture beside its text. The layout itself never changes.
assert image_mode_for({"type": "content-list", "items": []}) == "backdrop"
assert image_mode_for({"type": "content-list", "items": ["a", "b", "c", "d"]}) == "inset"

# apply_images must keep the layout AND carry the credit — an uncredited CC-BY
# image in a student's deck is a licence violation, not a cosmetic gap.
_slides = [{"type": "content-list", "items": ["a"], "heading": "H"}]
_n = apply_images(
    _slides,
    [{"slide_index": 0, "rel_path": "images/x.jpg", "title": "T", "credit": "Photo: CC0 1.0"}],
)
assert _n == 1 and _slides[0]["image"] == "images/x.jpg"
assert _slides[0]["credit"] == "Photo: CC0 1.0"
assert _slides[0]["type"] == "content-list" and _slides[0]["image_mode"] == "backdrop"
# A slide whose image never resolved is left exactly as it was.
_untouched = [{"type": "content-list", "items": ["a"]}]
assert apply_images(_untouched, []) == 0 and "image" not in _untouched[0]

# Photo layouts render, tint every image, and keep the credit absolutely placed.
_photo = render_deck(
    {
        "title": "P",
        "slides": [
            {
                "type": "image-full",
                "heading": "A",
                "items": ["x"],
                "image": "images/a.jpg",
                "credit": "Photo: CC0 1.0",
                "narration": "n",
            },
            {
                "type": "image-half",
                "heading": "B",
                "items": ["y"],
                "image": "images/b.jpg",
                "credit": "Photo: X / CC BY 2.0",
                "narration": "n",
            },
            {
                "type": "image-band",
                "heading": "C",
                "image": "images/c.jpg",
                "credit": "Photo: CC0 1.0",
                "narration": "n",
            },
        ],
    }
)
assert _photo.count('class="bleed tint"') == 2, "deck images must be tinted"
assert "img-band-strip" in _photo and "img-half" in _photo
assert _photo.count('class="cite"') == 3, "every photo slide needs its credit"
# The rule that broke twice: .cite/.slide-num must stay out of the relative reset.
assert ":not(.cite):not(.slide-num)" in _photo, "credit would land on the body text"
for _src in ("images/a.jpg", "images/b.jpg", "images/c.jpg"):
    assert _photo.count(_src) == 1, f"{_src} used on more than one slide"

# Shape + credit helpers.
assert passes_shape({"width": 1600, "height": 900}, 1200)
assert not passes_shape({"width": 4000, "height": 400}, 1200)  # banner crops to nothing
assert short_credit({"license": "cc0", "license_version": "1.0"}) == "Photo: CC0 1.0"

# ── Write viewable samples ───────────────────────────────────────────────────
out = Path(tempfile.gettempdir()) / "path_deck_sample" / "index.html"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(html, encoding="utf-8")
for tid in THEMES:
    _, colors = resolve_theme(tid, None)
    (out.parent / f"layouts-{tid}.html").write_text(
        render_deck({**LAYOUTS, "theme": colors}), encoding="utf-8"
    )

print(f"deck render OK — {len(sections)} slides, {len(html):,} bytes")
print(f"layouts OK — {len(LAYOUTS['slides'])} layouts x {len(THEMES)} palettes")
print(f"sample deck: file://{out}")
print(f"layout samples: file://{out.parent}/layouts-<{'|'.join(THEMES)}>.html")
