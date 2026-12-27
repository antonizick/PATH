"""Runnable check: ASCII diagram border/pipe realignment.

Fixture is the actual broken text pulled from lessons.id=389 ("The Chessboard
and Setup") — border cells are 2 dashes wide, content cells were 1 space wide.

Run: cd backend && .venv/bin/python tests/checks/test_ascii_diagram.py
"""

from app.ascii_diagram import find_diagram_issues, normalize_diagram_unicode, repair_ascii_diagrams

broken = (
    "```\n"
    "+--+--+--+--+--+--+--+--+\n"
    "| | | | | | | | | Rank 8\n"
    "+--+--+--+--+--+--+--+--+\n"
    "| | | | | | | | |\\/ Rank 1\n"
    "+--+--+--+--+--+--+--+--+\n"
    " a b c d e f g h\n"
    "```"
)
fixed = repair_ascii_diagrams(broken)
lines = fixed.split("\n")
plus_cols = [i for i, c in enumerate(lines[1]) if c == "+"]
pipe_cols = [i for i, c in enumerate(lines[2]) if c == "|"]
assert plus_cols == pipe_cols, (plus_cols, pipe_cols)

# genuine code blocks (no '+--+' border row) must be left untouched
code_sample = "```python\ndef f(x):\n    return x + 1\n```"
assert repair_ascii_diagrams(code_sample) == code_sample

# prose with no fenced blocks at all must pass through unchanged
prose = "Just some **markdown** text, no diagrams here."
assert repair_ascii_diagrams(prose) == prose

# a clean, fully-repaired diagram should raise no flags
assert find_diagram_issues(fixed) == []

# Unicode box-drawing chars inside a fenced block are flagged even though
# repair_ascii_diagrams doesn't touch them (its border regex is ASCII-only)
unicode_block = "```\n┌──┐\n│  │\n└──┘\n```"
assert repair_ascii_diagrams(unicode_block) == unicode_block  # untouched, not this function's job
issues = find_diagram_issues(unicode_block)
assert any("Unicode" in i for i in issues), issues

# a border row sitting outside any fence is flagged too
unfenced = "some prose\n+--+--+\n| | |\nmore prose"
issues = find_diagram_issues(unfenced)
assert any("outside a fenced code block" in i for i in issues), issues

# a diagram that already reconciles cleanly with its border raises nothing
clean = "```\n+--+--+\n|  |  |\n+--+--+\n```"
assert find_diagram_issues(clean) == []

# Unicode box border -> normalized to ASCII -> then cleanly repaired end to end
unicode_board = "```\n" "┌──┬──┐\n" "│ │ │ Rank 2\n" "└──┴──┘\n" "```"
normalized = normalize_diagram_unicode(unicode_board)
assert "┌" not in normalized and "│" not in normalized, normalized
end_to_end = repair_ascii_diagrams(normalized)
assert find_diagram_issues(end_to_end) == [], find_diagram_issues(end_to_end)

# real code must never be touched by the transliteration either
real_code = "```python\nx = 1  # not a diagram\n```"
assert normalize_diagram_unicode(real_code) == real_code

print("OK")
