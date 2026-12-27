"""Runnable check: lesson body -> slide spec, and the coverage gate that guards it.

The model is stubbed throughout — this exercises the splitter, the coverage
manifest, the repair loop, and the Phase 0 renderer end to end without touching
Ollama, Bedrock, or the DB. A live smoke test against the configured router is
`--live` (needs Ollama up or Bedrock credentials).

Run: cd backend && .venv/bin/python tests/checks/test_deck_spec.py [--live]
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import settings  # noqa: E402
from app.deck_spec import (  # noqa: E402
    CoverageError,
    build_spec,
    coverage_report,
    split_sections,
)
from app.deck_template import render_deck  # noqa: E402

# ── A realistic compiled lesson body ─────────────────────────────────────────
BODY = """A firewall that lets the wrong packet through usually has the right rules
in the wrong order. This lesson works out exactly what happens to a packet as it
meets a rule table, and why a correct-looking rule can never fire. [1]

## Top-down, first-match-wins
Rules are evaluated in order, starting at the top of the table. The first rule
whose match criteria fit the packet decides the packet's fate, and evaluation
stops there. No later rule is consulted, no scoring happens, and no rule is
"stronger" than another. [1]

A packet arriving on port 443 from 10.0.0.5 is tested against rule 1, then rule 2,
and so on. If rule 4 says "allow tcp/443 from 10.0.0.0/8" then the packet is
allowed and rules 5 through 400 never see it. This is why a deny rule placed
below a broad allow is dead weight — correct in isolation, unreachable in place.

## Shadowing
A rule is shadowed when some rule above it matches everything the lower rule
would have matched. The lower rule is unreachable: it can never fire, no matter
what traffic arrives. Shadowing is not a syntax error and no firewall will
reject the configuration, so it survives review and shows up months later as a
policy that "does not work".

```
1  allow  any    -> any    tcp/443
2  deny   10.0.0.0/8 -> any tcp/443   <- shadowed by rule 1
```

The tell is the hit counter. A rule with zero hits after a month of production
traffic is either shadowed or genuinely unused, and the two look identical from
the config alone.

## Reading hit counters
Every enforcement point keeps a per-rule counter. Sort the table by hits
ascending and the dead rules float to the top of the list.

## Key Points
- Rules evaluate top-down; the first match terminates evaluation
- A shadowed rule can never fire and is not a syntax error
- Zero hit counts after real traffic indicate a dead rule

## Check Yourself
- Why can a deny rule below a broad allow never fire?
- What does a zero hit counter tell you?

