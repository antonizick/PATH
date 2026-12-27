"""Narrated web-slide deck renderer: slide spec (JSON) -> standalone index.html.

Phase 0 of docs/history/LESSON_MEDIA_PLAN.md. Deterministic and LLM-free — the spec comes
from `deck_spec.py` (Phase 1) at runtime, but this module never calls a model.
Rendering a hand-written spec must produce a working deck; that is the golden
path guarded by `test_deck_render.py`.

Derived from ~/.claude/skills/web-slide-presentation/template.html (the
ChessLoop pattern), reskinned to PATH's academic-dark palette. The ten "hard
requirements" in that skill's SKILL.md are the acceptance criteria and are
asserted in the test.

Two deliberate deviations from the hand-authored template, both for generated
decks:

1. **`data-audio` per section.** The skill's JS derives the audio file from DOM
   position (`audio/slide.${i+1}.mp3`). Generated decks can have slides with no
   narration, which would desync every slide after them. The path is now
   explicit per slide; JS falls back to the positional convention when absent.
2. **Citation footer** (`.cite`). Lesson bodies carry citations; a deck that
   drops them loses the provenance Learn Mode works hard to keep.

Usage:
    from app.deck_template import render_deck
    html = render_deck(spec)          # -> str, a complete standalone document
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any, Optional

from .deck_themes import DEFAULT_THEME, THEMES

__all__ = [
    "render_deck",
    "lint_spec",
    "DeckSpecError",
    "PATH_THEME",
    "SLIDE_TYPES",
    "TEACHING_TYPES",
    "IMAGE_MODES",
    "IMAGE_MODE_TYPES",
    "RENDERED_FIELDS",
    "dropped_fields",
    "REQUIRED_FIELDS",
    "MAX_BULLETS",
    "MAX_BULLET_WORDS",
    "ICON_NAMES",
    "icon_name",
]


class DeckSpecError(ValueError):
    """Spec is structurally unrenderable (unknown type, missing required key)."""


# Bookends the generator never chooses; the deck always opens and closes with
# these regardless of what the lesson contains.
BOOKEND_TYPES = ("title", "closing")

# The layouts a section can be turned into. Variety here is the whole point: a
# deck where every slide is a bulleted list teaches worse than one whose shape
# changes with the shape of the idea — a definition looks like a definition, a
# sequence looks like a sequence. See docs/history/LESSON_MEDIA_PLAN.md §4.
TEACHING_TYPES = (
    "content-list",
    "cards-grid",
    "cards-image",
    "statement",
    "compare",
    "steps",
    "definition",
    "quote",
    "stat",
    "timeline",
    "code",
    "image-full",
    "image-half",
    "image-band",
    # Phase 16f (ADR-0045): prose beside points, a highlighted idea, loops,
    # stacks, two-axis grids and worked examples each get a shape of their own.
    "split",
    "callout",
    "cycle",
    "layers",
    "matrix",
    "example",
)

SLIDE_TYPES = BOOKEND_TYPES[:1] + TEACHING_TYPES + BOOKEND_TYPES[1:]

# What each layout cannot be rendered without. Checked before render so a
# malformed slide names its own problem instead of producing an empty panel.
REQUIRED_FIELDS: dict[str, str] = {
    "cards-image": "image",
    "statement": "statement",
    "compare": "columns",
    "steps": "steps",
    "definition": "term",
    "quote": "quote",
    "stat": "stats",
    "timeline": "events",
    "code": "code",
    "image-full": "image",
    "image-half": "image",
    "image-band": "image",
    "split": "paragraph",
    "callout": "callout",
    "cycle": "stages",
    "layers": "levels",
    "matrix": "quadrants",
    "example": "problem",
}
# Shapes that stop being their shape below a count: a loop of two is a pair, a
# stack of two is a comparison, a 2x2 grid has four cells. `deck_spec` turns a
# short one into a list before it gets here; render refuses one that slips by.
MIN_UNITS: dict[str, tuple[str, int]] = {
    "cycle": ("stages", 3),
    "layers": ("levels", 3),
    "matrix": ("quadrants", 4),
}

# Content caps. Structural errors raise; these are *lint* — Phase 1 drives a
# repair retry off them rather than failing the render, so a slightly wordy
# deck still builds.
MAX_BULLETS = 6
MAX_BULLET_WORDS = 30
MAX_CARDS = 6  # .card:nth-child animation stagger is defined up to 6
MAX_COLUMNS = 3  # compare: three panels is the most that stays readable
MAX_STEPS = 6
MAX_STATS = 3
MAX_EVENTS = 5
MAX_CODE_LINES = 18
MAX_STATEMENT_WORDS = 30
MAX_QUOTE_WORDS = 45
# Phase 16f. Each was fitted at 1280x720 in the browser test (every layout at
# its caps, two themes): raise one only with that test.
MAX_SUPPORT = 3  # statement/definition supporting points
MAX_SUPPORT_WORDS = 18
MAX_EXAMPLE_WORDS = 30  # the one-sentence `example` on statement/definition/callout
MAX_TAKEAWAY_WORDS = 20
MAX_PARAGRAPH_WORDS = 80  # split
MAX_POINTS = 4  # split / callout points
MAX_POINT_WORDS = 18  # they sit in a narrower column than list bullets
MAX_CALLOUT_WORDS = 30
MAX_STAGES = 6
MAX_STAGE_WORDS = 16  # title + detail
MAX_LEVELS = 5
MAX_LEVEL_WORDS = 22
MAX_QUADRANT_WORDS = 22
MAX_WORKING = 4
MAX_WORKING_WORDS = 18
MAX_PROBLEM_WORDS = 30
MAX_RESULT_WORDS = 20

# Bundled Lucide line icons (ADR-0043), generated by scripts/build_deck_icons.py.
# The keys ARE the allowlist: a slide names an icon, and only markup from this
# file is ever drawn, so model output can never put SVG into a deck.
_ICONS: dict[str, str] = json.loads(
    Path(__file__).with_name("deck_icons.json").read_text(encoding="utf-8")
)
ICON_NAMES = tuple(sorted(_ICONS))

# PATH academic dark — mirrors frontend/src/app.css :root so a deck opened from
# the Learn screen doesn't look like a different product. One source of truth
# with the palette catalogue; `spec["theme"]` overlays whichever palette the
# student picked.
PATH_THEME = dict(THEMES[DEFAULT_THEME]["colors"])

# Maps spec.animation_speed -> multiplier on the base durations below.
_ANIM_SCALE = {"fast": 0.6, "default": 1.0, "slow": 1.6}
_ANIM_BASE = {"card": 1.2, "fade": 1.0, "image": 1.4, "stagger": 0.15}


def _e(value: Any) -> str:
    """Escape for HTML text/attribute context. Everything user- or LLM-authored
    goes through here — lesson bodies are not trusted input."""
    return html.escape("" if value is None else str(value), quote=True)


# Inside <style>, HTML entity escaping is wrong twice over: the browser doesn't
# decode entities there, so `&#x27;Inter&#x27;` is an invalid value (which took
# the whole font stack down to the initial serif), and it wouldn't stop a
# `</style>` breakout anyway. Sanitize for the CSS context instead: drop the
# characters that could terminate a declaration or the style element.
_CSS_UNSAFE = str.maketrans({c: None for c in "<>{};\\@"})


def _css_value(value: Any) -> str:
    return str(value).translate(_CSS_UNSAFE).strip()


def _css_ident(name: Any) -> str:
    """Custom-property name: [A-Za-z0-9_-] only."""
    return "".join(c for c in str(name) if c.isalnum() or c in "-_")


# ── CSS ──────────────────────────────────────────────────────────────────────
# __THEME__ / __ANIM__ sentinels rather than str.format or string.Template:
# the CSS is brace-dense and the JS below contains `${...}` literals, both of
# which collide with the stdlib substitution syntaxes.
_CSS = """
  /* ============================================================
     THEME — every color/timing knob for the whole deck lives here.
     ============================================================ */
  :root {
__THEME__
__ANIM__
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  html { scroll-snap-type: y proximity; }
  body {
    font-family: var(--font-body);
    background: var(--bg);
    color: var(--text);
    line-height: 1.6;
  }
  section.slide {
    min-height: 100vh;
    /* Bottom padding clears the fixed nav buttons (Phase 16f; was 4rem/4rem). */
    padding: 3.5rem 6vw 5rem;
    display: flex;
    flex-direction: column;
    justify-content: center;
    border-bottom: 1px solid var(--card-border);
    scroll-snap-align: start;
    position: relative;
    overflow: hidden;
  }
  section.slide::before {
    content: "";
    position: absolute;
    inset: 0;
    background:
      radial-gradient(circle at 15% 20%, color-mix(in srgb, var(--accent-primary) 6%, transparent), transparent 45%),
      radial-gradient(circle at 85% 80%, color-mix(in srgb, var(--accent-secondary) 5%, transparent), transparent 45%);
    pointer-events: none;
  }
  .slide-num {
    position: absolute;
    top: 2rem; right: 2.5rem;
    font-size: 0.8rem;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.05em;
  }
  h1, h2, .card h3 { font-family: var(--font-heading); }
  h1 {
    font-size: clamp(2.9rem, 7vw, 5rem);
    color: var(--accent-primary-bright);
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.12;
    margin-bottom: 0.5rem;
  }
  h2 {
    font-size: clamp(2.3rem, 5vw, 3.4rem);
    color: var(--accent-primary-bright);
    font-weight: 700;
    letter-spacing: -0.01em;
    line-height: 1.15; /* body's 1.6 cost a heading ~30px of empty space (16f) */
    margin-bottom: 0.4rem;
  }
  .subtitle {
    font-size: clamp(1.3rem, 2.5vw, 1.7rem);
    color: var(--accent-secondary);
    margin-bottom: 1.6rem;
    font-weight: 500;
    line-height: 1.35;
  }
  .lede {
    font-size: 1.4rem;
    color: var(--text);
    max-width: 62ch;
    margin-bottom: 1.5rem;
  }
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 1.25rem;
    margin-top: 1rem;
  }
  .card {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-left: 3px solid var(--accent-primary);
    border-radius: 10px;
    padding: 1.4rem 1.6rem;
  }
  .card h3 {
    color: var(--accent-primary-bright);
    font-size: 1.35rem;
    margin-bottom: 0.6rem;
  }
  /* Rotate the card edge through the palette's accents: three cards in a row
     all wearing the same stripe is the visual monotony this feature is fixing,
     and it costs nothing to break it here. */
  .cards .card:nth-child(3n+2) { border-left-color: var(--accent-secondary); }
  .cards .card:nth-child(3n+3) { border-left-color: var(--accent-success); }
  .card ul, .lede-list { list-style: none; }
  .card li, .lede-list li {
    padding-left: 1.3rem;
    position: relative;
    margin-bottom: 0.4rem;
    font-size: 1.15rem;
    color: var(--text);
  }
  .card li::before, .lede-list li::before {
    content: "\\25B9";
    color: var(--accent-primary);
    position: absolute;
    left: 0;
  }
  .lede-list li { font-size: 1.3rem; margin-bottom: 0.7rem; }
  .tags { display: flex; gap: 0.6rem; flex-wrap: wrap; margin-top: 1rem; }
  .tag {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    color: var(--accent-success);
    padding: 0.35rem 0.9rem;
    border-radius: 999px;
    font-size: 1rem;
    font-family: ui-monospace, "SF Mono", Consolas, monospace;
  }
  /* Citation footer — provenance carried over from the lesson body. */
  .cite {
    position: absolute;
    bottom: 1.6rem; left: 6vw;
    max-width: 70ch;
    font-size: 0.8rem;
    color: var(--text-dim);
    font-style: italic;
  }
  .cite a { color: var(--text-dim); }
  .shot-wrap {
    margin-top: 1.5rem;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid var(--card-border);
    box-shadow: var(--shadow);
    max-width: 1100px;
  }
  .shot-wrap img { display: block; width: 100%; height: auto; }
  section.slide:has(.shot-wrap) {
    display: grid;
    grid-template-columns: 1fr;
    gap: 2.5rem;
    align-content: center;
    min-height: 100vh;
    position: relative;
  }
  section.slide:has(.shot-wrap) > h2,
  section.slide:has(.shot-wrap) > .subtitle,
  section.slide:has(.shot-wrap) > .lede,
  section.slide:has(.shot-wrap) > .cards,
  section.slide:has(.shot-wrap) > .lede-list { grid-column: 1; }
  section.slide:has(.shot-wrap) > .shot-wrap {
    position: absolute;
    right: 6vw;
    top: 50%;
    transform: translateY(-50%);
    width: 45%;
    margin-top: 0;
    max-width: none;
  }
  section.slide:has(.shot-wrap) .cards {
    display: flex;
    flex-direction: column;
    max-width: 45%;
  }
  /* Pairs with .cards above — without it, list bullets wrap full-width and run
     under the absolutely-positioned image. Keep the two rules together. */
  section.slide:has(.shot-wrap) > .lede-list { max-width: 45%; }
  @media (max-width: 900px) {
    section.slide:has(.shot-wrap) { grid-template-columns: 1fr; }
    section.slide:has(.shot-wrap) > .shot-wrap { grid-column: 1; margin-top: 1.5rem; }
  }
  .title-slide { align-items: center; text-align: center; }
  .title-slide h1 { font-size: clamp(3.5rem, 10vw, 6.8rem); }
  .glow { text-shadow: var(--glow); }

  /* ============================================================
     LAYOUTS — one per shape of idea. Every one of these is driven
     entirely by the spec's `type`; none needs an image or a font
     the deck does not already carry.
     ============================================================ */

  /* content-list, rail variant: heading in a narrow left rail, list beside it.
     Assigned by the renderer to every other content-list so a run of them does
     not read as one long identical slide. (Called "split" before Phase 16f,
     which gave that name to a layout of its own.) */
  section.slide.rail {
    display: grid;
    grid-template-columns: minmax(0, 0.72fr) minmax(0, 1.28fr);
    gap: 3rem;
    align-content: center;
  }
  .col-head {
    align-self: start;
    border-left: 3px solid var(--accent-primary);
    padding-left: 1.4rem;
  }
  .col-head h2 { margin-bottom: 0.3rem; }
  .col-head .subtitle { margin-bottom: 0; }
  section.slide.rail > .rail-body { align-self: center; min-width: 0; }

  /* Icons (bundled Lucide, ADR-0043): line drawings in the text colour of
     wherever they sit; decorative, so aria-hidden in the markup. */
  svg.ic { width: 1.25em; height: 1.25em; flex: none; vertical-align: -0.22em; }
  .card h3 .ic, .step-title .ic, .cyc-title .ic {
    color: var(--accent-secondary); margin-right: 0.5rem;
  }
  .stat-ic { color: var(--accent-secondary); font-size: 2rem; margin-bottom: 0.5rem; }

  /* Supporting material (Phase 16f): a little more real content on thin
     slides, never a second idea. */
  .support {
    list-style: none;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 1rem;
    margin-top: 1.8rem;
    width: 100%;
    max-width: 68rem;
    text-align: left;
  }
  .support li {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-secondary);
    border-radius: 10px;
    padding: 0.85rem 1.1rem;
    font-size: 1.08rem;
    line-height: 1.45;
  }
  .support li:nth-child(2) { border-top-color: var(--accent-success); }
  .support li:nth-child(3) { border-top-color: var(--accent-primary); }
  .example-line, .takeaway {
    margin-top: 1.3rem;
    font-size: 1.15rem;
    max-width: 66ch;
    text-align: left;
  }
  .takeaway {
    padding: 0.65rem 1.1rem;
    border-left: 3px solid var(--accent-success);
    background: var(--card-bg);
    border-radius: 0 8px 8px 0;
  }
  .ex-tag {
    display: inline-block;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--accent-secondary);
    margin-right: 0.6rem;
  }

  /* statement — one idea, nothing else on the slide */
  .statement-slide { align-items: center; text-align: center; }
  .kicker {
    text-transform: uppercase;
    letter-spacing: 0.18em;
    font-size: 0.95rem;
    color: var(--accent-secondary);
    margin-bottom: 1.4rem;
  }
  .statement {
    font-family: var(--font-heading);
    font-size: clamp(2.1rem, 4.4vw, 3.6rem);
    line-height: 1.25;
    color: var(--accent-primary-bright);
    max-width: 24ch;
  }
  .statement-note {
    margin-top: 1.6rem;
    color: var(--text-dim);
    font-size: 1.15rem;
    max-width: 60ch;
  }
  /* A statement with supporting points steps down a size to make room. */
  .statement-slide.has-support .statement { font-size: clamp(1.8rem, 3.3vw, 2.7rem); max-width: 32ch; }
  .statement-slide.has-support .statement-note { margin-top: 1rem; }
  /* Variant: left-aligned on an accent rule instead of centred. */
  .statement-slide.left { align-items: flex-start; text-align: left; }
  .statement-slide.left .statement {
    border-left: 4px solid var(--accent-primary);
    padding-left: 1.6rem;
    max-width: 30ch;
  }
  .statement-slide.left.has-support .statement { max-width: 40ch; }

  /* compare — parallel panels sharing one frame, so the eye reads them together */
  .compare {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    margin-top: 1.4rem;
    border: 1px solid var(--card-border);
    border-radius: 12px;
    overflow: hidden;
    box-shadow: var(--shadow);
  }
  .compare-col {
    background: var(--card-bg);
    padding: 1.5rem 1.7rem;
    border-left: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-primary);
  }
  .compare-col:first-child { border-left: none; }
  .compare-col.tone-good { border-top-color: var(--accent-success); }
  .compare-col.tone-bad { border-top-color: var(--accent-warn); }
  .compare-col h3 {
    font-family: var(--font-heading);
    color: var(--accent-primary-bright);
    font-size: 1.4rem;
    margin-bottom: 0.7rem;
  }
  .compare-col.tone-good h3 { color: var(--accent-success); }
  .compare-col.tone-bad h3 { color: var(--accent-warn); }
  .compare-col ul { list-style: none; }
  .compare-col li {
    padding-left: 1.3rem;
    position: relative;
    margin-bottom: 0.45rem;
    font-size: 1.12rem;
  }
  .compare-col li::before {
    content: "\\25B9";
    color: var(--accent-primary);
    position: absolute;
    left: 0;
  }
  .compare-col.tone-good li::before { content: "\\2713"; color: var(--accent-success); }
  .compare-col.tone-bad li::before { content: "\\2715"; color: var(--accent-warn); }

  /* steps — a numbered sequence reads as a sequence */
  .steps { display: flex; flex-direction: column; gap: 1rem; margin-top: 1.4rem; max-width: 74ch; }
  .step { display: grid; grid-template-columns: 2.6rem 1fr; gap: 1.2rem; align-items: start; }
  .step-n {
    width: 2.6rem; height: 2.6rem;
    border: 1px solid var(--accent-primary);
    border-radius: 50%;
    color: var(--accent-primary);
    display: flex; align-items: center; justify-content: center;
    font-variant-numeric: tabular-nums;
    font-size: 1.1rem;
  }
  .step-title {
    font-family: var(--font-heading);
    font-size: 1.4rem;
    color: var(--accent-primary-bright);
    line-height: 1.3;
  }
  .step-detail { color: var(--text-dim); font-size: 1.1rem; }

  /* definition — term first, at the size a term deserves */
  .definition {
    margin-top: 1.2rem;
    border-left: 3px solid var(--accent-primary);
    padding-left: 1.8rem;
    max-width: 62ch;
  }
  .term {
    font-family: var(--font-heading);
    font-size: clamp(2rem, 4vw, 3rem);
    color: var(--accent-primary-bright);
    line-height: 1.2;
  }
  .def-body { font-size: 1.45rem; margin-top: 0.7rem; }
  .definition + .lede-list { margin-top: 1.4rem; }

  /* quote — a line worth hearing said slowly */
  .quote-slide { align-items: center; text-align: center; }
  .pull-quote {
    font-family: var(--font-heading);
    font-size: clamp(1.8rem, 3.6vw, 2.9rem);
    line-height: 1.35;
    max-width: 28ch;
    color: var(--text);
  }
  .pull-quote::before {
    content: "\\201C";
    display: block;
    font-size: 4rem;
    line-height: 0.6;
    color: var(--accent-primary);
    margin-bottom: 1rem;
  }
  .attribution { margin-top: 1.6rem; color: var(--text-dim); font-size: 1.1rem; }

  /* stat — figures at figure size */
  .stats { display: flex; gap: 3.5rem; flex-wrap: wrap; margin-top: 1.6rem; }
  .stat { max-width: 26ch; }
  .stat-value {
    font-family: var(--font-heading);
    font-size: clamp(2.8rem, 6.5vw, 5.2rem);
    line-height: 1;
    color: var(--accent-primary-bright);
    font-variant-numeric: tabular-nums;
  }
  .stat-label { color: var(--text-dim); margin-top: 0.6rem; font-size: 1.05rem; }

  /* timeline — ordered milestones on a spine */
  .timeline {
    margin-top: 1.4rem;
    border-left: 2px solid var(--card-border);
    padding-left: 1.8rem;
    display: flex; flex-direction: column; gap: 1.2rem;
    max-width: 70ch;
  }
  .tl-item { position: relative; }
  .tl-item::before {
    content: "";
    position: absolute;
    left: -2.28rem; top: 0.6rem;
    width: 10px; height: 10px;
    border-radius: 50%;
    background: var(--accent-primary);
    box-shadow: 0 0 0 4px var(--bg);
  }
  .tl-when { color: var(--accent-secondary); font-size: 0.95rem; letter-spacing: 0.04em; }
  .tl-title { font-family: var(--font-heading); font-size: 1.35rem; color: var(--text); }
  .tl-detail { color: var(--text-dim); font-size: 1.08rem; }

  /* code — the listing beside what it means, never the listing alone */
  .code-wrap {
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
    gap: 2.2rem;
    margin-top: 1.3rem;
    align-items: start;
  }
  pre.code {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-left: 3px solid var(--accent-secondary);
    border-radius: 10px;
    padding: 1.2rem 1.4rem;
    overflow: auto;
    max-height: 56vh;
    font-family: ui-monospace, "SF Mono", Consolas, monospace;
    font-size: 1rem;
    line-height: 1.55;
    color: var(--text);
    box-shadow: var(--shadow);
  }
  .code-lang {
    display: inline-block;
    color: var(--accent-secondary);
    font-family: ui-monospace, "SF Mono", Consolas, monospace;
    font-size: 0.85rem;
    letter-spacing: 0.08em;
    margin-bottom: 0.5rem;
  }
  .code-wrap .lede-list li { font-size: 1.15rem; }

  /* ── Variants (Phase 16f): every other slide of a layout wears its second
     look, chosen by the renderer from the slide's position, never by the
     model. Same content, same contrast and fit rules. ── */
  .cards.outlined .card {
    background: transparent;
    border: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-primary);
  }
  .cards.outlined .card:nth-child(3n+2) { border-top-color: var(--accent-secondary); }
  .cards.outlined .card:nth-child(3n+3) { border-top-color: var(--accent-success); }
  .steps.row { flex-direction: row; max-width: none; gap: 1.4rem; }
  .steps.two { display: grid; grid-auto-flow: column; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 2.6rem; max-width: none; }
  .steps.row .step { grid-template-columns: 1fr; gap: 0.7rem; flex: 1 1 0; min-width: 0;
    border-top: 2px solid var(--card-border); padding-top: 1rem; }
  .steps.row .step-n { background: var(--accent-primary); color: var(--bg); border-color: transparent; font-weight: 700; }
  .definition.panel {
    border: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-primary);
    background: var(--card-bg);
    border-radius: 12px;
    padding: 1.3rem 1.8rem;
  }
  .compare.apart { gap: 1.2rem; border: none; box-shadow: none; overflow: visible; }
  .compare.apart .compare-col,
  .compare.apart .compare-col:first-child {
    border: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-primary);
    border-radius: 12px;
    box-shadow: var(--shadow);
  }
  .compare.apart .compare-col.tone-good { border-top-color: var(--accent-success); }
  .compare.apart .compare-col.tone-bad { border-top-color: var(--accent-warn); }

  /* ── split: a short paragraph on one side, key points in a panel on the other ── */
  .split-grid {
    display: grid;
    grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr);
    gap: 2.6rem;
    align-items: start;
    margin-top: 1.2rem;
  }
  .split-grid.solo { grid-template-columns: minmax(0, 1fr); }
  .split-text { font-size: 1.32rem; line-height: 1.6; max-width: 60ch; }
  .split-points {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-left: 3px solid var(--accent-secondary);
    border-radius: 12px;
    padding: 1.2rem 1.4rem 0.6rem;
  }
  .split-points li { font-size: 1.15rem; margin-bottom: 0.6rem; }
  .split-grid.flip .split-points { order: -1; border-left-color: var(--accent-primary); }

  /* ── callout: one highlighted idea in a tinted panel ── */
  .callout-panel {
    display: flex;
    gap: 1.4rem;
    align-items: flex-start;
    background: var(--card-bg);
    border: 1px solid color-mix(in srgb, var(--accent-primary) 45%, var(--card-border));
    border-left: 5px solid var(--accent-primary);
    border-radius: 14px;
    padding: 1.5rem 1.9rem;
    margin-top: 1.2rem;
    max-width: 68rem;
    box-shadow: var(--shadow);
  }
  svg.callout-ic { width: 3rem; height: 3rem; color: var(--accent-primary-bright); vertical-align: 0; }
  .callout-text {
    font-family: var(--font-heading);
    font-size: clamp(1.5rem, 2.6vw, 2.1rem);
    line-height: 1.3;
    color: var(--text);
  }
  .callout-wrap > .lede-list { margin-top: 1.4rem; }
  .callout-wrap.side {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 2.4rem;
    align-items: center;
  }
  .callout-wrap.side > .lede-list { margin-top: 1.2rem; }

  /* ── cycle: stages around a loop, with the list beside it ── */
  .cycle-wrap {
    display: grid;
    grid-template-columns: minmax(0, 0.75fr) minmax(0, 1.25fr);
    gap: 3rem;
    align-items: center;
    margin-top: 0.8rem;
  }
  .cycle-diagram { position: relative; aspect-ratio: 1; width: min(100%, 44vh); justify-self: center; }
  .cycle-ring { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  .cycle-ring path { fill: none; stroke: var(--accent-secondary); stroke-width: 1.4; stroke-linecap: round; }
  .cycle-ring polygon { fill: var(--accent-secondary); }
  .cycle-node {
    position: absolute;
    transform: translate(-50%, -50%);
    width: 3.1rem; height: 3.1rem;
    border-radius: 50%;
    background: var(--accent-primary);
    color: var(--bg);
    display: flex; align-items: center; justify-content: center;
    font-weight: 700; font-size: 1.2rem;
    font-variant-numeric: tabular-nums;
    box-shadow: 0 0 0 6px var(--bg);
  }
  .cycle-center {
    position: absolute; left: 50%; top: 50%;
    transform: translate(-50%, -50%);
    color: var(--accent-secondary);
    font-size: clamp(2.4rem, 7vh, 4rem);
    line-height: 0;
  }
  .cycle-list { list-style: none; display: flex; flex-direction: column; gap: 0.7rem; }
  .cycle-item { display: grid; grid-template-columns: 2.2rem 1fr; gap: 0.9rem; align-items: start; }
  .cyc-n {
    width: 2.2rem; height: 2.2rem;
    border: 1px solid var(--accent-primary);
    border-radius: 50%;
    color: var(--accent-primary);
    display: flex; align-items: center; justify-content: center;
    font-size: 1rem;
    font-variant-numeric: tabular-nums;
  }
  .cyc-title { font-family: var(--font-heading); font-size: 1.22rem; color: var(--accent-primary-bright); line-height: 1.3; }
  .cyc-detail { color: var(--text-dim); font-size: 1.02rem; line-height: 1.4; }

  /* ── layers: levels stacked from the foundation up ── */
  .layers { display: flex; flex-direction: column; gap: 0.55rem; margin-top: 1.2rem; max-width: 72rem; }
  .layer {
    display: flex; gap: 1rem; align-items: center;
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-left: 4px solid var(--accent-primary);
    border-radius: 10px;
    padding: 0.7rem 1.2rem;
  }
  .layer:nth-child(3n+2) { border-left-color: var(--accent-secondary); }
  .layer:nth-child(3n+3) { border-left-color: var(--accent-success); }
  .layer-ic { color: var(--accent-secondary); font-size: 1.5rem; line-height: 0; }
  .layer-title { font-family: var(--font-heading); font-size: 1.25rem; color: var(--accent-primary-bright); line-height: 1.3; }
  .layer-detail { color: var(--text-dim); font-size: 1.04rem; line-height: 1.4; }
  .layer-tag {
    margin-left: auto; flex: none;
    font-size: 0.78rem; letter-spacing: 0.1em; text-transform: uppercase;
    color: var(--text-dim);
  }
  /* Variant: a pyramid, each level narrower than the one below it. */
  .layers.pyramid .layer { width: var(--w); align-self: center; justify-content: center; text-align: center; }
  .layers.pyramid .layer-tag { display: none; }

  /* ── matrix: a 2x2 grid on two named axes ── */
  .matrix-wrap {
    display: grid;
    grid-template-columns: 2.2rem minmax(0, 1fr);
    grid-template-rows: auto auto;
    gap: 0.6rem 0.8rem;
    margin-top: 1rem;
    max-width: 72rem;
  }
  .matrix { display: grid; grid-template-columns: 1fr 1fr; gap: 0.8rem; }
  .quad {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-top: 3px solid var(--accent-primary);
    border-radius: 10px;
    padding: 0.9rem 1.2rem;
  }
  .quad:nth-child(2) { border-top-color: var(--accent-secondary); }
  .quad:nth-child(3) { border-top-color: var(--accent-success); }
  .quad:nth-child(4) { border-top-color: var(--accent-warn); }
  .quad-label { font-family: var(--font-heading); font-size: 1.25rem; color: var(--accent-primary-bright); line-height: 1.3; }
  .quad-detail { color: var(--text-dim); font-size: 1.04rem; line-height: 1.4; margin-top: 0.2rem; }
  .axis { color: var(--accent-secondary); font-size: 0.88rem; letter-spacing: 0.12em; text-transform: uppercase; text-align: center; }
  .axis-y { writing-mode: vertical-rl; transform: rotate(180deg); align-self: center; }
  .axis-x { grid-column: 2; }

  /* ── example: problem, working, result ── */
  .example { display: flex; flex-direction: column; gap: 0.9rem; margin-top: 1.1rem; max-width: 72rem; }
  .ex-part {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-radius: 10px;
    padding: 0.9rem 1.3rem;
  }
  .ex-part p { font-size: 1.18rem; }
  .ex-result { border-left: 4px solid var(--accent-success); }
  .ex-result p { font-family: var(--font-heading); font-size: 1.3rem; color: var(--accent-primary-bright); }
  .ex-lines { list-style: none; counter-reset: ex; }
  .ex-lines li {
    counter-increment: ex;
    position: relative;
    padding-left: 2rem;
    font-size: 1.12rem;
    line-height: 1.5;
    margin-bottom: 0.25rem;
    font-variant-numeric: tabular-nums;
  }
  .ex-lines li::before {
    content: counter(ex);
    position: absolute; left: 0; top: 0.1rem;
    width: 1.4rem; height: 1.4rem;
    border-radius: 50%;
    border: 1px solid var(--accent-primary);
    color: var(--accent-primary);
    font-size: 0.8rem;
    display: flex; align-items: center; justify-content: center;
  }
  /* Variant: the three parts side by side. */
  .example.row { flex-direction: row; align-items: stretch; }
  .example.row .ex-part { flex: 1 1 0; min-width: 0; }
  .example.row .ex-working { flex-grow: 1.4; }

  @media (max-width: 900px) {
    .code-wrap { grid-template-columns: 1fr; }
    section.slide.rail { grid-template-columns: 1fr; gap: 1.6rem; }
    .split-grid, .callout-wrap.side, .cycle-wrap { grid-template-columns: 1fr; gap: 1.4rem; }
    .cycle-diagram { width: min(70%, 30vh); }
    .steps.row, .example.row { flex-direction: column; }
    .steps.two { display: flex; flex-direction: column; }
    .layers.pyramid .layer { width: 100%; }
  }
  /* Inside an inset picture's text column, two-column layouts stack. */
  .inset-text .split-grid, .inset-text .callout-wrap.side { grid-template-columns: 1fr; gap: 1.2rem; }

  /* ============================================================
     PHOTOGRAPHY — Openverse imagery resolved by lesson_imagery.py.
     Every rule assumes the source is a stranger: unknown aspect,
     unknown palette, unknown quality. object-fit:cover + a fixed
     aspect-ratio + one shared treatment is what makes unrelated
     photos read as one deck instead of a clipart collage.
     Editorial only — these carry tone, never the explanation.
     ============================================================ */
  .bleed { position: absolute; inset: 0; z-index: 0; overflow: hidden; }
  .bleed img { width: 100%; height: 100%; object-fit: cover; display: block; }
  /* Text must out-paint the backdrop, which needs `position` for z-index to
     apply. `.cite` and `.slide-num` are ALREADY absolute — forcing relative on
     them drops the credit onto the body text and moves the slide number to the
     left margin. Exclude them; raise their z-index instead. */
  section.slide.has-bleed > *:not(.bleed):not(.cite):not(.slide-num) {
    position: relative;
    z-index: 1;
  }
  section.slide.has-bleed > .cite,
  section.slide.has-bleed > .slide-num { z-index: 2; }
  .bleed::after {
    content: "";
    position: absolute;
    inset: 0;
    background:
      linear-gradient(90deg, var(--bg) 0%,
        color-mix(in srgb, var(--bg) 90%, transparent) 42%,
        color-mix(in srgb, var(--bg) 55%, transparent) 100%),
      linear-gradient(0deg, color-mix(in srgb, var(--bg) 80%, transparent) 0%, transparent 45%);
  }
  .bleed.center::after {
    background: radial-gradient(ellipse at center,
      color-mix(in srgb, var(--bg) 82%, transparent) 0%,
      color-mix(in srgb, var(--bg) 92%, transparent) 60%, var(--bg) 100%);
  }
  /* Duotone. The single treatment that makes retrieved photography look
     commissioned; applied to every deck image so a lesson never looks like a
     scrapbook. Light palettes get a gentler hand — a heavy multiply on paper
     reads as a printing fault. */
  .bleed.tint img { filter: grayscale(1) contrast(1.08) brightness(0.82); }
  .bleed.tint::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: 1;
    background: var(--accent-primary);
    mix-blend-mode: color;
    opacity: 0.55;
  }
  section.slide.img-half > .bleed { left: auto; width: 46%; }
  section.slide.img-half > .bleed::after {
    background: linear-gradient(90deg, var(--bg) 0%,
      color-mix(in srgb, var(--bg) 30%, transparent) 22%, transparent 55%);
  }
  section.slide.img-half > *:not(.bleed) { max-width: 50%; }
  /* Two-tone backdrop (Phase 16e). The file is already a duotone in the
     theme's background and accent (lesson_imagery.duotone_colors), so CSS adds
     no filter; the scrim keeps text at WCAG AA over it (measured in
     tests/test_deck_images_browser.py). Left-aligned slides fade from the text
     side; centred ones keep a soft pool behind the words and show the picture
     at the edges. */
  .bleed.duo::after {
    background:
      linear-gradient(90deg, color-mix(in srgb, var(--bg) 95%, transparent) 0%,
        color-mix(in srgb, var(--bg) 90%, transparent) 55%,
        color-mix(in srgb, var(--bg) 45%, transparent) 100%);
  }
  .bleed.duo.center::after {
    background: radial-gradient(ellipse at center,
      color-mix(in srgb, var(--bg) 93%, transparent) 0%,
      color-mix(in srgb, var(--bg) 89%, transparent) 50%,
      color-mix(in srgb, var(--bg) 40%, transparent) 100%);
  }
  /* Small secondary text drops its dim colour over a picture: dim on a busy
     ground is where AA was lost (measured). */
  section.slide.backdrop .statement-note,
  section.slide.backdrop .subtitle,
  section.slide.backdrop .attribution,
  section.slide.backdrop .ex-tag,
  section.slide.backdrop .kicker { color: var(--text); }
  @media (max-width: 768px) {
    /* Text spans the full width here, so the picture shows as a texture only. */
    .bleed.duo::after, .bleed.duo.center::after {
      background: color-mix(in srgb, var(--bg) 90%, transparent);
    }
  }
  section.slide.backdrop > .lede-list { max-width: 60ch; }
  /* Inset picture (Phase 16e): the layout's own body in a text column and a
     framed picture beside it, natural colour with a light theme grade. The
     grade is CSS, so the stored file never needs refetching for a re-theme. */
  .inset-grid {
    display: grid;
    grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
    gap: clamp(1.5rem, 3.5vw, 3.5rem);
    align-items: center;
  }
  .inset-text { min-width: 0; }
  .inset-text .steps, .inset-text .definition { max-width: none; }
  .inset-text .cards { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
  .inset-pic { margin: 0; min-width: 0; }
  .inset-frame {
    position: relative;
    aspect-ratio: 4 / 3;
    max-height: 68vh;
    border-radius: 14px;
    overflow: hidden;
    border: 1px solid color-mix(in srgb, var(--accent-primary) 55%, var(--card-border));
    box-shadow: var(--shadow);
  }
  .inset-frame img {
    width: 100%; height: 100%;
    object-fit: cover; display: block;
    filter: saturate(0.9) contrast(1.03);
  }
  .inset-frame::after {
    content: "";
    position: absolute; inset: 0;
    background: var(--accent-primary);
    mix-blend-mode: soft-light;
    opacity: 0.18;
    pointer-events: none;
  }
  .inset-credit {
    margin-top: 0.55rem;
    font-size: 0.8rem;
    line-height: 1.35;
    color: var(--text-dim);
    font-style: italic;
  }
  @media (max-width: 900px) {
    .inset-grid { grid-template-columns: 1fr; gap: 1.4rem; }
    .inset-frame { aspect-ratio: 16 / 9; max-height: 38vh; }
  }
  .img-band-strip {
    margin-top: 2rem;
    width: 100%;
    aspect-ratio: 21 / 5;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid var(--card-border);
    box-shadow: var(--shadow);
    position: relative;
  }
  .img-band-strip img { width: 100%; height: 100%; object-fit: cover; display: block;
                        filter: grayscale(1) contrast(1.08) brightness(0.85); }
  .img-band-strip::after {
    content: "";
    position: absolute; inset: 0;
    background: var(--accent-primary);
    mix-blend-mode: color;
    opacity: 0.55;
  }

  /* Entrance animations — durations/stagger driven by the vars above */
  @keyframes slideInLeft {
    from { opacity: 0; transform: translateX(-30px); }
    to   { opacity: 1; transform: translateX(0); }
  }
  @keyframes slideInRightPositioned {
    from { opacity: 0; transform: translateY(-50%) translateX(30px); }
    to   { opacity: 1; transform: translateY(-50%) translateX(0); }
  }
  @keyframes fadeIn {
    from { opacity: 0; }
    to   { opacity: 1; }
  }
  .card.animating { animation: slideInLeft var(--anim-duration-card) var(--anim-ease) both; }
  .card.animating:nth-child(2) { animation-delay: calc(var(--anim-stagger) * 1); }
  .card.animating:nth-child(3) { animation-delay: calc(var(--anim-stagger) * 2); }
  .card.animating:nth-child(4) { animation-delay: calc(var(--anim-stagger) * 3); }
  .card.animating:nth-child(5) { animation-delay: calc(var(--anim-stagger) * 4); }
  .card.animating:nth-child(6) { animation-delay: calc(var(--anim-stagger) * 5); }
  section.slide:has(.shot-wrap) > .shot-wrap.animating {
    animation: slideInRightPositioned var(--anim-duration-image) var(--anim-ease) both !important;
  }
  .lede-list li.animating { animation: fadeIn var(--anim-duration-fade) var(--anim-ease) both; }
  /* The layouts added for variety animate on the same clock as the cards, so a
     mixed deck does not feel like two different products. */
  .compare-col.animating, .step.animating, .stat.animating, .tl-item.animating {
    animation: slideInLeft var(--anim-duration-card) var(--anim-ease) both;
  }
  .compare-col.animating:nth-child(2), .step.animating:nth-child(2),
  .stat.animating:nth-child(2), .tl-item.animating:nth-child(2) { animation-delay: calc(var(--anim-stagger) * 1); }
  .compare-col.animating:nth-child(3), .step.animating:nth-child(3),
  .stat.animating:nth-child(3), .tl-item.animating:nth-child(3) { animation-delay: calc(var(--anim-stagger) * 2); }
  .step.animating:nth-child(4), .tl-item.animating:nth-child(4) { animation-delay: calc(var(--anim-stagger) * 3); }
  .step.animating:nth-child(5), .tl-item.animating:nth-child(5) { animation-delay: calc(var(--anim-stagger) * 4); }
  .step.animating:nth-child(6) { animation-delay: calc(var(--anim-stagger) * 5); }
  .statement.animating, .pull-quote.animating, .definition.animating,
  pre.code.animating { animation: fadeIn var(--anim-duration-fade) var(--anim-ease) both; }
  /* Phase 16f layouts: panels fade, enumerated parts slide in on the stagger. */
  .split-text.animating, .split-points.animating, .callout-panel.animating,
  .cycle-diagram.animating, .support li.animating, .example-line.animating,
  .takeaway.animating { animation: fadeIn var(--anim-duration-fade) var(--anim-ease) both; }
  .cycle-item.animating, .layer.animating, .quad.animating, .ex-part.animating {
    animation: slideInLeft var(--anim-duration-card) var(--anim-ease) both;
  }
  .cycle-item.animating:nth-child(2), .layer.animating:nth-child(2), .quad.animating:nth-child(2),
  .ex-part.animating:nth-child(2), .support li.animating:nth-child(2) { animation-delay: calc(var(--anim-stagger) * 1); }
  .cycle-item.animating:nth-child(3), .layer.animating:nth-child(3), .quad.animating:nth-child(3),
  .ex-part.animating:nth-child(3), .support li.animating:nth-child(3) { animation-delay: calc(var(--anim-stagger) * 2); }
  .cycle-item.animating:nth-child(4), .layer.animating:nth-child(4), .quad.animating:nth-child(4) { animation-delay: calc(var(--anim-stagger) * 3); }
  .cycle-item.animating:nth-child(5), .layer.animating:nth-child(5) { animation-delay: calc(var(--anim-stagger) * 4); }
  .cycle-item.animating:nth-child(6) { animation-delay: calc(var(--anim-stagger) * 5); }
  .takeaway.animating { animation-delay: calc(var(--anim-stagger) * 6); }
  /* Reduced motion: everything is simply there, and slides change without
     a scroll animation (see the player script). */
  @media (prefers-reduced-motion: reduce) {
    .animating { animation: none !important; }
  }
  /* Photography settles; it never slides. A backdrop that moves pulls the eye
     off the words it exists to support. */
  .bleed.animating, .img-band-strip.animating, .inset-pic.animating {
    animation: fadeIn var(--anim-duration-image) var(--anim-ease) both;
  }
  .lede-list li.animating:nth-child(2) { animation-delay: calc(var(--anim-stagger) * 1); }
  .lede-list li.animating:nth-child(3) { animation-delay: calc(var(--anim-stagger) * 2); }
  .lede-list li.animating:nth-child(4) { animation-delay: calc(var(--anim-stagger) * 3); }
  .lede-list li.animating:nth-child(5) { animation-delay: calc(var(--anim-stagger) * 4); }
  .lede-list li.animating:nth-child(6) { animation-delay: calc(var(--anim-stagger) * 5); }

  @media (max-width: 768px) {
    section.slide { padding: 2.5rem 4vw; }
    .cards { grid-template-columns: 1fr; gap: 1rem; }
    section.slide:has(.shot-wrap) { grid-template-columns: 1fr; }
    section.slide:has(.shot-wrap) > .shot-wrap {
      position: relative; right: auto; top: auto; transform: none;
      width: 100%; margin-top: 1.5rem; max-width: 100%;
    }
    section.slide:has(.shot-wrap) > .lede-list { max-width: 100%; }
    section.slide:has(.shot-wrap) .cards { max-width: 100%; }
    h1 { font-size: clamp(2.1rem, 6vw, 3.2rem); }
    h2 { font-size: clamp(1.6rem, 4.5vw, 2.2rem); }
    .cite { left: 4vw; bottom: 1rem; font-size: 0.7rem; }
    .stats { gap: 1.8rem; }
    .steps { gap: 0.8rem; }
    .step { grid-template-columns: 2.1rem 1fr; gap: 0.9rem; }
    .step-n { width: 2.1rem; height: 2.1rem; font-size: 0.95rem; }
    .statement, .pull-quote { max-width: 100%; }
    .definition, .timeline { padding-left: 1.1rem; }
  }
  .nav-controls {
    position: fixed;
    bottom: 2rem; right: 2rem;
    display: flex; gap: 0.75rem;
    align-items: center;
    z-index: 1000;
  }
  .nav-btn {
    width: 44px; height: 44px;
    border: 1px solid var(--card-border);
    background: color-mix(in srgb, var(--card-bg) 85%, transparent);
    color: var(--text-dim);
    border-radius: 8px;
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
    font-size: 1.2rem;
    transition: all 0.2s ease;
    backdrop-filter: blur(8px);
  }
  .nav-btn:hover { background: var(--card-bg); color: var(--text); border-color: var(--accent-primary); }
  .nav-btn:active { transform: scale(0.95); }
  .metadata {
    position: absolute;
    top: 2rem; left: 2.5rem;
    font-size: 0.85rem;
    color: var(--text-dim);
    line-height: 1.2;
    text-align: left;
  }
  .metadata .title { font-size: 1.1rem; font-weight: 600; color: var(--text-dim); margin-bottom: 0.05rem; }
  .metadata .author { font-size: 0.9rem; margin-bottom: 0.05rem; }
  .metadata .date { font-size: 0.75rem; }
  @media (max-width: 640px) {
    .nav-controls { bottom: 1rem; right: 1rem; gap: 1rem; }
    .nav-btn { width: 88px; height: 88px; font-size: 1.8rem; }
    .metadata { font-size: 0.7rem; top: 1rem; left: 1rem; }
    .metadata .title { font-size: 0.9rem; }
    .metadata .author { font-size: 0.75rem; }
  }
"""

# ── JS ───────────────────────────────────────────────────────────────────────
_JS = """
  const slides = document.querySelectorAll('section.slide');
  let currentSlide = 0;
  const audio = document.createElement('audio');
  audio.style.display = 'none';
  audio.muted = true;
  document.body.appendChild(audio);

  // Auto-number every slide: "NN / total" — never hand-typed in markup.
  const lastIndex = slides.length - 1;
  slides.forEach((slide, i) => {
    const el = slide.querySelector('.slide-num');
    if (el) el.textContent = `${String(i).padStart(2, '0')}  / ${String(lastIndex).padStart(2, '0')}`;
  });

  // Explicit per-slide audio (data-audio); positional convention is the
  // fallback so a hand-edited deck still behaves like the skill template.
  function audioFor(index) {
    const declared = slides[index] && slides[index].dataset.audio;
    if (declared) return declared;
    return `audio/slide.${String(index + 1).padStart(2, '0')}.mp3`;
  }

  let autoAdvanceEnabled = localStorage.getItem('autoAdvanceEnabled') !== 'false';
  const autoAdvanceToggle = document.getElementById('autoAdvanceToggle');
  autoAdvanceToggle.checked = autoAdvanceEnabled;
  autoAdvanceToggle.addEventListener('change', () => {
    autoAdvanceEnabled = autoAdvanceToggle.checked;
    localStorage.setItem('autoAdvanceEnabled', autoAdvanceEnabled);
  });

  audio.addEventListener('ended', () => {
    if (autoAdvanceEnabled) scrollToSlide(currentSlide + 1);
  });

  function scrollToSlide(index) {
    if (index < 0 || index >= slides.length) return;
    currentSlide = index;
    audio.pause();
    audio.currentTime = 0;
    audio.src = audioFor(currentSlide);
    audio.play().catch(() => {});
    slides[currentSlide].scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth' });
  }
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  document.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ' || e.key === 'Spacebar') {
      e.preventDefault();
      scrollToSlide(currentSlide + 1);
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft' || e.key === 'PageUp') {
      e.preventDefault();
      scrollToSlide(currentSlide - 1);
    }
  });

  document.getElementById('nextBtn').addEventListener('click', () => scrollToSlide(currentSlide + 1));
  document.getElementById('prevBtn').addEventListener('click', () => scrollToSlide(currentSlide - 1));

  slides.forEach(slide => {
    slide.addEventListener('click', (e) => {
      if (e.target.closest('button, input, label, a')) return;
      scrollToSlide(currentSlide + 1);
    });
  });

  window.addEventListener('scroll', () => {
    let scrollPosition = window.scrollY + window.innerHeight / 2;
    slides.forEach((slide, index) => {
      if (slide.offsetTop <= scrollPosition && slide.offsetTop + slide.offsetHeight > scrollPosition) {
        currentSlide = index;
      }
    });
  });

  const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.querySelectorAll('.card, .shot-wrap, .lede-list li, .compare-col, .step, .stat, .tl-item, .statement, .pull-quote, .definition, pre.code, .bleed, .img-band-strip, .inset-pic, .split-text, .split-points, .callout-panel, .cycle-diagram, .cycle-item, .layer, .quad, .ex-part, .support li, .example-line, .takeaway').forEach(el => el.classList.add('animating'));
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.1 });
  slides.forEach(slide => observer.observe(slide));

  // Fit (Phase 16f): a slide whose content is taller than the screen is scaled
  // down as a whole (CSS zoom on its content, never below FIT_MIN) instead of
  // spilling past the bottom edge, in the player and in the video export alike.
  // Narrow screens keep their stacked, scrolling layout.
  const FIT_MIN = 0.72;
  function fitSlides() {
    const vh = window.innerHeight;
    slides.forEach(sec => {
      const parts = [...sec.children].filter(el => !el.matches('.bleed, .slide-num, .cite, .metadata'));
      parts.forEach(el => { el.style.zoom = ''; });
      delete sec.dataset.fit;
      if (window.innerWidth < 900 || sec.scrollHeight <= vh + 1) return;
      const cs = getComputedStyle(sec);
      const pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
      let z = 1;
      for (let k = 0; k < 4 && sec.scrollHeight > vh + 1 && z > FIT_MIN; k++) {
        z = Math.max(FIT_MIN, z * (vh - pad) / (sec.scrollHeight - pad) - 0.01);
        parts.forEach(el => { el.style.zoom = z.toFixed(3); });
      }
      sec.dataset.fit = z.toFixed(2);
    });
  }
  fitSlides();
  window.addEventListener('resize', fitSlides);
  if (document.fonts) document.fonts.ready.then(fitSlides);

  // Auto-play slide 0 narration on load (starts muted, unmutes shortly after
  // to satisfy browser autoplay policy; falls back to unmute-on-first-click).
  audio.src = audioFor(0);
  audio.play().then(() => {
    setTimeout(() => { audio.muted = false; }, 100);
  }).catch(() => {
    document.addEventListener('click', () => { audio.muted = false; }, { once: true });
  });
