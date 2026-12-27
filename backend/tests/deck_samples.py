"""Slide samples for the Phase 16f layouts, written AT their caps.

Shared by the render tests, the image tests and the browser fit test: if these
fit a 1280x720 slide in a dark and a light theme, every slide within the caps in
`deck_template` does. Change a cap only together with the matching sample here.
"""

from __future__ import annotations

from typing import Any

N = "Spoken narration that teaches the idea rather than reading the slide aloud. " * 10


def _words(n: int, stem: str = "word") -> str:
    """Exactly n words of plausible width (short and long words mixed)."""
    pool = (
        "memory traces weaken quickly unless retrieval practice strengthens them across "
        "spaced sessions while interleaving related problems builds durable flexible "
        "understanding for learners"
    ).split()
    return " ".join(pool[i % len(pool)] for i in range(n))


SPLIT: dict[str, Any] = {
    "type": "split",
    "heading": "Why spacing beats cramming",
    "subtitle": "The same hours, spread out",
    "paragraph": _words(70),
    "points": [
        {"label": "Retrieval", "detail": _words(15)},
        {"label": "Spacing", "detail": _words(15)},
        {"label": "Interleaving", "detail": _words(14)},
        {"label": "Sleep", "detail": _words(15)},
    ],
    "takeaway": _words(20),
    "narration": N,
}

CALLOUT: dict[str, Any] = {
    "type": "callout",
    "heading": "The one rule to keep",
    "subtitle": "If you remember nothing else",
    "callout": _words(30),
    "icon": "lightbulb",
    "points": [_words(18), _words(18), _words(18)],
    "narration": N,
}

CYCLE: dict[str, Any] = {
    "type": "cycle",
    "heading": "The study loop",
    "subtitle": "Each pass feeds the next",
    "icon": "refresh-cw",
    "stages": [
        {"title": "Learn", "detail": _words(14), "icon": "book-open"},
        {"title": "Test yourself", "detail": _words(13), "icon": "circle-help"},
        {"title": "Check answers", "detail": _words(13), "icon": "circle-check"},
        {"title": "Find gaps", "detail": _words(14), "icon": "search"},
        {"title": "Rest", "detail": _words(15), "icon": "moon"},
        {"title": "Return later", "detail": _words(14), "icon": "calendar"},
    ],
    "narration": N,
}

LAYERS: dict[str, Any] = {
    "type": "layers",
    "heading": "From attention to mastery",
    "subtitle": "Each level rests on the one below",
    "levels": [
        {"title": "Attention", "detail": _words(20), "icon": "eye"},
        {"title": "Encoding", "detail": _words(20), "icon": "brain-circuit"},
        {"title": "Storage", "detail": _words(20), "icon": "database"},
        {"title": "Retrieval", "detail": _words(20), "icon": "search"},
        {"title": "Transfer", "detail": _words(20), "icon": "rocket"},
    ],
    "narration": N,
}

MATRIX: dict[str, Any] = {
    "type": "matrix",
    "heading": "Where study time goes",
    "subtitle": "Effort against lasting benefit",
    "axes": {"x": "Effort", "y": "Lasting benefit"},
    "quadrants": [
        {"label": "Desirable difficulty", "detail": _words(20)},
        {"label": "Quick wins", "detail": _words(20)},
        {"label": "Busywork", "detail": _words(20)},
        {"label": "Rereading", "detail": _words(20)},
    ],
    "narration": N,
}

EXAMPLE: dict[str, Any] = {
    "type": "example",
    "heading": "Working a spacing schedule",
    "subtitle": "One topic over two weeks",
    "problem": _words(30),
    "working": [_words(18), _words(18), _words(18), _words(18)],
    "result": _words(20),
    "narration": N,
}

NEW_LAYOUTS = [SPLIT, CALLOUT, CYCLE, LAYERS, MATRIX, EXAMPLE]

# Existing layouts with the Phase 16f supporting fields, at their caps.
STATEMENT_SUPPORT: dict[str, Any] = {
    "type": "statement",
    "heading": "The core claim",
    "statement": _words(30),
    "note": _words(18),
    "support": [_words(18), _words(18), _words(18)],
    "narration": N,
}
DEFINITION_SUPPORT: dict[str, Any] = {
    "type": "definition",
    "heading": "Key term",
    "term": "Desirable difficulty",
    "definition": _words(28),
    "support": [_words(18), _words(18)],
    "example": _words(30),
    "narration": N,
}
LIST_TAKEAWAY: dict[str, Any] = {
    "type": "content-list",
    "heading": "Habits with evidence",
    "subtitle": "What the studies agree on",
    "items": [{"label": f"Habit {i}", "detail": _words(16)} for i in range(1, 6)],
    "takeaway": _words(20),
    "narration": N,
}
STEPS_ICONS: dict[str, Any] = {
    "type": "steps",
    "heading": "A study week",
    "steps": [
        {"title": "Day 1", "detail": _words(24), "icon": "book-open"},
        {"title": "Day 3", "detail": _words(24), "icon": "pencil"},
        {"title": "Day 7", "detail": _words(24), "icon": "repeat"},
        {"title": "Day 14", "detail": _words(24), "icon": "users"},
    ],
    "takeaway": _words(18),
    "narration": N,
}
CARDS_ICONS: dict[str, Any] = {
    "type": "cards-grid",
    "heading": "Three kinds of practice",
    "cards": [
        {"title": "Recall", "icon": "brain-circuit", "points": [_words(14), _words(14)]},
        {"title": "Spacing", "icon": "calendar-days", "points": [_words(14), _words(14)]},
        {"title": "Mixing", "icon": "shapes", "points": [_words(14), _words(14)]},
    ],
    "narration": N,
}
FULLER = [STATEMENT_SUPPORT, DEFINITION_SUPPORT, LIST_TAKEAWAY, STEPS_ICONS, CARDS_ICONS]


def deck(slides: list[dict[str, Any]], theme: dict[str, str] | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {"title": "Layouts", "animation_speed": "default", "slides": slides}
    if theme:
        spec["theme"] = theme
    return spec
