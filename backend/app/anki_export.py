"""Anki ``.apkg`` export of a curriculum's test questions (Phase 14).

One note per distinct question across the learner's tests for the curriculum (retakes,
scrambles and regenerated tests repeat questions, so they are de-duplicated by text).
Every note carries the objective and the curriculum's sources in its own fields, so a
card read months later still says where the material came from. Multiple choice shows
the lettered choices on the front and the correct letter, its text and the explanation on
the back; short answer and essay show the model answer (and the essay rubric).

Scheduling is left to Anki: PATH's FSRS state is not translated into Anki's, because a
guessed mapping would be worse than starting fresh. The JSON export carries it.
"""

from __future__ import annotations

import html
import re
import string
import tempfile
import zlib
from pathlib import Path
from typing import Any

import genanki

from .models import Assessment, Curriculum, Source

# Fixed ids (any 31-bit number; Anki keys note types by them, so they must not change).
_MODEL_ID = 1_747_320_411
_FIELDS = [
    {"name": "Question"},
    {"name": "Answer"},
    {"name": "Explanation"},
    {"name": "Objective"},
    {"name": "Sources"},
]
_CSS = """
.card { font-family: system-ui, sans-serif; font-size: 18px; text-align: left; color: #1a1a1a; background: #fff; }
ol.choices { list-style-type: upper-alpha; padding-left: 1.5em; }
.explanation { margin-top: .8em; color: #444; }
.meta { margin-top: 1.2em; font-size: 13px; color: #666; }
@media (prefers-color-scheme: dark) { .card { color: #e8e8e8; background: #1e1e1e; } }
.nightMode .card { color: #e8e8e8; background: #1e1e1e; }
.nightMode .explanation, .nightMode .meta { color: #aaa; }
"""
_MODEL = genanki.Model(
    _MODEL_ID,
    "PATH question",
    fields=_FIELDS,
    templates=[
        {
            "name": "Question to answer",
            "qfmt": "{{Question}}",
            "afmt": (
                "{{FrontSide}}<hr id=answer>{{Answer}}"
                '{{#Explanation}}<div class="explanation">{{Explanation}}</div>{{/Explanation}}'
                '<div class="meta">{{#Objective}}Objective: {{Objective}}<br>{{/Objective}}'
                "{{#Sources}}Sources: {{Sources}}{{/Sources}}</div>"
            ),
        }
    ],
    css=_CSS,
)

MAX_SOURCES_SHOWN = 8


def _esc(text: Any) -> str:
    return html.escape(str(text or "")).replace("\n", "<br>")


def _tag(text: str) -> str:
    """Anki tags cannot hold spaces."""
    return re.sub(r"\W+", "_", text.strip(), flags=re.UNICODE).strip("_")[:40]


def _sources_html(sources: list[Source]) -> str:
    shown = []
    for s in sources[:MAX_SOURCES_SHOWN]:
        label = _esc(s.title)
        if s.url and re.match(r"https?://", s.url):
            label += f" ({_esc(s.url)})"
        shown.append(label)
    more = len(sources) - MAX_SOURCES_SHOWN
    if more > 0:
        shown.append(f"and {more} more")
    return "; ".join(shown)


def _mcq(item: dict[str, Any]) -> tuple[str, str] | None:
    choices = item.get("choices")
    idx = item.get("answer_index")
    if not isinstance(choices, list) or len(choices) < 2 or not isinstance(idx, int):
        return None
    if not 0 <= idx < len(choices):
        return None
    front = f"{_esc(item.get('question'))}<ol class=\"choices\">" + "".join(
        f"<li>{_esc(c)}</li>" for c in choices
    )
    letter = string.ascii_uppercase[idx] if idx < 26 else str(idx + 1)
    return front + "</ol>", f"<b>{letter}.</b> {_esc(choices[idx])}"


def _open_answer(item: dict[str, Any]) -> tuple[str, str] | None:
    model_answer = item.get("model_answer")
    if not model_answer:
        return None
    answer = _esc(model_answer)
    rubric = item.get("rubric")
    if isinstance(rubric, list) and rubric:
        rows = "".join(
            f"<li><b>{_esc(r.get('criterion'))}</b>"
            + (f": {_esc(r.get('description'))}" if r.get("description") else "")
            + "</li>"
            for r in rubric
            if isinstance(r, dict) and r.get("criterion")
        )
        if rows:
            answer += f'<div class="explanation">Rubric:<ul>{rows}</ul></div>'
    return _esc(item.get("question")), answer


def build_notes(
    curriculum: Curriculum, assessments: list[Assessment], sources: list[Source]
) -> list[genanki.Note]:
    """Notes for every distinct, well-formed question; malformed items are skipped."""
    source_field = _sources_html(sources)
    base_tags = ["PATH", _tag(curriculum.title)]
    seen: set[str] = set()
    notes: list[genanki.Note] = []
    for a in sorted(assessments, key=lambda x: (x.created_at, x.id or 0)):
        for item in a.items or []:
            if not isinstance(item, dict) or not str(item.get("question") or "").strip():
                continue
            key = " ".join(str(item["question"]).lower().split())
            if key in seen:
                continue
            card = _mcq(item) if "choices" in item else _open_answer(item)
            if card is None:
                continue
            seen.add(key)
            objective = str(item.get("objective") or "").strip()
            tags = [t for t in [*base_tags, _tag(objective) if objective else ""] if t]
            notes.append(
                genanki.Note(
                    model=_MODEL,
                    fields=[
                        card[0],
                        card[1],
                        _esc(item.get("explanation")),
                        _esc(objective),
                        source_field,
                    ],
                    tags=tags,
                    # Stable per question, so importing a newer export updates cards
                    # instead of duplicating them.
                    guid=genanki.guid_for("path", curriculum.title, key),
                )
            )
    return notes


def build_apkg(
    curriculum: Curriculum, assessments: list[Assessment], sources: list[Source]
) -> tuple[bytes, int]:
    """The ``.apkg`` bytes and the number of notes in it (0 means nothing to export)."""
    notes = build_notes(curriculum, assessments, sources)
    if not notes:
        return b"", 0
    deck = genanki.Deck(zlib.crc32(f"path:{curriculum.title}".encode()) | 1 << 30, curriculum.title)
    for n in notes:
        deck.add_note(n)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "deck.apkg"
        genanki.Package(deck).write_to_file(str(out))
        return out.read_bytes(), len(notes)