"""


# ── Slide renderers ──────────────────────────────────────────────────────────
def _attrs(slide: dict[str, Any]) -> str:
    audio = slide.get("audio")
    return f' data-audio="{_e(audio)}"' if audio else ""


def _cite_inner(slide: dict[str, Any]) -> str:
    cite = slide.get("citation")
    if not cite:
        return ""
    label = cite.get("label") or cite.get("title") or cite.get("url") or "Source"
    url = cite.get("url")
    # noreferrer, not just noopener: the deck's own URL is a capability (it is
    # served from an unguessable path), and without this a single click on a
    # citation hands that URL to the third-party site in the Referer header.
    return (
        f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(label)}</a>'
        if url
        else _e(label)
    )


def _cite(slide: dict[str, Any]) -> str:
    inner = _cite_inner(slide)
    return f'\n  <p class="cite">Source: {inner}</p>' if inner else ""


def _foot(slide: dict[str, Any]) -> str:
    """Source and photo credit on ONE footer line. Both are absolutely placed in
    the same corner, so two separate lines would print on top of each other."""
    inner = _cite_inner(slide)
    parts = ([f"Source: {inner}"] if inner else []) + (
        [_e(slide["credit"])] if slide.get("credit") else []
    )
    return f'\n  <p class="cite">{" · ".join(parts)}</p>' if parts else ""


IMAGE_MODES = ("backdrop", "inset")
# Which layouts draw a picture in each mode (Phase 16e). A new layout opts in by
# building its body and returning `_frame(slide, body, klass)`, then adding its
# type here; `dropped_fields` and the tests check it keeps all its text.
IMAGE_MODE_TYPES: dict[str, frozenset[str]] = {
    "backdrop": frozenset({"statement", "quote", "definition", "content-list"}),
    "inset": frozenset(
        {"content-list", "steps", "definition", "cards-grid", "split", "callout", "example"}
    ),
}


def _mode(slide: dict[str, Any]) -> Optional[str]:
    mode = slide.get("image_mode") if slide.get("image") else None
    return mode if mode in IMAGE_MODES and slide.get("type") in IMAGE_MODE_TYPES[mode] else None


def icon_name(value: Any) -> Optional[str]:
    """The bundled icon a slide's `icon` value names, or None. Lenient about
    case and spaces ("Graduation Cap"), strict about membership."""
    if not isinstance(value, str):
        return None
    key = "-".join(value.strip().lower().replace("_", " ").split())
    return key if key in _ICONS else None


def _icon(value: Any, klass: str = "ic") -> str:
    """Inline SVG for an allowlisted icon name, or "" for anything else. The
    markup comes only from the vendored file; `value` is used as a lookup key
    and never written into the page."""
    key = icon_name(value)
    if not key:
        return ""
    return (
        f'<svg class="{klass}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true" focusable="false">{_ICONS[key]}</svg>'
    )


def _takeaway(slide: dict[str, Any]) -> str:
    text = slide.get("takeaway")
    if not text or not isinstance(text, str):
        return ""
    return f'\n  <p class="takeaway"><span class="ex-tag">Takeaway</span>{_e(text)}</p>'


def _example_line(slide: dict[str, Any]) -> str:
    text = slide.get("example")
    if not text or not isinstance(text, str):
        return ""
    return f'\n  <p class="example-line"><span class="ex-tag">Example</span>{_e(text)}</p>'


def _support(slide: dict[str, Any]) -> str:
    """statement/definition: 2-3 supporting points and/or a one-line example."""
    points = [p for p in (slide.get("support") or []) if p]
    out = f'\n  <ul class="support">\n{_bullets(points)}\n  </ul>' if points else ""
    return out + _example_line(slide)


def _frame(
    slide: dict[str, Any], body: str, klass: str = "slide", center: Optional[bool] = None
) -> str:
    """Wrap a layout's body in its section, with the slide's picture if any.

    backdrop: a full-bleed two-tone picture under a scrim, text on top.
    inset: the body in a text column (~60%) and a framed picture (~40%) with
    its credit under it; stacked on narrow screens. Text never sits under the
    picture in either mode, and the body is the layout's own, untouched.
    """
    mode = _mode(slide)
    num = '\n  <span class="slide-num"></span>\n'
    if mode == "inset":
        alt, src = _e(slide.get("image_alt", "")), _e(slide["image"])
        credit = slide.get("credit")
        return (
            f'<section class="{klass} has-inset"{_attrs(slide)}>{num}'
            '  <div class="inset-grid">\n'
            f'    <div class="inset-text">\n{body}\n    </div>\n'
            '    <figure class="inset-pic">\n'
            f'      <div class="inset-frame"><img src="{src}" alt="{alt}"></div>\n'
            + (
                f'      <figcaption class="inset-credit">{_e(credit)}</figcaption>\n'
                if credit
                else ""
            )
            + "    </figure>\n  </div>"
            f"{_cite(slide)}\n</section>"
        )
    if mode == "backdrop":
        if center is None:
            center = "statement-slide" in klass or "quote-slide" in klass
        return (
            f'<section class="{klass} has-bleed backdrop"{_attrs(slide)}>'
            f"{_bleed(slide, center=center, duo=True)}{num}{body}{_foot(slide)}\n</section>"
        )
    return f'<section class="{klass}"{_attrs(slide)}>{num}{body}{_cite(slide)}\n</section>'


def _bullets(items: list[Any]) -> str:
    """`items` entries are either plain strings or {label, detail} dicts."""
    out = []
    for item in items:
        if isinstance(item, dict):
            label, detail = item.get("label", ""), item.get("detail", "")
            body = (
                f"<strong>{_e(label)}</strong> — {_e(detail)}"
                if label and detail
                else _e(label or detail)
            )
        else:
            body = _e(item)
        out.append(f"    <li>{body}</li>")
    return "\n".join(out)


def _cards(cards: list[dict[str, Any]]) -> str:
    out = []
    for card in cards:
        points = _bullets(card.get("points", []))
        out.append(
            '    <div class="card">\n'
            f'      <h3>{_icon(card.get("icon"))}{_e(card.get("title", ""))}</h3>\n'
            f"      <ul>{points}</ul>\n"
            "    </div>"
        )
    return "\n".join(out)


def _subtitle(slide: dict[str, Any]) -> str:
    sub = slide.get("subtitle")
    return f'\n  <p class="subtitle">{_e(sub)}</p>' if sub else ""


def _render_title(slide: dict[str, Any], meta: Optional[str]) -> str:
    tags = slide.get("tags") or []
    tag_html = ""
    if tags:
        spans = "".join(f'<span class="tag">{_e(t)}</span>' for t in tags)
        tag_html = f'\n  <div class="tags" style="justify-content:center">{spans}</div>'
    lede = slide.get("lede")
    lede_html = (
        f'\n  <p class="lede" style="max-width:70ch;text-align:center;margin:0 auto 1.5rem">{_e(lede)}</p>'
        if lede
        else ""
    )
    bleed = _bleed(slide, center=True)
    klass = "slide title-slide has-bleed" if bleed else "slide title-slide"
    return (
        f'<section class="{klass}"{_attrs(slide)}>'
        f"{bleed}"
        f"{meta or ''}\n"
        f'  <span class="slide-num"></span>\n'
        f'  <h1 class="glow">{_e(slide.get("heading", ""))}</h1>'
        f"{_subtitle(slide)}{lede_html}{tag_html}{_credit(slide)}{_cite(slide)}\n"
        f"</section>"
    )


def _render_content_list(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """The workhorse list. Two presentations of the same content: stacked, and a
    split rail where the heading sits in its own column. The renderer alternates
    them (see `render_deck`) so a run of list slides doesn't read as one slide
    repeated — no spec change, no risk of losing content."""
    body = (
        f'  <ul class="lede-list">\n{_bullets(slide.get("items", []))}\n  </ul>{_takeaway(slide)}'
    )
    if not _mode(slide) and slide.get("_v") == 1:
        return _frame(
            slide,
            '\n  <div class="col-head">\n'
            f'    <h2>{_e(slide.get("heading", ""))}</h2>{_subtitle(slide)}\n'
            f'  </div>\n  <div class="rail-body">\n{body}\n  </div>',
            "slide rail",
        )
    return _frame(slide, f"{_head(slide)}{body}")


def _head(slide: dict[str, Any]) -> str:
    """h2 + optional subtitle — shared by every non-bookend layout."""
    return f'  <h2>{_e(slide.get("heading", ""))}</h2>{_subtitle(slide)}\n'


def _render_statement(slide: dict[str, Any], _meta: Optional[str]) -> str:
    kicker = slide.get("heading")
    note = slide.get("note")
    support = _support(slide)
    body = (
        (f'  <p class="kicker">{_e(kicker)}</p>\n' if kicker else "")
        + f'  <p class="statement">{_e(slide["statement"])}</p>'
        + (f'\n  <p class="statement-note">{_e(note)}</p>' if note else "")
        + support
    )
    klass = "slide statement-slide"
    left = slide.get("_v") == 1
    if left:
        klass += " left"
    if slide.get("support"):
        klass += " has-support"
    return _frame(slide, body, klass, center=not left)


_TONES = {"good": "tone-good", "bad": "tone-bad"}


def _render_compare(slide: dict[str, Any], _meta: Optional[str]) -> str:
    cols = []
    for col in slide["columns"]:
        if not isinstance(col, dict):
            col = {"title": str(col)}
        tone = _TONES.get(str(col.get("tone", "")).lower(), "")
        points = _bullets(col.get("points", []))
        cols.append(
            f'    <div class="compare-col {tone}">\n'
            f'      <h3>{_e(col.get("title", ""))}</h3>\n'
            f"      <ul>{points}</ul>\n"
            "    </div>"
        )
    apart = " apart" if slide.get("_v") == 1 else ""
    return _frame(
        slide,
        f"{_head(slide)}"
        f'  <div class="compare{apart}">\n' + "\n".join(cols) + "\n  </div>" + _takeaway(slide),
    )


def _render_steps(slide: dict[str, Any], _meta: Optional[str]) -> str:
    items = []
    for n, step in enumerate(slide["steps"], start=1):
        if isinstance(step, dict):
            title, detail = step.get("title", ""), step.get("detail", "")
            icon = _icon(step.get("icon"))
        else:
            title, detail, icon = str(step), "", ""
        items.append(
            '    <div class="step">\n'
            f'      <div class="step-n">{n}</div>\n'
            "      <div>\n"
            f'        <div class="step-title">{icon}{_e(title)}</div>\n'
            + (f'        <div class="step-detail">{_e(detail)}</div>\n' if detail else "")
            + "      </div>\n    </div>"
        )
    # Variant: a horizontal track with filled badges, for a short sequence on a
    # slide without a picture (four columns is the most that stays readable).
    row = " row" if slide.get("_v") == 1 and not _mode(slide) and len(items) <= 4 else ""
    # Five or six full steps in one 74ch column overflow a 720p slide: read them down
    # two columns instead (1-3 | 4-6) when no picture takes the right side.
    rows = ""
    if not row and not _mode(slide) and len(items) >= 5:
        row = " two"
        rows = f' style="grid-template-rows:repeat({math.ceil(len(items) / 2)},auto)"'
    return _frame(
        slide,
        f"{_head(slide)}"
        + f'  <div class="steps{row}"{rows}>\n'
        + "\n".join(items)
        + "\n  </div>"
        + _takeaway(slide),
    )


def _render_definition(slide: dict[str, Any], _meta: Optional[str]) -> str:
    notes = [*(slide.get("items") or []), *(slide.get("support") or [])]
    notes_html = f'\n  <ul class="lede-list">\n{_bullets(notes)}\n  </ul>' if notes else ""
    body = slide.get("definition") or slide.get("detail") or ""
    panel = " panel" if slide.get("_v") == 1 else ""
    return _frame(
        slide,
        f"{_head(slide)}"
        f'  <div class="definition{panel}">\n'
        f'    <p class="term">{_e(slide["term"])}</p>\n'
        + (f'    <p class="def-body">{_e(body)}</p>\n' if body else "")
        + f"  </div>{notes_html}{_example_line(slide)}",
    )


def _render_quote(slide: dict[str, Any], _meta: Optional[str]) -> str:
    attribution = slide.get("attribution")
    body = f'  <blockquote class="pull-quote">{_e(slide["quote"])}</blockquote>' + (
        f'\n  <p class="attribution">{_e(attribution)}</p>' if attribution else ""
    )
    return _frame(slide, body, "slide quote-slide")


def _render_stat(slide: dict[str, Any], _meta: Optional[str]) -> str:
    stats = []
    for stat in slide["stats"]:
        if not isinstance(stat, dict):
            stat = {"value": str(stat), "label": ""}
        icon = _icon(stat.get("icon"))
        stats.append(
            '    <div class="stat">\n'
            + (f'      <div class="stat-ic">{icon}</div>\n' if icon else "")
            + f'      <div class="stat-value">{_e(stat.get("value", ""))}</div>\n'
            f'      <div class="stat-label">{_e(stat.get("label", ""))}</div>\n'
            "    </div>"
        )
    return (
        f'<section class="slide"{_attrs(slide)}>\n'
        f'  <span class="slide-num"></span>\n'
        f"{_head(slide)}"
        f'  <div class="stats">\n' + "\n".join(stats) + "\n  </div>"
        f"{_cite(slide)}\n</section>"
    )


def _render_timeline(slide: dict[str, Any], _meta: Optional[str]) -> str:
    items = []
    for event in slide["events"]:
        if not isinstance(event, dict):
            event = {"title": str(event)}
        when, title, detail = event.get("when", ""), event.get("title", ""), event.get("detail", "")
        items.append(
            '    <div class="tl-item">\n'
            + (f'      <div class="tl-when">{_e(when)}</div>\n' if when else "")
            + f'      <div class="tl-title">{_e(title)}</div>\n'
            + (f'      <div class="tl-detail">{_e(detail)}</div>\n' if detail else "")
            + "    </div>"
        )
    return _frame(
        slide,
        f"{_head(slide)}"
        f'  <div class="timeline">\n' + "\n".join(items) + "\n  </div>" + _takeaway(slide),
    )


def _render_code(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """Listing on the left, what it means on the right. The narration walks the
    lines; the bullets are the anchors it lands on."""
    lang = slide.get("language")
    items = slide.get("items") or []
    return (
        f'<section class="slide"{_attrs(slide)}>\n'
        f'  <span class="slide-num"></span>\n'
        f"{_head(slide)}"
        f'  <div class="code-wrap">\n'
        "    <div>\n"
        + (f'      <span class="code-lang">{_e(lang)}</span>\n' if lang else "")
        + f'      <pre class="code">{_e(slide["code"])}</pre>\n'
        "    </div>\n"
        + (f'    <ul class="lede-list">\n{_bullets(items)}\n    </ul>\n' if items else "")
        + "  </div>"
        f"{_cite(slide)}\n</section>"
    )


def _bleed(slide: dict[str, Any], center: bool = False, duo: bool = False) -> str:
    """Full-bleed backdrop div, or "" when the slide has no image. Every deck
    image is tinted: one shared treatment is what stops a lesson looking like a
    scrapbook of other people's photographs. `duo` backdrops (Phase 16e) were
    already turned two-tone in the theme's colours when the file was written,
    so CSS adds no second tint on top."""
    if not slide.get("image"):
        return ""
    klass = "bleed " + ("center " if center else "") + ("duo" if duo else "tint")
    return (
        f'\n  <div class="{klass}"><img src="{_e(slide["image"])}" '
        f'alt="{_e(slide.get("image_alt", ""))}"></div>'
    )


def _credit(slide: dict[str, Any]) -> str:
    """CC-BY requires the credit line. Generated per image by lesson_imagery,
    never hand-typed, so a deck cannot ship an uncredited licensed photo."""
    c = slide.get("credit")
    return f'\n  <p class="cite">{_e(c)}</p>' if c else ""


def _render_image_full(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """Photo as backdrop, words on top. Section openers and emotional beats."""
    items = slide.get("items") or []
    body = (
        f'\n  <ul class="lede-list" style="max-width:52%">\n{_bullets(items)}\n  </ul>'
        if items
        else ""
    )
    return (
        f'<section class="slide has-bleed"{_attrs(slide)}>'
        f"{_bleed(slide)}\n"
        f'  <span class="slide-num"></span>\n'
        f"{_head(slide)}{body}{_credit(slide)}{_cite(slide)}\n"
        f"</section>"
    )


def _render_image_half(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """Photo owns one half, bleeding off the edge. Text is capped at 50% by CSS."""
    items = slide.get("items") or []
    body = f'\n  <ul class="lede-list">\n{_bullets(items)}\n  </ul>' if items else ""
    return (
        f'<section class="slide has-bleed img-half"{_attrs(slide)}>'
        f"{_bleed(slide)}\n"
        f'  <span class="slide-num"></span>\n'
        f"{_head(slide)}{body}{_credit(slide)}{_cite(slide)}\n"
        f"</section>"
    )


def _render_image_band(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """A cropped strip as a chapter divider — the most forgiving photo layout,
    because only a slice of the source is ever visible."""
    return (
        f'<section class="slide"{_attrs(slide)}>\n'
        f'  <span class="slide-num"></span>\n'
        f"{_head(slide)}"
        f'  <div class="img-band-strip"><img src="{_e(slide["image"])}" '
        f'alt="{_e(slide.get("image_alt", ""))}"></div>'
        f"{_credit(slide)}{_cite(slide)}\n"
        f"</section>"
    )


def _render_cards_grid(slide: dict[str, Any], _meta: Optional[str]) -> str:
    style = " outlined" if slide.get("_v") == 1 else ""
    return _frame(
        slide,
        f'{_head(slide)}  <div class="cards{style}">\n{_cards(slide.get("cards", []))}\n  </div>'
        + _takeaway(slide),
    )


# ── Phase 16f layouts (ADR-0045) ──────────────────────────────────────────────
def _as_dict(value: Any, key: str = "title") -> dict[str, Any]:
    return value if isinstance(value, dict) else {key: str(value)}


def _render_split(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """A short paragraph on one side, 2-4 key points on the other: a home for
    prose that is not a list. Variant: the points panel moves to the left."""
    points = slide.get("points") or []
    text = f'    <p class="split-text">{_e(slide["paragraph"])}</p>'
    side = (
        f'\n    <ul class="lede-list split-points">\n{_bullets(points)}\n    </ul>'
        if points
        else ""
    )
    klass = "split-grid" + ("" if points else " solo")
    if points and slide.get("_v") == 1 and not _mode(slide):
        klass += " flip"
    return _frame(
        slide, f'{_head(slide)}  <div class="{klass}">\n{text}{side}\n  </div>{_takeaway(slide)}'
    )


def _render_callout(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """One key idea in a tinted panel with an icon, then 2-3 supporting points
    or a worked example line. Variant: panel and points side by side."""
    points = slide.get("points") or []
    panel = (
        '    <div class="callout-panel">\n'
        f'      {_icon(slide.get("icon"), "ic callout-ic")}'
        f'<p class="callout-text">{_e(slide["callout"])}</p>\n'
        "    </div>"
    )
    under = (f'\n    <ul class="lede-list">\n{_bullets(points)}\n    </ul>' if points else "") + (
        _example_line(slide)
    )
    side = " side" if points and slide.get("_v") == 1 and not _mode(slide) else ""
    return _frame(
        slide, f'{_head(slide)}  <div class="callout-wrap{side}">\n{panel}{under}\n  </div>'
    )


def _arc_point(angle_deg: float, r: float = 40.0) -> tuple[float, float]:
    a = math.radians(angle_deg)
    return 50 + r * math.cos(a), 50 + r * math.sin(a)


def _render_cycle(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """3-6 stages of a loop: numbered nodes on a ring of arrows, with the
    stages listed beside it. The ring is drawn here from fixed geometry; only
    the stage text comes from the spec."""
    stages = [_as_dict(s) for s in slide["stages"]]
    n = len(stages)
    gap = 16.0 if n <= 4 else 12.0  # degrees left clear around each node
    arcs, nodes = [], []
    for k in range(n):
        a0 = -90 + 360 * k / n
        a1 = -90 + 360 * (k + 1) / n
        (x0, y0), (x1, y1) = _arc_point(a0 + gap), _arc_point(a1 - gap)
        arcs.append(f'<path d="M{x0:.2f} {y0:.2f} A40 40 0 0 1 {x1:.2f} {y1:.2f}"/>')
        # Arrowhead at the arc's end, pointing along the clockwise tangent.
        t = math.radians(a1 - gap)
        tx, ty = -math.sin(t), math.cos(t)
        nx, ny = math.cos(t), math.sin(t)
        tip = (x1 + tx * 2.6, y1 + ty * 2.6)
        b1 = (x1 + nx * 1.9, y1 + ny * 1.9)
        b2 = (x1 - nx * 1.9, y1 - ny * 1.9)
        arcs.append(
            '<polygon points="' + " ".join(f"{px:.2f},{py:.2f}" for px, py in (tip, b1, b2)) + '"/>'
        )
        nx0, ny0 = _arc_point(a0)
        nodes.append(
            f'      <div class="cycle-node" style="left:{nx0:.1f}%;top:{ny0:.1f}%">{k + 1}</div>'
        )
    center = _icon(slide.get("icon"))
    items = []
    for k, st in enumerate(stages, start=1):
        detail = st.get("detail", "")
        items.append(
            '      <li class="cycle-item">\n'
            f'        <span class="cyc-n">{k}</span>\n'
            "        <div>\n"
            f'          <div class="cyc-title">{_icon(st.get("icon"))}{_e(st.get("title", ""))}</div>\n'
            + (f'          <div class="cyc-detail">{_e(detail)}</div>\n' if detail else "")
            + "        </div>\n      </li>"
        )
    diagram = (
        '    <div class="cycle-diagram">\n'
        '      <svg class="cycle-ring" viewBox="0 0 100 100" aria-hidden="true" focusable="false">'
        + "".join(arcs)
        + "</svg>\n"
        + (f'      <div class="cycle-center">{center}</div>\n' if center else "")
        + "\n".join(nodes)
        + "\n    </div>"
    )
    return _frame(
        slide,
        f'{_head(slide)}  <div class="cycle-wrap">\n{diagram}\n'
        f'    <ol class="cycle-list">\n' + "\n".join(items) + "\n    </ol>\n  </div>",
    )


def _render_layers(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """3-5 levels, listed foundation first in the spec and drawn with the
    foundation at the bottom. Variant: a pyramid, narrowing to the top."""
    levels = [_as_dict(lv) for lv in slide["levels"]]
    n = len(levels)
    pyramid = slide.get("_v") == 1
    rows = []
    for k in range(n - 1, -1, -1):  # top of the stack first, as it is read
        lv = levels[k]
        width = 100 - round(k * 45 / max(1, n - 1))  # foundation 100%, top 55%
        style = f' style="--w:{width}%"' if pyramid else ""
        icon = _icon(lv.get("icon"))
        detail = lv.get("detail", "")
        tag = "Foundation" if k == 0 else ("Top" if k == n - 1 else f"Level {k + 1}")
        rows.append(
            f'    <div class="layer"{style}>\n'
            + (f'      <span class="layer-ic">{icon}</span>\n' if icon else "")
            + "      <div>\n"
            f'        <div class="layer-title">{_e(lv.get("title", ""))}</div>\n'
            + (f'        <div class="layer-detail">{_e(detail)}</div>\n' if detail else "")
            + "      </div>\n"
            f'      <span class="layer-tag">{tag}</span>\n'
            "    </div>"
        )
    klass = "layers pyramid" if pyramid else "layers"
    return _frame(
        slide, f'{_head(slide)}  <div class="{klass}">\n' + "\n".join(rows) + "\n  </div>"
    )


def _render_matrix(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """A 2x2 grid on two named axes. Quadrants come top-left, top-right,
    bottom-left, bottom-right; the vertical axis rises, the horizontal one
    runs left to right."""
    axes = slide.get("axes") if isinstance(slide.get("axes"), dict) else {}
    quads = []
    for q in slide["quadrants"][:4]:
        q = _as_dict(q, "label")
        detail = q.get("detail", "")
        quads.append(
            '      <div class="quad">\n'
            f'        <div class="quad-label">{_e(q.get("label", ""))}</div>\n'
            + (f'        <div class="quad-detail">{_e(detail)}</div>\n' if detail else "")
            + "      </div>"
        )
    y, x = axes.get("y"), axes.get("x")
    return _frame(
        slide,
        f"{_head(slide)}"
        '  <div class="matrix-wrap">\n'
        + (f'    <div class="axis axis-y">{_e(y)} &#8594;</div>\n' if y else "    <div></div>\n")
        + '    <div class="matrix">\n'
        + "\n".join(quads)
        + "\n    </div>\n"
        + (f'    <div class="axis axis-x">{_e(x)} &#8594;</div>\n' if x else "")
        + "  </div>",
    )


def _render_example(slide: dict[str, Any], _meta: Optional[str]) -> str:
    """A worked example: problem, 2-4 working lines, result. Variant: the
    three parts side by side on a slide without a picture."""
    working = [w for w in (slide.get("working") or []) if w]
    result = slide.get("result")
    lines = "\n".join(f"        <li>{_e(w)}</li>" for w in working)
    parts = [
        '    <div class="ex-part ex-problem"><span class="ex-tag">Problem</span>'
        f'<p>{_e(slide["problem"])}</p></div>'
    ]
    if working:
        parts.append(
            '    <div class="ex-part ex-working"><span class="ex-tag">Working</span>\n'
            f'      <ol class="ex-lines">\n{lines}\n      </ol>\n    </div>'
        )
    if result:
        parts.append(
            '    <div class="ex-part ex-result"><span class="ex-tag">Result</span>'
            f"<p>{_e(result)}</p></div>"
        )
    row = " row" if slide.get("_v") == 1 and not _mode(slide) else ""
    return _frame(
        slide, f'{_head(slide)}  <div class="example{row}">\n' + "\n".join(parts) + "\n  </div>"
    )


def _render_cards_image(slide: dict[str, Any], _meta: Optional[str]) -> str:
    if not slide.get("image"):
        raise DeckSpecError("cards-image slide requires an 'image' path")
    body = (
        f'  <div class="cards">\n{_cards(slide["cards"])}\n  </div>\n'
        if slide.get("cards")
        else f'  <ul class="lede-list">\n{_bullets(slide.get("items", []))}\n  </ul>\n'
    )
    return (
        f'<section class="slide"{_attrs(slide)}>\n'
        f'  <span class="slide-num"></span>\n'
        f'  <h2>{_e(slide.get("heading", ""))}</h2>'
        f"{_subtitle(slide)}\n"
        f"{body}"
        f'  <div class="shot-wrap"><img src="{_e(slide["image"])}" alt="{_e(slide.get("image_alt", ""))}"></div>'
        f"{_cite(slide)}\n"
        f"</section>"
    )


def _render_closing(slide: dict[str, Any], _meta: Optional[str]) -> str:
    body = slide.get("closing_body")
    body_html = (
        f'\n  <p class="lede" style="max-width:70ch;text-align:center;margin:0 auto 1.5rem">{_e(body)}</p>'
        if body
        else ""
    )
    line = slide.get("closing_line")
    line_html = f'\n  <p class="subtitle" style="font-size:1.4rem">{_e(line)}</p>' if line else ""
    bleed = _bleed(slide, center=True)
    klass = "slide title-slide has-bleed" if bleed else "slide title-slide"
    return (
        f'<section class="{klass}"{_attrs(slide)}>'
        f"{bleed}\n"
        f'  <span class="slide-num"></span>\n'
        f'  <h1 class="glow">{_e(slide.get("heading", ""))}</h1>'
        f"{line_html}{body_html}{_credit(slide)}{_cite(slide)}\n"
        f"</section>"
    )


_RENDERERS = {
    "title": _render_title,
    "content-list": _render_content_list,
    "cards-grid": _render_cards_grid,
    "cards-image": _render_cards_image,
    "statement": _render_statement,
    "compare": _render_compare,
    "steps": _render_steps,
    "definition": _render_definition,
    "quote": _render_quote,
    "stat": _render_stat,
    "timeline": _render_timeline,
    "code": _render_code,
    "image-full": _render_image_full,
    "image-half": _render_image_half,
    "image-band": _render_image_band,
    "split": _render_split,
    "callout": _render_callout,
    "cycle": _render_cycle,
    "layers": _render_layers,
    "matrix": _render_matrix,
    "example": _render_example,
    "closing": _render_closing,
}
assert set(_RENDERERS) == set(SLIDE_TYPES), "every declared slide type needs a renderer"


# ── Public API ───────────────────────────────────────────────────────────────
def _intro_slide(spec: dict[str, Any]) -> dict[str, Any]:
    """Slide 00 — title + metadata + plain-language navigation instructions.

    Always prepended by the renderer, never authored by the model, so every
    deck opens the same way (skill hard requirements 2 and 3)."""
    return {
        "type": "title",
        "heading": spec.get("title", ""),
        "subtitle": spec.get("subtitle") or None,
        "lede": (
            "Use the navigation buttons below, Arrow keys, Page Up, Page Down, "
            "spacebar, or just click to move through the lesson. Narration plays "
            "automatically for each slide."
        ),
        "audio": spec.get("intro_audio"),
        "_meta": True,
    }


def _theme_block(spec: dict[str, Any]) -> str:
    theme = {**PATH_THEME, **(spec.get("theme") or {})}
    return "\n".join(f"    --{_css_ident(k)}: {_css_value(v)};" for k, v in theme.items())


def _anim_block(spec: dict[str, Any]) -> str:
    speed = spec.get("animation_speed", "default")
    if speed not in _ANIM_SCALE:
        raise DeckSpecError(f"animation_speed must be one of {sorted(_ANIM_SCALE)}, got {speed!r}")
    k = _ANIM_SCALE[speed]
    return (
        f"    --anim-duration-card: {round(_ANIM_BASE['card'] * k, 3)}s;\n"
        f"    --anim-duration-fade: {round(_ANIM_BASE['fade'] * k, 3)}s;\n"
        f"    --anim-duration-image: {round(_ANIM_BASE['image'] * k, 3)}s;\n"
        f"    --anim-stagger: {round(_ANIM_BASE['stagger'] * k, 3)}s;\n"
        "    --anim-ease: ease-out;"
    )


def render_deck(spec: dict[str, Any]) -> str:
    """Render a slide spec into a complete standalone HTML document.

    Raises DeckSpecError on anything structurally unrenderable. Content-quality
    problems (too many bullets, over-long lines) are *not* errors here — see
    `lint_spec`, which Phase 1 uses to drive a repair retry.
    """
    if not isinstance(spec, dict):
        raise DeckSpecError("spec must be a dict")
    slides = spec.get("slides")
    if not isinstance(slides, list) or not slides:
        raise DeckSpecError("spec.slides must be a non-empty list")

    meta_html = (
        '\n  <div class="metadata">\n'
        f'    <div class="title">{_e(spec.get("title", ""))}</div>\n'
        f'    <div class="author">Author: {_e(spec.get("author", "PATH"))}</div>\n'
        f'    <div class="date">{_e(spec.get("date", ""))}</div>\n'
        "  </div>"
    )

    rendered = []
    seen: dict[str, int] = {}
    for i, slide in enumerate([_intro_slide(spec), *slides]):
        if not isinstance(slide, dict):
            raise DeckSpecError(f"slide {i} is not an object")
        kind = slide.get("type")
        if kind not in _RENDERERS:
            raise DeckSpecError(
                f"slide {i}: unknown type {kind!r} (expected one of {list(SLIDE_TYPES)})"
            )
        needed = REQUIRED_FIELDS.get(kind)
        if needed and not slide.get(needed):
            raise DeckSpecError(f"slide {i}: {kind} slide requires {needed!r}")
        if kind == "compare" and len(slide["columns"]) < 2:
            raise DeckSpecError(f"slide {i}: compare needs at least two columns")
        if kind in MIN_UNITS:
            key, least = MIN_UNITS[kind]
            if not isinstance(slide[key], list) or len(slide[key]) < least:
                raise DeckSpecError(f"slide {i}: {kind} needs at least {least} {key}")
        if kind in TEACHING_TYPES:
            # Design variant: every second slide of a layout wears its other look,
            # so a repeat never reads as the same slide twice. Deterministic from
            # position, never chosen by the model. Copied, not mutated: the spec
            # is written to spec.json and re-rendered on export, and a
            # presentation choice made here must not leak into stored content.
            seen[kind] = seen.get(kind, 0) + 1
            if seen[kind] % 2 == 0:
                slide = {**slide, "_v": 1}
        rendered.append(_RENDERERS[kind](slide, meta_html if slide.get("_meta") else None))

    css = _CSS.replace("__THEME__", _theme_block(spec)).replace("__ANIM__", _anim_block(spec))
    title = _e(spec.get("title", "Lesson"))

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="UTF-8" />\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        # The deck's own URL is a capability. Page-level policy covers every
        # outbound link, including any added later that forgets rel=noreferrer.
        '<meta name="referrer" content="no-referrer">\n'
        f"<title>{title} — PATH</title>\n"
        f"<style>{css}</style>\n"
        "</head>\n"
        "<body>\n\n" + "\n\n".join(rendered) + "\n\n"
        '<div class="nav-controls">\n'
        '  <label id="autoAdvanceLabel" style="display: flex; align-items: center; gap: 0.5rem; '
        'color: var(--text-dim); font-size: 0.9rem; cursor: pointer; user-select: none;">\n'
        '    <input type="checkbox" id="autoAdvanceToggle" checked>\n'
        "    Auto Advance Slides\n"
        "  </label>\n"
        '  <button class="nav-btn" id="prevBtn" aria-label="Previous slide">&#8592;</button>\n'
        '  <button class="nav-btn" id="nextBtn" aria-label="Next slide">&#8594;</button>\n'
        "</div>\n\n"
        f"<script>{_JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )


# What each layout's renderer actually draws. A slide carrying a field its
# layout does not draw loses that text on screen while the narration still
# reads it: the Phase 16e bug, where switching a statement slide to
# `image-full` hid the statement. `apply_images` refuses such a change and
# `lint_spec` reports any that reach a spec.
RENDERED_FIELDS: dict[str, frozenset[str]] = {
    "content-list": frozenset({"items", "takeaway"}),
    "cards-grid": frozenset({"cards", "takeaway"}),
    "cards-image": frozenset({"cards", "items"}),
    "statement": frozenset({"statement", "note", "support", "example"}),
    "compare": frozenset({"columns", "takeaway"}),
    "steps": frozenset({"steps", "takeaway"}),
    "definition": frozenset({"term", "definition", "detail", "items", "support", "example"}),
    "quote": frozenset({"quote", "attribution"}),
    "stat": frozenset({"stats"}),
    "timeline": frozenset({"events", "takeaway"}),
    "code": frozenset({"code", "items"}),
    "image-full": frozenset({"items"}),
    "image-half": frozenset({"items"}),
    "image-band": frozenset(),
    "split": frozenset({"paragraph", "points", "takeaway"}),
    "callout": frozenset({"callout", "points", "example"}),
    "cycle": frozenset({"stages"}),
    "layers": frozenset({"levels"}),
    "matrix": frozenset({"quadrants", "axes"}),
    "example": frozenset({"problem", "working", "result"}),
}
PAYLOAD_FIELDS = frozenset().union(*RENDERED_FIELDS.values())


def dropped_fields(slide: dict[str, Any]) -> list[str]:
    """Text fields this slide carries that its layout would not show."""
    drawn = RENDERED_FIELDS.get(slide.get("type", ""))
    if drawn is None:
        return []
    lost = sorted(k for k in PAYLOAD_FIELDS - drawn if slide.get(k))
    if slide.get("image_mode") and slide.get("image") and not _mode(slide):
        lost.append("image_mode")  # a mode this layout cannot draw
    return lost


def lint_spec(spec: dict[str, Any]) -> list[str]:
    """Content-quality warnings, one string per problem. Empty list = clean.

    Deliberately separate from render_deck: a wordy deck should still build.
    Phase 1 feeds these back to the model as a single repair retry.
    """
    warnings: list[str] = []
    for i, slide in enumerate(spec.get("slides", []), start=1):
        if not isinstance(slide, dict):
            warnings.append(f"slide {i}: not an object")
            continue
        where = f"slide {i} ({slide.get('heading', slide.get('type', '?'))})"

        items = slide.get("items") or []
        if len(items) > MAX_BULLETS:
            warnings.append(f"{where}: {len(items)} bullets, max {MAX_BULLETS}")
        for item in items:
            text = (
                item.get("detail", item.get("label", "")) if isinstance(item, dict) else str(item)
            )
            if len(text.split()) > MAX_BULLET_WORDS:
                warnings.append(f"{where}: bullet over {MAX_BULLET_WORDS} words: {text[:60]!r}")

        cards = slide.get("cards") or []
        if len(cards) > MAX_CARDS:
            warnings.append(f"{where}: {len(cards)} cards, max {MAX_CARDS}")
        for card in cards:
            if len(card.get("points", [])) > MAX_BULLETS:
                warnings.append(
                    f"{where}: card {card.get('title','?')!r} has more than {MAX_BULLETS} points"
                )

        # Per-layout caps. Each is the point past which the layout stops being
        # readable at presentation distance.
        for key, cap in (
            ("columns", MAX_COLUMNS),
            ("steps", MAX_STEPS),
            ("stats", MAX_STATS),
            ("events", MAX_EVENTS),
        ):
            n = len(slide.get(key) or [])
            if n > cap:
                warnings.append(f"{where}: {n} {key}, max {cap}")
        for col in slide.get("columns") or []:
            if len(col.get("points", [])) > MAX_BULLETS:
                warnings.append(
                    f"{where}: column {col.get('title','?')!r} has more than {MAX_BULLETS} points"
                )
        for key, cap in (("statement", MAX_STATEMENT_WORDS), ("quote", MAX_QUOTE_WORDS)):
            text = str(slide.get(key) or "")
            if len(text.split()) > cap:
                warnings.append(f"{where}: {key} over {cap} words")
        code_lines = len(str(slide.get("code") or "").splitlines())
        if code_lines > MAX_CODE_LINES:
            warnings.append(f"{where}: code block is {code_lines} lines, max {MAX_CODE_LINES}")
        warnings += _lint_16f(slide, where)

        if slide.get("type") != "title" and not (slide.get("narration") or "").strip():
            warnings.append(f"{where}: no narration")
        lost = dropped_fields(slide)
        if lost:
            warnings.append(
                f"{where}: layout {slide.get('type')!r} does not show {', '.join(lost)}"
            )

    warnings += _monotony(spec.get("slides", []))
    return warnings


def _wc(value: Any) -> int:
    """Visible words in a field: a string, or a {title|label, detail} entry."""
    if isinstance(value, dict):
        return sum(len(str(value.get(k) or "").split()) for k in ("title", "label", "detail"))
    return len(str(value or "").split())


def _lint_16f(slide: dict[str, Any], where: str) -> list[str]:
    """Caps for the Phase 16f layouts and supporting fields (fitted at 1280x720)."""
    out: list[str] = []
    for key, cap in (
        ("support", MAX_SUPPORT),
        ("points", MAX_POINTS),
        ("stages", MAX_STAGES),
        ("levels", MAX_LEVELS),
        ("working", MAX_WORKING),
    ):
        n = len(slide.get(key) or [])
        if n > cap:
            out.append(f"{where}: {n} {key}, max {cap}")
    if slide.get("type") == "matrix" and len(slide.get("quadrants") or []) != 4:
        out.append(f"{where}: a matrix has exactly 4 quadrants")
    for key, cap in (
        ("support", MAX_SUPPORT_WORDS),
        ("points", MAX_POINT_WORDS),
        ("stages", MAX_STAGE_WORDS),
        ("levels", MAX_LEVEL_WORDS),
        ("quadrants", MAX_QUADRANT_WORDS),
        ("working", MAX_WORKING_WORDS),
    ):
        for entry in slide.get(key) or []:
            if _wc(entry) > cap:
                out.append(f"{where}: a {key} entry is over {cap} words")
    for key, cap in (
        ("example", MAX_EXAMPLE_WORDS),
        ("takeaway", MAX_TAKEAWAY_WORDS),
        ("paragraph", MAX_PARAGRAPH_WORDS),
        ("callout", MAX_CALLOUT_WORDS),
        ("problem", MAX_PROBLEM_WORDS),
        ("result", MAX_RESULT_WORDS),
    ):
        if _wc(slide.get(key)) > cap:
            out.append(f"{where}: {key} over {cap} words")
    return out


# One layout carrying most of a deck is what "the slides are repetitive" means
# in measurable terms. Warn rather than fail: a genuinely list-shaped lesson is
# allowed to look like one, and the repair prompt is the place that acts on it.
MONOTONY_SHARE = 0.6
MONOTONY_MIN_SLIDES = 4


def _monotony(slides: list[Any]) -> list[str]:
    kinds = [
        s.get("type") for s in slides if isinstance(s, dict) and s.get("type") in TEACHING_TYPES
    ]
    if len(kinds) < MONOTONY_MIN_SLIDES:
        return []
    top = max(set(kinds), key=kinds.count)
    share = kinds.count(top) / len(kinds)
    if share <= MONOTONY_SHARE:
        return []
    return [
        f"layout monotony: {kinds.count(top)} of {len(kinds)} teaching slides are "
        f"{top!r} ({share:.0%}) — vary the layout to match each idea's shape"
    ]
