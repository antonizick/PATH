"""Phase 16f: new layouts, design variants, fuller slides, icons and the deck-wide variety rule.

No model, no browser: renders from JSON and `build_spec` with an injected
generator. The browser fit and axe checks are in `test_deck_layouts_browser.py`.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from deck_samples import FULLER, NEW_LAYOUTS, deck

from app import deck_spec
from app.deck_spec import (
    PROMPT_ICONS,
    _clean_slides,
    _content_unit_count,
    _layouts_used,
    _slide_text,
    _variety_problems,
    build_spec,
    image_mode_for,
    layout_allowance,
    split_sections,
)
from app.deck_template import (
    ICON_NAMES,
    IMAGE_MODE_TYPES,
    DeckSpecError,
    dropped_fields,
    icon_name,
    lint_spec,
    render_deck,
)

APP = Path(__file__).resolve().parents[1] / "app"


def _section(i: int, kind: str) -> str:
    return f"## Section {kind} {i}\n" + " ".join(f"fact{i}x{j}" for j in range(90)) + "\n"


def _strip_icons(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_icons(v) for k, v in value.items() if k != "icon"}
    if isinstance(value, list):
        return [_strip_icons(v) for v in value]
    return value


# ── Icons ────────────────────────────────────────────────────────────────────
def test_the_vendored_icons_are_plain_line_drawings_with_their_licence() -> None:
    icons = json.loads((APP / "deck_icons.json").read_text())
    assert 150 <= len(icons) <= 250
    assert tuple(sorted(icons)) == ICON_NAMES
    shape = re.compile(
        r'<(path|circle|rect|line|polyline|polygon|ellipse)( [a-z0-9]+="[^"<>]*")+/>'
    )
    for name, markup in icons.items():
        assert shape.sub("", markup) == "", f"{name}: unexpected markup"
        assert not re.search(r"on\w+=|href|script|style", markup, re.I), name
    licence = (APP / "deck_icons.LICENSE").read_text()
    assert "ISC License" in licence and "The MIT License" in licence and "Cole Bemis" in licence
    assert "lucide-static 1.96.0" in licence


def test_icon_names_are_allowlisted_and_markup_never_comes_from_the_slide() -> None:
    assert icon_name("Graduation Cap") == "graduation-cap"
    assert icon_name("not-an-icon") is None and icon_name(None) is None and icon_name(3) is None
    hostile = [
        "<svg onload=alert(1)>",
        'lightbulb"><script>alert(1)</script>',
        "../../etc/passwd",
    ]
    slides = [
        {**copy.deepcopy(NEW_LAYOUTS[1]), "icon": bad}  # callout
        for bad in hostile
    ] + [
        {
            "type": "steps",
            "heading": "H",
            "steps": [{"title": "a", "icon": "no-such-icon"}],
            "narration": "n",
        }
    ]
    html = render_deck(deck(slides))
    assert "onload" not in html and "<script>alert" not in html and "passwd" not in html
    assert html.count("<svg") == html.count('aria-hidden="true" focusable="false">') + html.count(
        'class="cycle-ring"'
    )
    assert 'class="ic callout-ic"' not in html, "an unknown icon draws nothing"
    known = render_deck(deck([{**NEW_LAYOUTS[1], "icon": "lightbulb"}]))
    assert known.count('class="ic callout-ic"') == 1


# ── Layouts render from JSON alone, with and without icons ────────────────────
@pytest.mark.parametrize("sample", NEW_LAYOUTS + FULLER, ids=lambda s: s["type"])
def test_every_layout_renders_with_and_without_icons(sample: dict) -> None:
    for slide in (sample, _strip_icons(sample)):
        html = render_deck(deck([slide, slide]))  # twice: both variants
        sections = html.split("<section")[2:]
        assert len(sections) == 2
        for text in _strip_icons([_slide_text(slide)]):
            for word in text.split()[:12]:
                assert word in html
        assert dropped_fields(slide) == []
    assert lint_spec(deck([sample])) == [], "samples sit at the caps, not over them"


def test_variants_are_deterministic_and_never_written_back() -> None:
    slides = copy.deepcopy([*NEW_LAYOUTS, *NEW_LAYOUTS])
    a, b = render_deck(deck(slides)), render_deck(deck(slides))
    assert a == b
    assert all("_v" not in s for s in slides)
    for marker in ("split-grid flip", "callout-wrap side", 'class="layers pyramid"', "example row"):
        assert a.count(marker) == 1, marker


def test_short_shapes_are_refused_at_render() -> None:
    for slide in (
        {"type": "cycle", "stages": ["a", "b"], "narration": "n"},
        {"type": "layers", "levels": ["a", "b"], "narration": "n"},
        {"type": "matrix", "quadrants": ["a", "b", "c"], "narration": "n"},
        {"type": "split", "points": ["a"], "narration": "n"},
    ):
        with pytest.raises(DeckSpecError):
            render_deck(deck([slide]))


def test_caps_lint_without_failing_the_render() -> None:
    long = " ".join(["word"] * 90)
    over = [
        {"type": "split", "heading": "h", "paragraph": long, "points": ["p"] * 5, "narration": "n"},
        {"type": "callout", "heading": "h", "callout": long, "narration": "n"},
        {"type": "cycle", "heading": "h", "stages": [{"title": "t", "detail": long}] * 7, "narration": "n"},
        {"type": "layers", "heading": "h", "levels": ["x"] * 6, "narration": "n"},
        {"type": "matrix", "heading": "h", "quadrants": ["q"] * 5, "narration": "n"},
        {"type": "example", "heading": "h", "problem": long, "working": ["w"] * 5, "result": long, "narration": "n"},
        {"type": "statement", "heading": "h", "statement": "s", "support": [long] * 4, "example": long, "narration": "n"},
        {"type": "content-list", "heading": "h", "items": ["a", "b"], "takeaway": long, "narration": "n"},
    ]  # fmt: skip
    warnings = "\n".join(lint_spec(deck(over)))
    for expected in (
        "paragraph over 80",
        "5 points, max 4",
        "callout over 30",
        "7 stages, max 6",
        "stages entry is over 16",
        "6 levels, max 5",
        "exactly 4 quadrants",
        "5 working, max 4",
        "problem over 30",
        "result over 20",
        "4 support, max 3",
        "support entry is over 18",
        "example over 30",
        "takeaway over 20",
    ):
        assert expected in warnings, expected
    render_deck(deck([s for s in over if s["type"] != "matrix"]))  # still renders


def test_supporting_fields_are_drawn_only_where_a_layout_shows_them() -> None:
    assert dropped_fields({"type": "statement", "statement": "s", "support": ["a"]}) == []
    assert dropped_fields({"type": "quote", "quote": "q", "takeaway": "t"}) == ["takeaway"]
    assert dropped_fields({"type": "content-list", "items": ["a"], "example": "e"}) == ["example"]


def test_the_player_fits_slides_and_honours_reduced_motion() -> None:
    html = render_deck(deck(NEW_LAYOUTS))
    assert "prefers-reduced-motion: reduce" in html and "reducedMotion" in html
    assert "function fitSlides()" in html and "FIT_MIN = 0.72" in html
    observer = re.search(r"entry\.target\.querySelectorAll\('([^']+)'\)", html).group(1)
    for sel in (".split-text", ".callout-panel", ".cycle-item", ".layer", ".quad", ".ex-part"):
        assert sel in observer and f"{sel}.animating" in html, sel


# ── Spec: inference, fallbacks, echo text, unit counts, pictures ──────────────
SEC = split_sections(_section(0, "x"))[0]


def test_inference_picks_each_new_layout_from_its_payload() -> None:
    raw = [{**_strip_icons(s), "type": "content-list"} for s in NEW_LAYOUTS]
    for s in raw:
        s.pop("covers", None)
    got = _clean_slides(copy.deepcopy(raw), SEC, budget=9)
    assert [s["type"] for s in got] == [s["type"] for s in NEW_LAYOUTS]
    untyped = [{k: v for k, v in s.items() if k != "type"} for s in raw]
    assert [s["type"] for s in _clean_slides(untyped, SEC, budget=9)] == [
        s["type"] for s in NEW_LAYOUTS
    ]


def test_a_shape_without_enough_parts_keeps_its_text_in_another_layout() -> None:
    got = _clean_slides(
        [
            {"type": "cycle", "stages": [{"title": "a", "detail": "x"}, "b"], "narration": "n"},
            {"type": "layers", "levels": ["base", "top"], "narration": "n"},
            {"type": "matrix", "quadrants": [{"label": "q1", "detail": "d"}, "q2", "q3"], "narration": "n"},
            {"type": "split", "points": ["only points"], "narration": "n"},
            {"type": "example", "working": ["a line"], "narration": "n"},
        ],
        SEC,
        budget=9,
    )  # fmt: skip
    assert [s["type"] for s in got] == [
        "steps",
        "steps",
        "content-list",
        "content-list",
        "content-list",
    ]
    assert got[0]["steps"] == [{"title": "a", "detail": "x"}, {"title": "b"}]
    assert got[2]["items"] == [{"label": "q1", "detail": "d"}, "q2", "q3"]
    assert "matrix" not in [s["type"] for s in got] and all(dropped_fields(s) == [] for s in got)


def test_the_echo_check_sees_every_new_field() -> None:
    slide = {
        "paragraph": "para-text",
        "points": [{"label": "pt-label", "detail": "pt-detail"}],
        "callout": "callout-text",
        "example": "example-text",
        "stages": [{"title": "stage-title", "detail": "stage-detail"}],
        "levels": [{"title": "level-title", "detail": "level-detail"}],
        "quadrants": [{"label": "quad-label", "detail": "quad-detail"}],
        "axes": {"x": "axis-x", "y": "axis-y"},
        "problem": "problem-text",
        "working": ["working-line"],
        "result": "result-text",
        "support": ["support-point"],
        "takeaway": "takeaway-text",
        "cards": [{"title": "c", "points": [{"label": "card-label", "detail": "card-detail"}]}],
    }
    seen = _slide_text(slide)
    for word in re.findall(r"[a-z]+-[a-z]+", json.dumps(slide)):
        assert word in seen, word


def test_unit_counts_for_the_new_layouts() -> None:
    assert _content_unit_count({"type": "split", "paragraph": "p", "points": ["a", "b"]}) == 3
    assert _content_unit_count({"type": "cycle", "stages": ["a", "b", "c", "d"]}) == 4
    assert _content_unit_count({"type": "matrix", "quadrants": ["a"] * 4}) == 4
    assert _content_unit_count({"type": "callout", "callout": "c"}) == 1


def test_split_callout_and_example_take_an_inset_picture_and_diagrams_do_not() -> None:
    small = {
        "split": {"type": "split", "paragraph": "short words here", "points": ["a", "b"]},
        "callout": {"type": "callout", "callout": "c", "points": ["a", "b"]},
        "example": {"type": "example", "problem": "p", "working": ["w1", "w2"], "result": "r"},
    }
    for kind, slide in small.items():
        assert image_mode_for(slide) == "inset" and kind in IMAGE_MODE_TYPES["inset"]
    for slide in NEW_LAYOUTS:
        if slide["type"] in ("cycle", "layers", "matrix"):
            assert image_mode_for(slide) is None
    assert image_mode_for(NEW_LAYOUTS[0]) is None, "a full split slide is too wordy for a picture"
    support = {"type": "definition", "term": "t", "definition": "d", "support": ["a"]}
    assert image_mode_for(support) == "inset"


# ── The deck-wide variety rule ───────────────────────────────────────────────
def _list_slide(n: int) -> dict:
    return {
        "type": "content-list",
        "heading": f"Point group {n}",
        "items": [{"label": f"l{n}{k}", "detail": f"detail {n} {k}"} for k in range(4)],
        "narration": " ".join(f"spoken{n}w{j}" for j in range(140)),
    }


def test_variety_rule_names_runs_and_overused_layouts() -> None:
    prior = [_list_slide(i) for i in range(4)]
    problems = _variety_problems(prior, [_list_slide(9)], sections_left=4, sections_done=4)
    text = " ".join(problems)
    assert "third content-list slide in a row" in text
    assert f"no layout may carry more than {layout_allowance(5 + 4)}" in text
    assert "split" in text, "the repair hears which layouts are still unused"
    varied = [{"type": t} for t in ("statement", "steps", "content-list", "compare")]
    assert _variety_problems(varied, [{"type": "definition"}], sections_left=4) == []
    # A short deck has no room to vary: only the three-in-a-row rule applies.
    assert _variety_problems([{"type": "steps"}], [{"type": "steps"}], sections_left=1) == []


def test_layouts_used_states_the_remaining_allowance() -> None:
    ctx = _layouts_used([_list_slide(i) for i in range(3)], total=12)
    assert "content-list x3" in ctx and "no layout may carry more than 4" in ctx
    assert "content-list 1 more" in ctx and "Not used yet:" in ctx and "matrix" in ctx


def _generator(first: str, repaired: str | list[str], calls: list[str]):
    """Sections answer with `first`; repairs answer with `repaired` (in turn, if a list)."""
    rota = [repaired] if isinstance(repaired, str) else repaired
    shapes = {
        "content-list": lambda i: _list_slide(i),
        "steps": lambda i: {
            "type": "steps",
            "heading": f"Sequence {i}",
            "steps": [{"title": f"go{i}{k}", "detail": f"then {i} {k}"} for k in range(3)],
            "narration": " ".join(f"say{i}w{j}" for j in range(140)),
        },
        "definition": lambda i: {
            "type": "definition",
            "heading": f"Term {i}",
            "term": f"term{i}",
            "definition": f"meaning of term {i}",
            "narration": " ".join(f"tell{i}w{j}" for j in range(140)),
        },
        "split": lambda i: {
            "type": "split",
            "heading": f"Reason {i}",
            "paragraph": f"prose about reason {i} " * 6,
            "points": [f"p{i}a", f"p{i}b"],
            "narration": " ".join(f"talk{i}w{j}" for j in range(140)),
        },
        "statement": lambda i: {
            "type": "statement",
            "heading": f"Claim {i}",
            "statement": f"claim number {i} stated plainly",
            "support": [f"support {i} a", f"support {i} b"],
            "narration": " ".join(f"voice{i}w{j}" for j in range(140)),
        },
    }

    def gen(system: str, user: str) -> tuple[str, str]:
        if user.startswith("Write the opening"):
            calls.append("bookend")
            return json.dumps({"opening": {}, "closing": {}}), "fake"
        i = len(calls)
        repair = "previous output for this section had these problems" in system
        calls.append("repair" if repair else "section")
        kind = rota[calls.count("repair") % len(rota)] if repair else first
        shape = shapes[kind](i)
        return json.dumps({"slides": [shape]}), "fake"

    return gen


def test_a_deck_of_lists_is_repaired_into_variety() -> None:
    body = "".join(_section(i, "s") for i in range(9))
    calls: list[str] = []
    spec, _ = build_spec(
        title="Lists",
        body=body,
        generate=_generator("content-list", ["statement", "steps", "split", "definition"], calls),
    )
    kinds = [s["type"] for s in spec["slides"][1:-1]]
    assert len(kinds) == 9
    assert kinds.count("content-list") <= layout_allowance(len(kinds)), kinds
    assert all(kinds[j] != kinds[j - 1] or kinds[j] != kinds[j - 2] for j in range(2, len(kinds)))
    assert calls.count("section") == 9 and calls.count("repair") <= 9, "at most one repair each"


def test_a_varied_deck_buys_no_repairs() -> None:
    body = "".join(_section(i, "v") for i in range(8))
    calls: list[str] = []
    rota = ["content-list", "statement", "steps", "definition", "split"]
    gens = [_generator(k, k, calls) for k in rota]

    def rotate(system: str, user: str) -> tuple[str, str]:
        return gens[calls.count("section") % len(gens)](system, user)

    spec, _ = build_spec(title="Varied", body=body, generate=rotate)
    assert calls.count("repair") == 0, calls
    assert len(spec["slides"]) == 10


def test_a_list_shaped_lesson_still_builds_when_no_other_layout_fits() -> None:
    body = "".join(_section(i, "l") for i in range(9))
    calls: list[str] = []
    spec, coverage = build_spec(
        title="Only lists", body=body, generate=_generator("content-list", "content-list", calls)
    )
    assert coverage["ok"] and len(spec["slides"]) == 11
    assert calls.count("section") + calls.count("repair") <= 18, "repair stays bounded"


def test_the_section_prompt_lists_layouts_and_the_icon_allowlist() -> None:
    seen: list[str] = []

    def gen(system: str, user: str) -> tuple[str, str]:
        seen.append(system)
        return json.dumps({"slides": [_list_slide(0)]}), "fake"

    build_spec(title="P", body=_section(0, "p"), generate=gen)
    system = seen[0]
    for kind in ("`split`", "`callout`", "`cycle`", "`layers`", "`matrix`", "`example`"):
        assert kind in system, kind
    assert "graduation-cap" in system and "lightbulb" in system
    assert '"takeaway"' in system and '"support"' in system
    assert set(PROMPT_ICONS) <= set(ICON_NAMES)
    # Ollama runs at its default 4096-token context: a section prompt much past the
    # pre-16f ~6.7k chars truncated the model's answer (ADR-0045).
    bare = deck_spec._section_system("T", "o", split_sections("## A\nword")[0], [], "")
    assert len(bare) < 8000, len(bare)


def test_deck_stats_reports_mix_share_and_words(tmp_path: Path) -> None:
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "scripts" / "deck_stats.py"
    spec_loader = importlib.util.spec_from_file_location("deck_stats", path)
    mod = importlib.util.module_from_spec(spec_loader)
    spec_loader.loader.exec_module(mod)  # type: ignore[union-attr]
    f = tmp_path / "spec.json"
    f.write_text(json.dumps(deck([*NEW_LAYOUTS, deck_spec_slide()])))
    stats = mod.deck_stats(json.loads(f.read_text()))
    assert stats["teaching"] == 7 and stats["distinct"] == 7
    assert stats["top_share"] == pytest.approx(1 / 7, abs=0.01)
    assert stats["median_words"] > 50


def deck_spec_slide() -> dict:
    return {"type": "statement", "heading": "h", "statement": "one two three", "narration": "n"}


def test_variety_constants_match_the_adr() -> None:
    assert deck_spec.VARIETY_MIN_SLIDES == 8 and deck_spec.VARIETY_MAX_SHARE == 0.35
    assert deck_spec.VARIETY_MIN_LAYOUTS == 5
    assert layout_allowance(8) == 3 and layout_allowance(20) == 7


def test_section_calls_turn_thinking_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # qwen3 thinking inside Ollama's JSON mode overflowed the default 4096-token
    # context and emptied sections (ADR-0045); the plain-text answer still parses.
    sent: dict = {}

    class R:
        content = 'Here you go: {"slides": [{"type": "statement", "statement": "x"}]}'
        model = "m"

    def fake(messages, role, **kw):
        sent.update(kw)
        return R()

    monkeypatch.setattr(deck_spec, "chat_with_meta", fake)
    content, _ = deck_spec._default_generate("s", "u")
    assert sent == {"think": False}
    assert deck_spec._parse(content, "slides")[0]["type"] == "statement"


def test_fields_nested_under_a_literal_payload_key_are_lifted_out() -> None:
    raw = [
        {
            "type": "content-list",
            "heading": "Castes",
            "narration": "n",
            "payload": {"items": [{"label": "Queen", "detail": "lays the eggs"}, "Drones mate"]},
        }
    ]
    sec = split_sections("## Castes\n" + "word " * 60)[0]
    out = _clean_slides(raw, sec)
    assert out and out[0]["type"] == "content-list" and len(out[0]["items"]) == 2
    assert "payload" not in out[0]


def _stmt(i: int, note: str = "") -> dict:
    s = {
        "type": "statement",
        "heading": f"H{i}",
        "statement": f"Idea {i} matters",
        "support": [f"Reason {i} one", f"Reason {i} two"],
        "narration": "n",
        "covers": ["s"],
    }
    if note:
        s["note"] = note
    return s


def test_rebalance_shows_a_third_statement_in_a_row_as_a_callout_losslessly() -> None:
    slides = [_stmt(i) for i in range(5)] + [_list_slide(i) for i in range(4)]
    out = deck_spec._rebalance(copy.deepcopy(slides))
    kinds = [s["type"] for s in out]
    # 9 teaching slides allow 3 statements: the 3rd in a row and the 4th overall move.
    assert kinds[:5] == ["statement", "statement", "callout", "statement", "callout"]
    moved = out[2]
    assert moved["callout"] == "Idea 2 matters" and moved["points"] == [
        "Reason 2 one",
        "Reason 2 two",
    ]
    assert "statement" not in moved and "support" not in moved
    assert all(not dropped_fields(s) for s in out)


def test_rebalance_leaves_short_decks_and_unfittable_statements_alone() -> None:
    short = [_stmt(i) for i in range(5)]
    assert deck_spec._rebalance(copy.deepcopy(short)) == short
    long_note = "word " * 25
    slides = [_stmt(i, note=long_note) for i in range(9)]
    assert [s["type"] for s in deck_spec._rebalance(copy.deepcopy(slides))] == ["statement"] * 9


def test_five_or_more_steps_read_down_two_columns_unless_a_picture_is_beside_them() -> None:
    steps = [{"title": f"Step {i}", "detail": "does a thing"} for i in range(5)]
    slide = {"type": "steps", "heading": "H", "steps": steps, "narration": "n"}
    html = render_deck(deck([slide]))
    assert 'class="steps two" style="grid-template-rows:repeat(3,auto)"' in html
    four = render_deck(deck([{**slide, "steps": steps[:4]}]))
    assert "steps two" not in four
