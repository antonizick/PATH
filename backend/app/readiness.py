"""Readiness checklist for the curriculum design conversation (unify Phase 2).

Five dimensions the architect must clarify before it's allowed to emit a curriculum.
The model self-reports via a <READINESS> JSON each turn; local models are
unreliable about that, so we backfill any missing flag from a keyword heuristic
over the learner's OWN messages — the UI signal never goes blank.

Time/pace/timeline is deliberately NOT a dimension: PATH is self-paced study and
the learner manages their own schedule. The architect focuses on getting level,
depth, and scope right, not on how many hours per week.

# lucent: keyword heuristic ceiling. Upgrade path: replace with an embedding/LLM
#   classifier per dimension if keyword coverage proves too coarse in practice.
"""

from typing import Any, Optional

KEYS = ["goals", "level", "depth", "scope", "pedagogy"]
READY_AT = 4  # dimensions clear before the design is considered ready to finalize

# Keyword nudges per dimension — presence in the learner's words flips the flag.
# Intentionally generous: this is only a fallback when the model omits the signal.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "goals": (
        "goal",
        "want to",
        "achieve",
        "outcome",
        "prepare",
        "pass",
        "exam",
        "certif",
        "job",
        "career",
        "so that",
        "in order to",
        "build",
    ),
    "level": (
        "beginner",
        "intermediate",
        "advanced",
        "new to",
        "experience",
        "already know",
        "familiar",
        "background",
        "never",
        "novice",
        "expert",
        "no idea",
        "rusty",
        "comfortable with",
    ),
    "depth": (
        "overview",
        "deep",
        "master",
        "rigor",
        "thorough",
        "surface",
        "comprehensive",
        "basics",
        "in depth",
        "high level",
        "fundamentals",
        "just enough",
        "expert level",
    ),
    "scope": (
        "focus on",
        "include",
        "exclude",
        "cover",
        "skip",
        "only",
        "specifically",
        "topics",
        "chapter",
        "module",
        "leave out",
        "don't need",
        "must have",
        "stick to",
    ),
    "pedagogy": (
        "socratic",
        "example",
        "project",
        "hands-on",
        "practice",
        "quiz",
        "spaced",
        "reading",
        "video",
        "visual",
        "feynman",
        "exercise",
        "learn by",
        "theory",
        "practical",
    ),
}


def heuristic(messages: list[dict]) -> dict[str, bool]:
    """Keyword coverage over the learner's (user-role) messages only."""
    text = " ".join(m.get("content", "") for m in messages if m.get("role") == "user").lower()
    return {k: any(w in text for w in ws) for k, ws in _KEYWORDS.items()}


def normalize(
    raw: Optional[dict[str, Any]], messages: list[dict], subject: str = ""
) -> dict[str, Any]:
    """Merge the model's self-report with what the learner's own words show.

    A dimension is met when the model says so OR the learner's messages (and the stated
    subject, for goals) cover it. The model's report alone under-counts on small models
    (it reported goals and level unmet right after the learner stated both), and the
    learner should never be re-asked what they already said. The cost of the generous
    heuristic is a checklist that can read ready a little early; Build stays the
    learner's decision. Returns the five booleans plus met/total/ready.
    """
    flags: dict[str, bool] = {}
    if isinstance(raw, dict):
        flags = {k: bool(raw.get(k)) for k in KEYS if k in raw}
    heur = heuristic(messages)
    if subject.strip():
        heur["goals"] = True
    for k in KEYS:
        flags[k] = flags.get(k, False) or heur[k]

    met = sum(1 for k in KEYS if flags.get(k))
    return {
        **{k: bool(flags.get(k)) for k in KEYS},
        "met": met,
        "total": len(KEYS),
        "ready": met >= READY_AT,
    }


def apply_profile(readiness: dict[str, Any], profile: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Fold the onboarding Learning Profile into readiness: a learner who already
    stated a pedagogy preference during onboarding never has to answer for it
    again in the curriculum interview.
    """
    if not profile or not profile.get("pedagogy") or readiness.get("pedagogy"):
        return readiness
    met = readiness.get("met", 0) + 1
    return {**readiness, "pedagogy": True, "met": met, "ready": met >= READY_AT}


if __name__ == "__main__":
    # Runnable check: heuristic catches stated dimensions, misses unstated ones,
    # and a complete model signal overrides the heuristic.
    msgs = [
        {
            "role": "user",
            "content": "I want to pass the GSEC exam. I'm a beginner. "
            "Teach me with hands-on examples.",
        }
    ]
    r = normalize(None, msgs)
    assert r["goals"] and r["level"] and r["pedagogy"], r
    assert not r["scope"] and not r["depth"], r
    assert r["total"] == 5 and not r["ready"], r

    r2 = normalize({k: True for k in KEYS}, [])
    assert r2["ready"] and r2["met"] == 5, r2

    # Assistant text must NOT count toward readiness (only the learner's words).
    r3 = normalize(None, [{"role": "assistant", "content": "Are you a beginner or expert?"}])
    assert r3["met"] == 0, r3

    # An onboarding profile with a pedagogy opinion pre-fills that dimension...
    r4 = apply_profile(normalize(None, []), {"pedagogy": ["Socratic questioning"]})
    assert r4["pedagogy"] and r4["met"] == 1, r4
    # ...but never double-counts a dimension the model already flagged.
    r5 = apply_profile({**r2}, {"pedagogy": ["Socratic questioning"]})
    assert r5["met"] == 5, r5
    # ...and is a no-op with no profile.
    assert apply_profile(r3, None) == r3

    print("OK: readiness heuristic + normalize + apply_profile", r)