## References
[1] "the first matching rule is applied" — https://example.org/fw-guide
"""

CITATIONS = [
    {
        "source_id": 41,
        "quote": "the first matching rule is applied",
        "url": "https://example.org/fw-guide",
    }
]

# ── Splitter ─────────────────────────────────────────────────────────────────
sections = split_sections(BODY, lesson_title="Firewall Rule Evaluation Order")
by_heading = {s.heading: s for s in sections}

assert sections[0].heading == "Firewall Rule Evaluation Order", "preamble becomes s0"
assert sections[0].teach and sections[0].id == "s0"
assert [s.id for s in sections] == [f"s{i}" for i in range(len(sections))], "ids are ordered"

assert by_heading["References"].teach is False, "References is machine-generated, not teaching"
assert by_heading["Check Yourself"].teach is False
assert by_heading["Key Points"].teach is False and by_heading["Key Points"].recap
assert by_heading["Top-down, first-match-wins"].teach
assert by_heading["Shadowing"].teach

# Short sections are transitions, not slides.
assert by_heading["Reading hit counters"].words < 60
short = split_sections("## Tiny\nOne short line here.\n")
assert short[0].teach is False, "a 4-word section must not demand its own slide"

# Fenced code must not inflate the depth-ratio denominator.
shadow = by_heading["Shadowing"]
assert "allow  any" not in " ".join(str(shadow.words)), "sanity"
plain = shadow.text.split("```")[0] + shadow.text.split("```")[-1]
assert shadow.words < len(plain.split()) + 20, "code fence words excluded from the count"

# Citation markers are picked up per section, for deterministic provenance.
assert by_heading["Top-down, first-match-wins"].cites == [1]
assert by_heading["Shadowing"].cites == []

# ── Coverage report ──────────────────────────────────────────────────────────
teaching = [s for s in sections if s.teach]
deep = [
    {"covers": [s.id], "narration": "word " * int(s.words * 0.5), "items": ["a"]} for s in teaching
]
rep = coverage_report(sections, deep)
assert rep["ok"] and rep["missed"] == [] and rep["shallow"] == []

thin = [
    {"covers": [s.id], "narration": "word " * max(1, int(s.words * 0.1)), "items": ["a"]}
    for s in teaching
]
rep_thin = coverage_report(sections, thin)
assert rep_thin["ok"], "thin narration is a warning, not a coverage failure"
assert len(rep_thin["shallow"]) == len(teaching), rep_thin["shallow"]
assert any("under-narrated" in w for w in rep_thin["warnings"])

rep_missing = coverage_report(sections, deep[:-1])
assert not rep_missing["ok"] and rep_missing["missed"] == [teaching[-1].heading]

# A slide spanning two sections splits its narration between them.
split_slide = [
    {"covers": [teaching[0].id, teaching[1].id], "narration": "word " * 100, "items": ["a"]}
]
rep_split = coverage_report(sections, split_slide)
got = {p["id"]: p["narration_words"] for p in rep_split["sections"]}
assert got[teaching[0].id] == 50 and got[teaching[1].id] == 50, got

# Echo detection: narration that reads the bullets back.
echoed = [
    {
        "covers": [teaching[0].id],
        "narration": "Rules evaluate in order and the first match terminates evaluation",
        "items": ["Rules evaluate in order", "the first match terminates evaluation"],
    }
]
assert coverage_report(sections, echoed)["echoes"], "bullet-echo must be detected"

# ── Phase 6.5: near-duplicate headings ───────────────────────────────────────
from app.deck_spec import _duplicate_headings, _heading_overlap, _per_section_budget  # noqa: E402

# The exact failure qwen3.6:27b produced: three slides restating one section.
qwen_headings = ["The Shadowed Rule Trap", "The Shadowed Rule Problem", "Rule Shadowing Defined"]
# Scores exactly 0.5 ({shadowed,rule,trap} vs {shadowed,rule,problem}); the
# threshold is set to catch this specific observed case.
assert _heading_overlap(qwen_headings[0], qwen_headings[1]) == 0.5
assert _heading_overlap(qwen_headings[0], qwen_headings[1]) >= settings.deck_max_heading_overlap
dupes = _duplicate_headings([{"heading": h} for h in qwen_headings])
assert dupes, "the observed local-model duplication must be detected"
# Genuinely distinct headings must not trip it.
assert not _duplicate_headings(
    [
        {"heading": "Top-down evaluation"},
        {"heading": "Reading hit counters"},
        {"heading": "Shadowing"},
    ]
)
# Stopwords alone are not similarity.
assert _heading_overlap("The order of the rules", "What is a packet") == 0.0

# It reaches the repair prompt as a stated problem.
from app.deck_spec import _section_problems  # noqa: E402

probs = _section_problems(
    teaching[0],
    [{"heading": h, "items": ["x"], "narration": "word " * 300} for h in qwen_headings[:2]],
)
assert any("same heading" in p for p in probs), probs

# ── Phase 6.5: slide budget honours the deck cap without dropping content ────
assert _per_section_budget(3) == settings.deck_max_slides_per_section, "few sections: no squeeze"
assert _per_section_budget(24) == 1, "many sections: 1 each, never 0"
assert _per_section_budget(100) == 1, "a section never loses its only slide to the cap"
assert _per_section_budget(0) == settings.deck_max_slides_per_section
for n in (1, 5, 12, 24, 40):
    assert _per_section_budget(n) >= 1
    if n <= settings.deck_max_slides:
        assert _per_section_budget(n) * n <= max(settings.deck_max_slides, n), n


# ── build_spec with a stubbed model ──────────────────────────────────────────
def good_slides(section_words: int) -> str:
    """Narration comfortably over the depth ratio, sharing no bigrams with bullets."""
    return json.dumps(
        {
            "slides": [
                {
                    "type": "content-list",
                    "heading": "A heading",
                    "subtitle": "sub",
                    "items": [{"label": "Ordered", "detail": "top to bottom"}],
                    "covers": ["WRONG"],  # deliberately wrong — must be overwritten
                    "narration": "Consider what happens when a packet arrives. "
                    * max(12, section_words // 8),
                }
            ]
        }
    )


calls: list[str] = []


def stub(system: str, user: str) -> tuple[str, str]:
    calls.append(user)
    if "opening and closing" in user:
        return json.dumps(
            {
                "opening": {
                    "heading": "Firewall Rule Evaluation Order",
                    "subtitle": "s",
                    "lede": "l",
                    "tags": ["Networking"],
                    "narration": "n " * 100,
                },
                "closing": {
                    "heading": "Recap",
                    "closing_line": "c",
                    "closing_body": "b",
                    "narration": "n " * 100,
                },
            }
        ), "stub-model"
    words = max(s.words for s in teaching)
    return good_slides(words), "stub-model"


spec, cov = build_spec(
    title="Firewall Rule Evaluation Order",
    body=BODY,
    objectives=["Explain rule evaluation order"],
    citations=CITATIONS,
    subtitle="Module 3 · Lesson 2",
    generate=stub,
)

assert cov["ok"] and cov["missed"] == [], cov
assert spec["slides"][0]["type"] == "title" and spec["slides"][-1]["type"] == "closing"
assert len(spec["slides"]) == len(teaching) + 2, "one slide per teaching section + bookends"
assert spec["model"] == "stub-model"

# `covers` comes from us, never from the model — a lying model must not be able
# to corrupt the manifest the gate depends on.
body_slides = spec["slides"][1:-1]
assert all(s["covers"][0].startswith("s") for s in body_slides)
assert {s["covers"][0] for s in body_slides} == {s.id for s in teaching}

# Citations are attached deterministically from the body's [N] markers.
cited_ids = {s["covers"][0] for s in body_slides if "citation" in s}
assert cited_ids == {s.id for s in teaching if s.cites}, "exactly the sections carrying [N]"
assert cited_ids, "the fixture has cited sections"
one = next(s for s in body_slides if "citation" in s)
assert one["citation"] == {
    "label": "example.org",
    "url": "https://example.org/fw-guide",
    "source_id": 41,
}, one["citation"]

# Audio paths are sequential over the final ordering, intro slide included.
assert spec["intro_audio"] == "audio/slide.01.mp3"
assert [s["audio"] for s in spec["slides"]] == [
    f"audio/slide.{i:02d}.mp3" for i in range(2, len(spec["slides"]) + 2)
]

# Phase 0 must accept Phase 1's output — the seam that matters.
html = render_deck(spec)
assert html.startswith("<!DOCTYPE html>")
assert html.count('<section class="slide') == len(spec["slides"]) + 1
assert 'data-audio="audio/slide.01.mp3"' in html and "example.org" in html

# ── Repair loop ──────────────────────────────────────────────────────────────
attempts: list[int] = []


def thin_then_good(system: str, user: str) -> tuple[str, str]:
    if "opening and closing" in user:
        return "{}", "stub-model"  # exercise the bookend fallback too
    attempts.append(1)
    if "had these problems" in system:
        return good_slides(max(s.words for s in teaching)), "stub-model"
    return json.dumps(
        {
            "slides": [
                {"type": "content-list", "heading": "h", "items": ["a"], "narration": "too short"}
            ]
        }
    ), "stub-model"


spec2, cov2 = build_spec(title="T", body=BODY, citations=CITATIONS, generate=thin_then_good)
assert len(attempts) == 2 * len(teaching), "every thin section gets exactly one retry"
assert cov2["ok"] and not cov2["shallow"], "the repair fixed the depth shortfall"
assert spec2["slides"][0]["heading"] == "T", "bookend fallback fills in on bad JSON"
assert spec2["slides"][-1]["narration"], "fallback closing still has narration"


def always_worse(system: str, user: str) -> tuple[str, str]:
    if "opening and closing" in user:
        return "{}", "m"
    if "had these problems" in system:
        return json.dumps({"slides": []}), "m"  # repair returns nothing
    return json.dumps(
        {"slides": [{"type": "content-list", "heading": "h", "items": ["a"], "narration": "short"}]}
    ), "m"


spec3, cov3 = build_spec(title="T", body=BODY, generate=always_worse)
assert len(spec3["slides"]) == len(teaching) + 2, "a worse retry must not discard the first attempt"
assert cov3["shallow"], "and the shortfall is reported rather than hidden"


# ── Hard failure: a section that never produces a slide ──────────────────────
def never_works(system: str, user: str) -> tuple[str, str]:
    return json.dumps({"slides": []}), "m"


try:
    build_spec(title="T", body=BODY, generate=never_works)
except CoverageError as exc:
    assert "Shadowing" in str(exc) and "Top-down" in str(exc), str(exc)
else:
    raise AssertionError("expected CoverageError when sections produce no slides")

try:
    build_spec(title="T", body="## Tiny\nnot enough.\n", generate=stub)
except CoverageError as exc:
    assert "no teachable sections" in str(exc)
else:
    raise AssertionError("expected CoverageError on a body with nothing to teach")

# ── Layout variety: what the generator is allowed to produce ─────────────────
from app.deck_spec import _clean_slides, _layouts_used, _slide_text  # noqa: E402

sec = teaching[0]
varied = _clean_slides(
    [
        {"type": "statement", "statement": "First match wins", "narration": "n"},
        {"type": "compare", "columns": [{"title": "A"}, {"title": "B"}], "narration": "n"},
        {"type": "steps", "steps": [{"title": "one"}], "narration": "n"},
    ],
    sec,
    budget=5,
)
assert [s["type"] for s in varied] == ["statement", "compare", "steps"], varied
assert all(s["covers"] == [sec.id] for s in varied), "covers is still ours, not the model's"

# A type that doesn't match its payload is re-derived from the content rather
# than dropped — losing a section's teaching over a mislabelled slide would be
# far worse than rendering it in the layout it actually fits.
inferred = _clean_slides(
    [
        {"type": "steps", "items": ["a", "b"], "narration": "n"},  # no steps -> list
        {"type": "cards-grid", "term": "Shadowing", "narration": "n"},  # no cards -> definition
        {
            "type": "compare",
            "columns": [{"title": "only one"}],  # one panel isn't a comparison
            "items": ["x"],
            "narration": "n",
        },
        {"type": "quote", "narration": "n"},  # nothing renderable -> dropped
    ],
    sec,
    budget=9,
)
assert [s["type"] for s in inferred] == ["content-list", "definition", "content-list"], [
    s["type"] for s in inferred
]

# Every layout's visible text must reach the echo check. A layout it cannot read
# is a layout the model may safely read aloud verbatim.
rich = {
    "type": "compare",
    "columns": [{"title": "Specific", "points": ["narrow rules first"]}],
    "steps": [{"title": "walk the list", "detail": "top down"}],
    "stats": [{"value": "40k", "label": "rules"}],
    "events": [{"when": "Day 1", "title": "clean"}],
    "statement": "order is policy",
    "quote": "the list is the program",
    "term": "shadowed rule",
    "code": "iptables -L",
}
seen = _slide_text(rich)
for fragment in (
    "narrow rules first",
    "walk the list",
    "top down",
    "40k",
    "rules",
    "Day 1",
    "clean",
    "order is policy",
    "the list is the program",
    "shadowed rule",
    "iptables -L",
    "Specific",
):
    assert fragment in seen, f"echo check is blind to {fragment!r}"

# Three same-layout slides on one section is padding, and the repair prompt says so.
same = [
    {"type": "content-list", "heading": f"H{i}", "items": ["x"], "narration": "word " * 400}
    for i in range(3)
]
assert any("same layout" in p for p in _section_problems(sec, same)), _section_problems(sec, same)
# Two is not: an ordinary two-list section must not buy an extra model round-trip.
assert not any("same layout" in p for p in _section_problems(sec, same[:2]))

# Deck-wide sameness is invisible to a per-section call, so the prompt is told.
assert "first section" in _layouts_used([])
ctx = _layouts_used([{"type": "content-list"}, {"type": "content-list"}, {"type": "steps"}])
assert "content-list x2" in ctx and "steps x1" in ctx, ctx
assert "not just been seen" in ctx

print(
    f"deck spec OK — {len(teaching)} teaching sections, {len(spec['slides'])} slides, "
    f"coverage ratio {cov['ratio']}, thresholds depth>={settings.deck_min_depth_ratio} "
    f"echo<={settings.deck_max_echo_ratio}"
)

# ── Detail level: curriculum_coverage objective gap-fill ─────────────────────
from app.deck_spec import objective_coverage  # noqa: E402

assert objective_coverage(
    ["Explain rule evaluation order"],
    [{"narration": "We explain rule evaluation order here.", "items": ["a"]}],
)[0]["covered"]
assert not objective_coverage(
    ["Explain rule evaluation order"],
    [{"narration": "Packets travel across network cables", "items": ["a"]}],
)[0]["covered"]

OBJECTIVE = "Identify a shadowed rule using hit counters"


def missing_objective_then_fill(system: str, user: str) -> tuple[str, str]:
    calls.append(user)
    if "opening and closing" in user:
        return json.dumps(
            {
                "opening": {"heading": "T", "narration": "n " * 100},
                "closing": {"heading": "Recap", "narration": "n " * 100},
            }
        ), "stub-model"
    if user.startswith("Convert the section 'Objective check:"):
        return json.dumps(
            {
                "slides": [
                    {
                        "type": "statement",
                        "heading": "Hit counters matter",
                        "statement": "Identify a shadowed rule using hit counters",
                        "narration": "To identify a shadowed rule, sort the hit counters ascending; a rule "
                        "whose hit counters stay at zero after real traffic is shadowed. " * 4,
                    }
                ]
            }
        ), "stub-model"
    return good_slides(max(s.words for s in teaching)), "stub-model"


# "overview" (default, and the explicit param) must not change: no gap-fill
# call, no hard gate, but the per-objective diagnostic still lands in coverage
# for visibility. Also covers the implicit settings.deck_detail_level fallback,
# since neither call below passes detail_level.
calls.clear()
spec4, cov4 = build_spec(title="T", body=BODY, objectives=[OBJECTIVE], generate=stub)
assert not any("Objective check" in c for c in calls), "overview mode must not gap-fill"
assert "objectives" in cov4 and not cov4["objectives"][0]["covered"], cov4["objectives"]
assert spec4["detail_level"] == "overview", spec4["detail_level"]

calls.clear()
spec5, cov5 = build_spec(
    title="T",
    body=BODY,
    objectives=[OBJECTIVE],
    detail_level="curriculum_coverage",
    generate=missing_objective_then_fill,
)
assert any(
    c.startswith("Convert the section 'Objective check:") for c in calls
), "a gap-fill call must fire when no section slide touches the objective"
assert cov5["objectives"][0]["covered"], cov5["objectives"]
assert len(spec5["slides"]) == len(teaching) + 3, "bookends + exactly one gap-fill slide"
assert spec5["detail_level"] == "curriculum_coverage", spec5["detail_level"]


def never_fills(system: str, user: str) -> tuple[str, str]:
    if "opening and closing" in user:
        return json.dumps({"opening": {}, "closing": {}}), "m"
    if user.startswith("Convert the section 'Objective check:"):
        return json.dumps({"slides": []}), "m"
    return good_slides(max(s.words for s in teaching)), "m"


def deny_judge(system: str, user: str) -> tuple[str, str]:
    return json.dumps({"covered": False, "reason": "not actually taught"}), "m"


try:
    build_spec(
        title="T",
        body=BODY,
        objectives=[OBJECTIVE],
        detail_level="curriculum_coverage",
        generate=never_fills,
        judge=deny_judge,
    )
except CoverageError as exc:
    assert "objectives not covered" in str(exc), str(exc)
else:
    raise AssertionError("expected CoverageError when an objective is never covered")

print(
    "objective coverage OK — overview mode unchanged, curriculum_coverage gap-fills and hard-gates"
)

# ── LLM judge fallback: escalation when the keyword gate can't tell ──────────
judge_calls: list[str] = []


def approve_judge(system: str, user: str) -> tuple[str, str]:
    judge_calls.append(user)
    return json.dumps(
        {"covered": True, "reason": "the deck explains this via a different term"}
    ), "m"


# Keyword check never passes (gap-fill produces nothing new, same as
# never_fills), but the judge says the objective genuinely is taught — the
# build must succeed, and the diagnostic must reflect why.
judge_calls.clear()
spec7, cov7 = build_spec(
    title="T",
    body=BODY,
    objectives=[OBJECTIVE],
    detail_level="curriculum_coverage",
    generate=never_fills,
    judge=approve_judge,
)
assert judge_calls, "the judge must be called once the keyword check has already flagged a miss"
assert cov7["objectives"][0]["covered"], cov7["objectives"]
assert cov7["objectives"][0]["judge_reason"] == "the deck explains this via a different term", cov7[
    "objectives"
]


# A judge that errors or returns garbage must not silently grant a pass — the
# keyword verdict stands and the build still hard-fails.
def broken_judge(system: str, user: str) -> tuple[str, str]:
    raise RuntimeError("provider timeout")


try:
    build_spec(
        title="T",
        body=BODY,
        objectives=[OBJECTIVE],
        detail_level="curriculum_coverage",
        generate=never_fills,
        judge=broken_judge,
    )
except CoverageError as exc:
    assert "objectives not covered" in str(exc), str(exc)
else:
    raise AssertionError("a judge failure must not override a genuine miss")

# The judge is an escalation, not a second opinion on everything — an
# objective the keyword check already covers must never reach it, in either
# detail level.
judge_calls.clear()
build_spec(
    title="T",
    body=BODY,
    objectives=["Explain rule evaluation order"],
    detail_level="curriculum_coverage",
    generate=lambda s, u: (good_slides(max(x.words for x in teaching)), "m")
    if "opening and closing" not in u
    else (
        json.dumps(
            {
                "opening": {"heading": "T explain rule evaluation order", "narration": "n " * 100},
                "closing": {"narration": "n " * 100},
            }
        ),
        "m",
    ),
    judge=approve_judge,
)
assert not judge_calls, "an objective the keyword check already covers must not reach the judge"

print(
    "objective coverage judge OK — escalates only on a flagged miss, overrides on a genuine synonym, "
    "never silently passes on a judge failure"
)

# ── Real-world regression: false-negative objective coverage (2026-09-01) ────
# 9/22 lessons in a real curriculum ("Claude Code Next Level") hard-failed
# under curriculum_coverage. Every failing objective was shaped "Understand
# the {importance/role} of X in development" and scored exactly 0.5. Root
# cause was three bugs, all fixed above: (1) `_slide_text` (built for the echo
# check) excludes headings, so a slide titled "Governance Reviews" never
# counted toward "governance"; (2) "understand"/"role"/"importance" were
# treated as content words the deck could never literally say about itself;
# (3) confirmed via diagnostic logging on a second rebuild — 5 of 6 remaining
# failures matched their real topic word 100% of the time and missed only
# "development", the objective template's fixed trailing suffix.
from app.deck_spec import _objective_tokens  # noqa: E402

REAL_OBJECTIVE = "Understand the role of governance in development."
assert _objective_tokens(REAL_OBJECTIVE) == {"governance"}, _objective_tokens(REAL_OBJECTIVE)

# The topic word lives ONLY in a slide heading and the lesson-title bookend —
# never in narration or bullets — exactly like a real "Governance Reviews"
# section slide under a lesson titled "... Governance ...".
title_only_deck = [
    {
        "type": "title",
        "heading": "Framework Governance and Compliance",
        "narration": "This lesson looks at how decisions get made and reviewed "
        "across a shared development team.",
    },
    {
        "type": "content-list",
        "heading": "Governance Reviews",
        "items": [
            {
                "label": "Sign-off",
                "detail": "A named reviewer approves every change before it merges",
            }
        ],
        "narration": "Every change needs someone accountable to sign off before it lands, so nothing "
        "ships without a second set of eyes checking it against the team's standards.",
    },
    {
        "type": "closing",
        "heading": "Recap",
        "closing_line": "Accountability is a process, not a title.",
        "narration": "That covers how review and sign-off keep a codebase accountable over time.",
    },
]
result = objective_coverage([REAL_OBJECTIVE], title_only_deck)[0]
assert result["covered"], result


# End to end: a section that teaches the topic only through its heading, under
# curriculum_coverage, must now pass without needing a single gap-fill call —
# the real failure was a false negative, not missing teaching content.
def governance_stub(system: str, user: str) -> tuple[str, str]:
    calls.append(user)
    if "opening and closing" in user:
        return json.dumps(
            {
                "opening": {
                    "heading": "Framework Governance and Compliance",
                    "narration": "n " * 100,
                },
                "closing": {
                    "heading": "Recap",
                    "narration": "This wraps up how a development team keeps decisions "
                    "accountable. " * 8,
                },
            }
        ), "stub-model"
    return json.dumps(
        {
            "slides": [
                {
                    "type": "content-list",
                    "heading": "Governance Reviews",
                    "subtitle": "sub",
                    "items": [
                        {"label": "Sign-off", "detail": "a named reviewer approves every change"}
                    ],
                    "narration": "Every change needs someone accountable to approve it before it lands. "
                    * 6,
                }
            ]
        }
    ), "stub-model"


calls.clear()
spec6, cov6 = build_spec(
    title="Framework Governance and Compliance",
    body=BODY,
    objectives=[REAL_OBJECTIVE],
    detail_level="curriculum_coverage",
    generate=governance_stub,
)
assert not any(
    "Objective check" in c for c in calls
), "a section that already taught the topic must not need a gap-fill call"
assert cov6["objectives"][0]["covered"], cov6["objectives"]

print(
    "objective coverage regression OK — heading text and bookends now count, "
    "boilerplate objective wording no longer inflates the denominator"
)

# The exact production failure signature, confirmed via live diagnostic
# logging 2026-09-01: topic word present everywhere, "development" present
# nowhere. Before adding "development" to _OBJECTIVE_STOPWORDS this scored
# 0.5 and hard-failed on 5 real lessons despite each being fully taught.
SECURITY_OBJECTIVE = "Understand the importance of security in development."
assert _objective_tokens(SECURITY_OBJECTIVE) == {"security"}, _objective_tokens(SECURITY_OBJECTIVE)
security_deck = [
    {
        "type": "title",
        "heading": "Security Best Practices",
        "narration": "This lesson covers how to keep a codebase and its users safe.",
    },
    {
        "type": "content-list",
        "heading": "Access control: least privilege",
        "items": [
            {"label": "Scope tightly", "detail": "grant only the permissions a role actually needs"}
        ],
        "narration": "Every account should hold the smallest set of permissions it needs to do its job, "
        "nothing more, so a compromised credential can't reach what it was never given.",
    },
    {
        "type": "closing",
        "heading": "Recap",
        "closing_line": "Least privilege is the default, not the exception.",
        "narration": "That covers scoping access tightly so a single compromised account stays contained.",
    },
]
security_result = objective_coverage([SECURITY_OBJECTIVE], security_deck)[0]
assert security_result["covered"], security_result
assert security_result["missing"] == [], security_result

print(
    "objective coverage 'development' regression OK — topic-only match no longer blocked "
    "by the unmatchable template suffix"
)

# ── Optional live smoke test against the configured router ───────────────────
if "--live" in sys.argv:
    print("\nlive: generating a real deck through the admin-configured model router…")
    live_spec, live_cov = build_spec(
        title="Firewall Rule Evaluation Order",
        body=BODY,
        objectives=["Explain rule evaluation order", "Identify a shadowed rule"],
        citations=CITATIONS,
        subtitle="Module 3 · Lesson 2",
    )
    out = Path("/tmp/path_deck_live")
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(render_deck(live_spec), encoding="utf-8")
    (out / "spec.json").write_text(json.dumps(live_spec, indent=2), encoding="utf-8")
    (out / "coverage.json").write_text(json.dumps(live_cov, indent=2), encoding="utf-8")
    print(f"  model: {live_spec['model']}  slides: {len(live_spec['slides'])}")
    print(
        f"  coverage ok={live_cov['ok']} ratio={live_cov['ratio']} "
        f"words={live_cov['narration_words']}"
    )
    for w in live_cov["warnings"]:
        print(f"  warn: {w}")
    print(f"  deck: file://{out}/index.html")
