"""Deterministic repair for misaligned ASCII box diagrams in generated lesson text.

LLMs frequently draw a diagram's border with one cell width (e.g. "+--+--+")
and its content rows with a different cell width (e.g. "| | | |"), so pipe
columns drift out of alignment with the border's corners as the row grows.
_DIAGRAM_RULES (prompts.py) restricts diagrams to a fixed ASCII charset inside
fenced code blocks, so column alignment is mechanically checkable and fixable
without another LLM call — this only rewrites rows it can reconstruct with
full confidence; anything ambiguous is left untouched.
"""

import re

_FENCE_RE = re.compile(r"(```[^\n]*\n)(.*?)(```)", re.DOTALL)
_BORDER_RE = re.compile(r"^[ \t]*\+([+\-=]*)\+[ \t]*$")

# Same set _DIAGRAM_RULES (prompts.py) tells the model never to use — box-drawing
# lines/corners and arrow glyphs render at inconsistent widths in most fallback
# monospace fonts (they're commonly supplied by a different substitute font than
# the Latin glyphs), which shears a diagram even when the CSS names a monospace
# stack. Mirrors exports.py's _ASCII_ART table, kept independently since this
# needs to run at generation time, not just at PDF-export time.
_UNICODE_DIAGRAM_CHARS = {
    "─": "-",
    "━": "-",
    "═": "=",
    "│": "|",
    "┃": "|",
    "║": "|",
    "┌": "+",
    "┐": "+",
    "└": "+",
    "┘": "+",
    "╔": "+",
    "╗": "+",
    "╚": "+",
    "╝": "+",
    "├": "+",
    "┤": "+",
    "┬": "+",
    "┴": "+",
    "┼": "+",
    "→": ">",
    "←": "<",
    "↑": "^",
    "↓": "v",
    "↔": "=",
    "⇄": "=",
    "•": "-",
    "·": "-",
    "▸": ">",
    "►": ">",
    "✓": "y",
    "✗": "x",
}
_UNICODE_TO_ASCII = str.maketrans(_UNICODE_DIAGRAM_CHARS)
_FORBIDDEN_UNICODE = set(_UNICODE_DIAGRAM_CHARS)


def _border_widths(line: str) -> list[int] | None:
    """Cell interior widths from a '+--+--+' style border line, or None."""
    m = _BORDER_RE.match(line)
    if not m:
        return None
    segments = ("+" + m.group(1) + "+").split("+")[1:-1]
    return segments if len(segments) >= 2 else None


def _repair_row(line: str, widths: list[str]) -> str | None:
    if line.count("|") != len(widths) + 1:
        return None
    parts = line.split("|")
    lead, cells, trail = parts[0], parts[1:-1], parts[-1]
    if lead.strip():
        return None  # unexpected leading text — leave it alone
    fixed_cells = []
    for cell, width in zip(cells, widths):
        stripped = cell.strip()
        if len(stripped) > len(width):
            return None  # content wider than the border cell — don't truncate, bail
        fixed_cells.append(stripped.center(len(width)))
    return lead + "|" + "|".join(fixed_cells) + "|" + trail


def _repair_block(block: str) -> str:
    widths: list[str] | None = None
    out = []
    for line in block.split("\n"):
        w = _border_widths(line)
        if w is not None:
            widths = w
            out.append(line)
        elif widths is not None and "|" in line:
            out.append(_repair_row(line, widths) or line)
        else:
            out.append(line)
    return "\n".join(out)


def normalize_diagram_unicode(markdown: str) -> str:
    """Transliterate Unicode box-drawing/arrow glyphs to ASCII inside fenced
    code blocks, so a diagram's alignment doesn't depend on the viewer's font
    having those glyphs at the same advance width as Latin characters.

    Real code essentially never uses these specific glyphs deliberately, so
    this is safe to run unconditionally on every fenced block. Run before
    repair_ascii_diagrams — that pass only recognizes ASCII '+--+--+' borders,
    so a diagram still in Unicode is invisible to it.
    """

    def _sub(m: re.Match) -> str:
        open_, block, close = m.group(1), m.group(2), m.group(3)
        return open_ + block.translate(_UNICODE_TO_ASCII) + close

    return _FENCE_RE.sub(_sub, markdown)


def repair_ascii_diagrams(markdown: str) -> str:
    """Re-align pipe columns in fenced ASCII box diagrams to match their border.

    Only touches fenced code blocks containing at least one '+--+--+' style
    border row — real code essentially never has one, so this doesn't risk
    mangling genuine code samples.
    """

    def _sub(m: re.Match) -> str:
        open_, block, close = m.group(1), m.group(2), m.group(3)
        if not any(_border_widths(line) for line in block.split("\n")):
            return m.group(0)
        return open_ + _repair_block(block) + close

    return _FENCE_RE.sub(_sub, markdown)


def find_diagram_issues(markdown: str) -> list[str]:
    """Flag diagram-shaped content that's still broken after repair_ascii_diagrams,
    for a human to review — this never rewrites anything, only reports.

    Three checks, each mirroring a real failure seen in generated lessons:
    - a diagram border drawn outside any fenced code block (frontend/PDF/slides
      all render fenced code verbatim in monospace — unfenced text doesn't get
      that treatment, so any spacing is lost);
    - forbidden Unicode box-drawing/arrow characters inside a fenced block
      (_DIAGRAM_RULES asks the model not to use them, but nothing enforces it);
    - a diagram row that still doesn't reconcile with its border after repair —
      not a spacing bug but a structurally broken diagram (missing pipes,
      content too wide for its cell).
    """
    issues: list[str] = []

    in_fence = False
    for line in markdown.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and _border_widths(line) is not None:
            issues.append(f"diagram border found outside a fenced code block: {line.strip()!r}")

    for m in _FENCE_RE.finditer(markdown):
        block = m.group(2)
        lines = block.split("\n")

        bad_chars = sorted(set(block) & _FORBIDDEN_UNICODE)
        if bad_chars:
            issues.append(
                f"forbidden Unicode diagram character(s) in a fenced block: {''.join(bad_chars)!r}"
            )

        if not any(_border_widths(line) for line in lines):
            continue
        widths: list[str] | None = None
        for line in lines:
            w = _border_widths(line)
            if w is not None:
                widths = w
            elif widths is not None and "|" in line and _repair_row(line, widths) is None:
                issues.append(f"diagram row doesn't reconcile with its border: {line.strip()!r}")

    return issues
